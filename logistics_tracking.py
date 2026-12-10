"""Read-only shipment views derived from ASHLOOP orders and logistics records.

The current schema has purchase orders, fulfillment events, quotes and costs,
but no shipment, GPS, routing-service or facility-coordinate table. This module
joins those existing records into stable presentation objects without writing
to the database or implying live vehicle tracking.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
from html import escape
from http.client import HTTPException
import json
import math
import os
from urllib.error import URLError
from urllib.request import Request, urlopen

import pydeck as pdk
from sqlalchemy import select
from sqlalchemy.orm import Session

from cost_optimization import calculate_delivered_cost
from database.marketplace_models import (
    BuyerEnquiry,
    BuyerRequirement,
    CostEstimate,
    MarketplaceListing,
    MarketplacePlant,
    MarketplaceUser,
    OrderFulfillmentEvent,
    PurchaseOrder,
    TransportQuotation,
    Transporter,
)
from database.models import AshBatch


SHIPMENT_STATUSES = ("Awaiting dispatch", "Dispatched", "In transit", "Delayed", "Delivered")
DEMO_TAG = "SIMULATED DEMO DATA"

# These are city or regional reference points, never facility or vehicle fixes.
# Nagpur: District Nagpur, Government of Maharashtra (21.15 N, 79.09 E).
# Angul: municipal city reference (20.83806 N, 85.09556 E).
# Bhuj: OpenStreetMap city reference via Mapcarta (23.2472 N, 69.6683 E).
REGIONAL_ANCHORS = {
    "nagpur": {"city": "Nagpur", "latitude": 21.15, "longitude": 79.09},
    "angul": {"city": "Angul", "latitude": 20.83806, "longitude": 85.09556},
    "kutch": {"city": "Bhuj", "latitude": 23.2472, "longitude": 69.6683},
}

STATUS_COLORS = {
    "Awaiting dispatch": [173, 135, 62, 230],
    "Dispatched": [56, 110, 145, 235],
    "In transit": [40, 132, 115, 240],
    "Delayed": [199, 88, 64, 245],
    "Delivered": [31, 111, 74, 240],
}


def shipment_status(
    order_status: str,
    expected_delivery_date: date | None,
    dispatch_date: date | None,
    delivery_date: date | None,
    *,
    today: date | None = None,
) -> str:
    """Translate persisted order/fulfillment state into a tracking status."""
    current_day = today or date.today()
    if delivery_date is not None or order_status == "Delivered":
        return "Delivered"
    if expected_delivery_date is not None and expected_delivery_date < current_day:
        return "Delayed"
    if dispatch_date is not None:
        return "Dispatched" if dispatch_date >= current_day else "In transit"
    return "Awaiting dispatch"


def regional_coordinates(location: str | None, *, entity_key: str = "", simulated: bool = False):
    """Return an approximate regional point only for a recognized region.

    Demo offsets exist only to keep colocated synthetic markers legible. They
    are not site coordinates and are never described as actual measurements.
    """
    text = (location or "").casefold()
    region_key = next((key for key in REGIONAL_ANCHORS if key in text), None)
    if region_key is None and "vidarbha" in text:
        region_key = "nagpur"
    if region_key is None and ("odisha" in text or "angul works" in text):
        region_key = "angul"
    if region_key is None and ("gujarat" in text or "kutch industrial" in text):
        region_key = "kutch"
    if region_key is None:
        return None

    anchor = REGIONAL_ANCHORS[region_key]
    latitude, longitude = anchor["latitude"], anchor["longitude"]
    if simulated and entity_key:
        token = sha256(entity_key.encode("utf-8")).digest()
        latitude += ((token[0] % 9) - 4) * 0.0015
        longitude += ((token[1] % 9) - 4) * 0.0015
    return {
        "latitude": latitude,
        "longitude": longitude,
        "city": anchor["city"],
        "region_key": region_key,
        "coordinate_label": (
            "SIMULATED DEMO regional map anchor · not a facility coordinate"
            if simulated else "Approximate city reference · not a facility coordinate"
        ),
    }


OSRM_DEFAULT_URL = "https://router.project-osrm.org"
_ROUTE_CACHE = {}


def parse_osrm_route(payload: dict) -> dict:
    """Validate an OSRM response before exposing route geometry or distance."""
    if not isinstance(payload, dict) or payload.get("code") != "Ok":
        return {"status": "unavailable", "reason": "The routing service did not return a route."}
    routes = payload.get("routes")
    if not isinstance(routes, list) or not routes:
        return {"status": "unavailable", "reason": "The routing service returned no route."}
    route = routes[0]
    geometry = route.get("geometry") if isinstance(route, dict) else None
    coordinates = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString" or not isinstance(coordinates, list) or len(coordinates) < 2:
        return {"status": "unavailable", "reason": "The routing service returned invalid route geometry."}
    try:
        points = [[float(point[0]), float(point[1])] for point in coordinates]
        distance_km = float(route["distance"]) / 1000
        duration_minutes = float(route["duration"]) / 60
    except (KeyError, TypeError, ValueError, IndexError):
        return {"status": "unavailable", "reason": "The routing service returned incomplete route data."}
    if any(not (math.isfinite(point[0]) and math.isfinite(point[1]) and -180 <= point[0] <= 180 and -90 <= point[1] <= 90) for point in points):
        return {"status": "unavailable", "reason": "The routing service returned invalid coordinates."}
    if not math.isfinite(distance_km) or not math.isfinite(duration_minutes) or distance_km <= 0 or duration_minutes < 0:
        return {"status": "unavailable", "reason": "The routing service returned invalid distance or duration."}
    return {
        "status": "calculated",
        "geometry": points,
        "distance_km": distance_km,
        "duration_minutes": duration_minutes,
        "source": "OSRM road route over OpenStreetMap data",
    }


def _request_osrm_route(endpoint, start_lon, start_lat, end_lon, end_lat):
    key = (endpoint, start_lon, start_lat, end_lon, end_lat)
    if key in _ROUTE_CACHE:
        return _ROUTE_CACHE[key]
    url = (
        f"{endpoint.rstrip('/')}/route/v1/driving/"
        f"{start_lon:.6f},{start_lat:.6f};{end_lon:.6f},{end_lat:.6f}"
        "?overview=full&geometries=geojson&steps=false"
    )
    request = Request(url, headers={"User-Agent": "ASHLOOP/2.0 logistics route viewer"})
    try:
        with urlopen(request, timeout=2.0) as response:
            payload = json.loads(response.read().decode("utf-8"))
        result = parse_osrm_route(payload)
    except (URLError, HTTPException, TimeoutError, OSError, ValueError, UnicodeDecodeError):
        return {"status": "unavailable", "reason": "The road-routing service is unavailable or returned unreadable data."}
    if result["status"] == "calculated":
        _ROUTE_CACHE[key] = result
    return result


def calculate_osrm_routes(shipments: list[dict], *, endpoint: str | None = None) -> dict[str, dict]:
    """Fetch road geometry for mapped shipment endpoints; unavailable routes stay absent."""
    service = (endpoint or os.environ.get("ASHLOOP_OSRM_URL") or OSRM_DEFAULT_URL).strip()
    pairs = {}
    shipment_pairs = {}
    for row in shipments:
        origin, destination = row.get("origin_point"), row.get("destination_point")
        if not origin or not destination:
            shipment_pairs[row["shipment_id"]] = None
            continue
        key = (
            float(origin["longitude"]), float(origin["latitude"]),
            float(destination["longitude"]), float(destination["latitude"]),
        )
        pairs[key] = None
        shipment_pairs[row["shipment_id"]] = key
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {key: executor.submit(_request_osrm_route, service, *key) for key in pairs}
        results = {}
        for key, future in futures.items():
            try:
                results[key] = future.result()
            except Exception:
                results[key] = {"status": "unavailable", "reason": "The road-routing service failed to return a route."}
    return {
        shipment_id: (
            results[key] if key else {
                "status": "unavailable",
                "reason": "A recognized source or destination coordinate is missing.",
            }
        )
        for shipment_id, key in shipment_pairs.items()
    }

def _interpolate(source, destination, fraction: float):
    fraction = max(0.0, min(1.0, fraction))
    return {
        "latitude": source["latitude"] + (destination["latitude"] - source["latitude"]) * fraction,
        "longitude": source["longitude"] + (destination["longitude"] - source["longitude"]) * fraction,
    }


def _requirement_for(session: Session, order, enquiry, quote, estimate, batch):
    if quote:
        requirement = session.get(BuyerRequirement, quote.requirement_id)
        if requirement:
            return requirement
    if estimate:
        requirement = session.get(BuyerRequirement, estimate.requirement_id)
        if requirement:
            return requirement

    candidates = session.scalars(select(BuyerRequirement).where(
        BuyerRequirement.buyer_id == order.buyer_id,
        BuyerRequirement.delivery_location == order.delivery_location,
        BuyerRequirement.ash_type == batch.ash_type,
    ).order_by(BuyerRequirement.created_at.desc())).all()
    return next((row for row in candidates if row.required_quantity >= order.agreed_quantity), None)


def build_shipments(session: Session, user: MarketplaceUser | None = None) -> list[dict]:
    """Build one stable shipment view per existing purchase order."""
    orders = session.scalars(select(PurchaseOrder).order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc())).all()
    output = []
    for order in orders:
        enquiry = session.get(BuyerEnquiry, order.enquiry_id)
        listing = session.get(MarketplaceListing, order.listing_id)
        batch = session.get(AshBatch, order.batch_pk)
        if not enquiry or not listing or not batch:
            continue
        buyer = session.get(MarketplaceUser, order.buyer_id)
        supplier = session.get(MarketplaceUser, order.supplier_id)
        plant = session.get(MarketplacePlant, listing.plant_id)
        if not buyer or not supplier or not plant:
            continue

        quotes = session.scalars(select(TransportQuotation).where(
            TransportQuotation.listing_id == listing.id,
            TransportQuotation.buyer_id == buyer.id,
            TransportQuotation.batch_pk == batch.id,
        ).order_by(TransportQuotation.quoted_at.desc())).all()
        estimates = session.scalars(select(CostEstimate).where(
            CostEstimate.listing_id == listing.id,
            CostEstimate.buyer_id == buyer.id,
            CostEstimate.batch_pk == batch.id,
            CostEstimate.quantity_tonnes == order.agreed_quantity,
        ).order_by(CostEstimate.created_at.desc())).all()
        quote = next((row for row in quotes if row.quantity_tonnes == order.agreed_quantity), None)
        if quote is None and estimates:
            quote = session.get(TransportQuotation, estimates[0].transport_quotation_id)
        if quote is None and quotes:
            quote = quotes[0]
        estimate = next(
            (row for row in estimates if quote and row.transport_quotation_id == quote.id),
            estimates[0] if estimates else None,
        )
        requirement = _requirement_for(session, order, enquiry, quote, estimate, batch)

        events = session.scalars(select(OrderFulfillmentEvent).where(
            OrderFulfillmentEvent.purchase_order_id == order.id
        ).order_by(OrderFulfillmentEvent.occurred_at, OrderFulfillmentEvent.id)).all()
        dispatch_event = next((row for row in events if row.event_type == "Dispatch"), None)
        delivery_event = next((row for row in events if row.event_type == "Delivery confirmation"), None)
        dispatch_date = dispatch_event.occurred_at.date() if dispatch_event else None
        delivery_date = delivery_event.occurred_at.date() if delivery_event else None

        simulated = (
            batch.batch_id.startswith("SIM-DEMO-")
            or DEMO_TAG in batch.description
            or DEMO_TAG in (listing.delivery_conditions or "")
        )
        origin = regional_coordinates(
            plant.location or supplier.location,
            entity_key=f"plant:{plant.id}",
            simulated=simulated,
        )
        destination = regional_coordinates(
            order.delivery_location,
            entity_key=f"delivery:{order.id}",
            simulated=simulated,
        )
        buyer_point = regional_coordinates(
            buyer.location,
            entity_key=f"buyer:{buyer.id}",
            simulated=simulated,
        )
        status = shipment_status(
            order.status,
            order.expected_delivery_date,
            dispatch_date,
            delivery_date,
        )

        transporter_name = "No transporter recorded"
        vehicle_type = "Not recorded"
        if quote:
            profile = session.get(Transporter, quote.transporter_id) if quote.transporter_id else None
            transporter = session.get(MarketplaceUser, profile.user_id) if profile else quote.quoted_by
            transporter_name = profile.company_name if profile else transporter.company_name
            vehicle_type = quote.vehicle_type

        transport_total = transport_per_tonne = delivered_per_tonne = delivered_total = None
        material_total = None
        if estimate:
            transport_total = (
                estimate.transport_cost + estimate.loading_cost
                + estimate.unloading_cost + estimate.other_cost
            )
            transport_per_tonne = transport_total / estimate.quantity_tonnes
            delivered_per_tonne = estimate.delivered_cost_per_tonne
            delivered_total = estimate.total_delivered_cost
            material_total = estimate.material_cost
        elif quote:
            calculation = calculate_delivered_cost(
                quantity_tonnes=order.agreed_quantity,
                material_price_per_tonne=listing.price_per_tonne,
                distance_km=quote.distance_km,
                vehicle_capacity_tonnes=quote.vehicle_capacity_tonnes,
                cost_per_trip=quote.cost_per_trip,
                cost_per_km=quote.cost_per_km,
                loading_per_trip=quote.loading_per_trip,
                unloading_per_trip=quote.unloading_per_trip,
                other_per_trip=quote.other_charges_per_trip,
            )
            transport_total = (
                calculation.transport_cost + calculation.loading_cost
                + calculation.unloading_cost + calculation.other_cost
            )
            transport_per_tonne = transport_total / order.agreed_quantity
            delivered_per_tonne = calculation.delivered_cost_per_tonne
            delivered_total = calculation.total_delivered_cost
            material_total = calculation.material_cost

        if simulated:
            if delivery_event:
                progress = 1.0
            elif dispatch_event:
                progress = 0.68
            else:
                progress = 0.0
        else:
            progress = None
        if origin and destination:
            if progress is not None:
                marker = _interpolate(origin, destination, progress)
            elif delivery_event:
                marker = destination
            else:
                # Without a location feed, the marker denotes the last known
                # endpoint rather than a current vehicle position.
                marker = origin
        else:
            marker = origin or destination

        if user:
            if user.role == "Buyer" and order.buyer_id != user.id:
                continue
            if user.role == "Supplier" and order.supplier_id != user.id:
                continue
            if user.role == "Transporter" and not (
                quote and quote.quoted_by_user_id == user.id
            ):
                continue

        output.append({
            "shipment_id": f"SHP-SIM-{order.id:04d}" if simulated else f"SHP-{order.id:06d}",
            "order_id": order.id,
            "order_status": order.status,
            "batch_id": batch.batch_id,
            "quantity_tonnes": float(order.agreed_quantity),
            "source": plant.name,
            "source_location": plant.location or supplier.location,
            "destination": buyer.company_name,
            "destination_location": order.delivery_location,
            "buyer": buyer.company_name,
            "buyer_id": buyer.id,
            "buyer_location": buyer.location,
            "plant": plant.name,
            "plant_id": plant.id,
            "supplier": supplier.company_name,
            "transporter": transporter_name,
            "vehicle_type": vehicle_type,
            "dispatch_date": dispatch_date,
            "expected_delivery_date": order.expected_delivery_date,
            "delivery_date": delivery_date,
            "status": status,
            "route_distance_km": quote.distance_km if quote else None,
            "distance_source": "Transport quotation · manually entered" if quote else "No transport distance recorded",
            "transport_cost": transport_total,
            "transport_cost_per_tonne": transport_per_tonne,
            "delivered_cost_per_tonne": delivered_per_tonne,
            "delivered_total": delivered_total,
            "material_total": material_total,
            "cost_estimate_id": estimate.id if estimate else None,
            "quote_id": quote.id if quote else None,
            "quote": quote,
            "order": order,
            "requirement": requirement,
            "simulated": simulated,
            "progress": progress,
            "marker": marker,
            "origin_point": origin,
            "destination_point": destination,
            "buyer_point": buyer_point,
        })
    return output


def filter_shipments(
    shipments: list[dict],
    *,
    statuses=None,
    plant: str | None = None,
    buyer: str | None = None,
    date_range=None,
) -> list[dict]:
    selected_statuses = set(statuses or SHIPMENT_STATUSES)
    start_date, end_date = date_range or (None, None)
    filtered = []
    for shipment in shipments:
        event_day = shipment["dispatch_date"] or shipment["order"].created_at.date()
        if shipment["status"] not in selected_statuses:
            continue
        if plant and plant != "All plants" and shipment["plant"] != plant:
            continue
        if buyer and buyer != "All buyers" and shipment["buyer"] != buyer:
            continue
        if start_date and event_day < start_date:
            continue
        if end_date and event_day > end_date:
            continue
        filtered.append(shipment)
    return filtered


def selected_shipment_id(chart_state, layer_id: str = "shipment-markers") -> str | None:
    """Read a marker selection from Streamlit's PyDeck selection state."""
    selection = getattr(chart_state, "selection", None)
    objects = getattr(selection, "objects", {}) if selection is not None else {}
    rows = objects.get(layer_id, []) if hasattr(objects, "get") else []
    if rows:
        return rows[-1].get("shipment_id")
    return None


def build_site_markers(shipments: list[dict]) -> list[dict]:
    """Build plant, buyer, delivery-zone and demo-only processing markers."""
    markers: dict[tuple, dict] = {}
    has_demo = any(item["simulated"] for item in shipments)
    for shipment in shipments:
        for category, label, point, key in (
            ("Power plant", shipment["source"], shipment["origin_point"], f"plant:{shipment['plant_id']}"),
            ("Buyer", shipment["buyer"], shipment["buyer_point"], f"buyer:{shipment['buyer_id']}"),
            ("Delivery zone", shipment["destination_location"], shipment["destination_point"], f"delivery:{shipment['order_id']}"),
        ):
            if not point:
                continue
            marker_key = (category, key)
            markers.setdefault(marker_key, {
                "category": category,
                "label": label,
                "position": [point["longitude"], point["latitude"]],
                "color": {
                    "Power plant": [24, 88, 59, 235],
                    "Buyer": [161, 190, 94, 235],
                    "Delivery zone": [197, 116, 75, 235],
                }[category],
                "map_note": point["coordinate_label"],
            })

    if has_demo:
        for key, anchor in REGIONAL_ANCHORS.items():
            markers[("Processing facility", key)] = {
                "category": "Processing facility",
                "label": f"SIMULATED PROCESSING HUB · {anchor['city']}",
                "position": [anchor["longitude"] + 0.055, anchor["latitude"] + 0.045],
                "color": [119, 86, 155, 235],
                "map_note": "SIMULATED DEMO DATA · illustrative hub point; no facility record or GPS",
            }
    return list(markers.values())


def build_deck(shipments: list[dict], *, routes_by_shipment: dict[str, dict] | None = None, height: int = 620) -> pdk.Deck | None:
    """Create an interactive map with only returned road routes and selectable shipment markers."""
    mapped = [row for row in shipments if row["marker"]]
    if not mapped:
        return None
    routes_by_shipment = routes_by_shipment or {}
    routes = []
    shipment_points = []
    for row in mapped:
        road_route = routes_by_shipment.get(row["shipment_id"], {})
        if road_route.get("status") == "calculated":
            routes.append({
                "shipment_id": row["shipment_id"],
                "path": road_route["geometry"],
                "color": STATUS_COLORS[row["status"]],
                "status": row["status"],
            })
        shipment_points.append({
            "shipment_id": row["shipment_id"],
            "batch_id": row["batch_id"],
            "quantity_tonnes": row["quantity_tonnes"],
            "source": row["source"],
            "destination": row["destination_location"],
            "status": row["status"],
            "expected_delivery": str(row["expected_delivery_date"] or "Not recorded"),
            "simulated": row["simulated"],
            "title": escape(row["shipment_id"]),
            "subtitle": escape(
                f"{row['batch_id']} · {row['quantity_tonnes']:,.1f} MT · {row['status']} · "
                f"{row['source']} → {row['destination_location']} · "
                f"expected {row['expected_delivery_date'] or 'not recorded'} · "
                f"{DEMO_TAG if row['simulated'] else 'No live GPS position'}"
            ),
            "position": [row["marker"]["longitude"], row["marker"]["latitude"]],
            "color": STATUS_COLORS[row["status"]],
        })

    sites = build_site_markers(shipments)
    positions = [point["position"] for point in sites] + [point["position"] for point in shipment_points]
    if not positions:
        return None
    longitudes = [point[0] for point in positions]
    latitudes = [point[1] for point in positions]
    longitude_span = max(longitudes) - min(longitudes)
    latitude_span = max(latitudes) - min(latitudes)
    view = pdk.ViewState(
        latitude=(max(latitudes) + min(latitudes)) / 2,
        longitude=(max(longitudes) + min(longitudes)) / 2,
        zoom=4.2 if max(longitude_span, latitude_span) > 2.0 else 8.0,
        pitch=24,
        bearing=0,
    )
    layers = []
    if routes:
        layers.append(pdk.Layer(
            "PathLayer",
            id="shipment-routes",
            data=routes,
            get_path="path",
            get_color="color",
            get_width=5,
            width_min_pixels=2,
            pickable=True,
            auto_highlight=True,
        ))
    if sites:
        for site in sites:
            site["title"] = escape(site["label"])
            site["subtitle"] = escape(site["map_note"])
        layers.append(pdk.Layer(
            "ScatterplotLayer",
            id="logistics-sites",
            data=sites,
            get_position="position",
            get_radius=650,
            radius_min_pixels=5,
            radius_max_pixels=12,
            get_fill_color="color",
            get_line_color=[255, 255, 255, 235],
            line_width_min_pixels=1,
            stroked=True,
            filled=True,
            pickable=True,
            auto_highlight=True,
        ))
    layers.append(pdk.Layer(
        "ScatterplotLayer",
        id="shipment-markers",
        data=shipment_points,
        get_position="position",
        get_radius=1_250,
        radius_min_pixels=8,
        radius_max_pixels=18,
        get_fill_color="color",
        get_line_color=[255, 255, 255, 255],
        line_width_min_pixels=2,
        stroked=True,
        filled=True,
        pickable=True,
        auto_highlight=True,
    ))
    return pdk.Deck(
        layers=layers,
        initial_view_state=view,
        map_style=pdk.map_styles.CARTO_LIGHT,
        tooltip={
            "html": "<b>{title}</b><br/>{subtitle}",
            "style": {"backgroundColor": "#102b23", "color": "#f5f5ef", "fontSize": "12px"},
        },
        height=height,
    )
