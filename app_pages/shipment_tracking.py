"""Interactive route map and read-only shipment view over existing orders."""
from datetime import date

import pandas as pd
import streamlit as st
from sqlalchemy import select

from database.connection import SessionLocal
from database.marketplace_models import MarketplaceUser
from logistics_tracking import (
    SHIPMENT_STATUSES,
    build_deck,
    build_shipments,
    calculate_osrm_routes,
    filter_shipments,
    selected_shipment_id,
)


def _money(value):
    return "Not recorded" if value is None else f"₹{value:,.2f}"


def _shipment_table(shipments):
    return pd.DataFrame([{
        "Shipment": row["shipment_id"],
        "Status": row["status"],
        "Batch": row["batch_id"],
        "Quantity (MT)": row["quantity_tonnes"],
        "Plant": row["plant"],
        "Buyer": row["buyer"],
        "Transporter": row["transporter"],
        "Dispatch date": row["dispatch_date"],
        "Expected delivery": row["expected_delivery_date"],
        "Quoted distance (km)": row["route_distance_km"],
        "OSM road distance (km)": row.get("road_route", {}).get("distance_km"),
        "Road route": "Calculated" if row.get("road_route", {}).get("status") == "calculated" else "Unavailable",
        "Transport + handling": row["transport_cost"],
        "Delivered cost / MT": row["delivered_cost_per_tonne"],
        "Data label": "SIMULATED DEMO DATA" if row["simulated"] else "Recorded order data",
    } for row in shipments])


def _show_shipment(row):
    st.subheader(f"Shipment {row['shipment_id']}")
    if row["simulated"]:
        st.warning(
            "SIMULATED DEMO DATA · route progress and regional map anchors are illustrative. "
            "No live vehicle GPS or traffic feed is connected."
        )
    else:
        st.caption("Recorded order and fulfillment data · no live GPS position is available.")

    st.badge(row["status"], color={
        "Awaiting dispatch": "orange",
        "Dispatched": "blue",
        "In transit": "green",
        "Delayed": "red",
        "Delivered": "green",
    }[row["status"]])

    columns = st.columns(4)
    columns[0].metric("Batch", row["batch_id"], border=True)
    columns[1].metric("Quantity", f"{row['quantity_tonnes']:,.1f} MT", border=True)
    columns[2].metric("Purchase order", f"PO #{row['order_id']} · {row['order_status']}", border=True)
    columns[3].metric("Transporter", row["transporter"], border=True)

    source, destination = st.columns(2)
    with source.container(border=True):
        st.caption("SOURCE · THERMAL POWER PLANT")
        st.markdown(f"**{row['source']}**")
        st.write(row["source_location"])
    with destination.container(border=True):
        st.caption("DESTINATION · BUYER DELIVERY LOCATION")
        st.markdown(f"**{row['buyer']}**")
        st.write(row["destination_location"])

    metrics = st.columns(4)
    metrics[0].metric("Dispatch date", str(row["dispatch_date"] or "Awaiting dispatch"), border=True)
    metrics[1].metric("Expected delivery", str(row["expected_delivery_date"] or "Not recorded"), border=True)
    metrics[2].metric("Delivery confirmed", str(row["delivery_date"] or "Not confirmed"), border=True)
    metrics[3].metric(
        "Quoted distance",
        f"{row['route_distance_km']:,.1f} km" if row["route_distance_km"] is not None else "Not recorded",
        border=True,
    )
    road_route = row.get("road_route", {})
    if road_route.get("status") == "calculated":
        st.caption(
            f"OSM road route calculated between approximate regional reference points. "
            f"Road distance {road_route['distance_km']:,.1f} km; estimated driving time "
            f"{road_route['duration_minutes']:,.0f} min. This is a routing estimate, not a delivery ETA or live traffic result. "
            "Plant and buyer facility entrances are not recorded in the database."
        )
    else:
        st.warning(
            "Road route not calculated: " + road_route.get("reason", "routing data is unavailable") +
            " No route line or road distance is shown. " + row["distance_source"] + "."
        )

    cost_columns = st.columns(4)
    cost_columns[0].metric("Transport + handling", _money(row["transport_cost"]), border=True)
    cost_columns[1].metric("Transport + handling / MT", _money(row["transport_cost_per_tonne"]), border=True)
    cost_columns[2].metric("Delivered cost / MT", _money(row["delivered_cost_per_tonne"]), border=True)
    cost_columns[3].metric("Estimated delivered total", _money(row["delivered_total"]), border=True)
    if row["cost_estimate_id"]:
        st.caption(f"Cost figures use saved estimate #{row['cost_estimate_id']} and quote #{row['quote_id']}.")
    elif row["quote_id"]:
        st.caption(
            f"Quote #{row['quote_id']} is costed with ASHLOOP's existing quote calculation and current listing price; "
            "no processing or testing charge is assumed."
        )
    else:
        st.info("No linked transport quote or saved delivered-cost estimate is available for this order.")

    if row["simulated"]:
        st.progress(
            row["progress"] or 0.0,
            text=(
                f"SIMULATED DEMO route progress · {row['progress']:.0%} · not live GPS"
                if row["progress"] is not None
                else "SIMULATED DEMO · no dispatch event recorded"
            ),
        )
    else:
        st.caption("Shipment position is not available. The map shows regional endpoints only.")


st.title("Shipment map & tracking")
st.caption("ASHLOOP logistics · orders, fulfillment events and transport quotations")

with SessionLocal() as session:
    user_id = st.session_state.get("market_user_id")
    user = session.get(MarketplaceUser, user_id) if user_id else None
    if not user:
        st.info("Sign in through Marketplace home to view shipments in your account scope.")
    else:
        shipments = build_shipments(session, user)
        if any(row["simulated"] for row in shipments):
            st.warning(
                "SIMULATED DEMO DATA · status history and route progress are presentation examples. "
                "Map points are approximate regional anchors, not facility coordinates or live vehicle locations."
            )

        if not shipments:
            st.info("No shipment records are linked to this account yet. Shipments are derived from purchase orders.")
        else:
            event_dates = [
                row["dispatch_date"] or row["order"].created_at.date()
                for row in shipments
            ]
            min_day, max_day = min(event_dates), max(event_dates)
            filters = st.container(border=True)
            with filters:
                st.subheader("Filter shipment records")
                f1, f2, f3, f4 = st.columns([1.5, 1.3, 1.3, 2.0])
                selected_statuses = f1.multiselect(
                    "Shipment status",
                    options=list(SHIPMENT_STATUSES),
                    default=list(SHIPMENT_STATUSES),
                    key="shipment_status_filter",
                )
                plant_options = ["All plants", *sorted({row["plant"] for row in shipments})]
                selected_plant = f2.selectbox("Power plant", plant_options, key="shipment_plant_filter")
                buyer_options = ["All buyers", *sorted({row["buyer"] for row in shipments})]
                selected_buyer = f3.selectbox("Buyer", buyer_options, key="shipment_buyer_filter")
                selected_dates = f4.date_input(
                    "Order / dispatch date",
                    value=(min_day, max_day),
                    min_value=min_day,
                    max_value=max_day,
                    key="shipment_date_filter",
                    help="When no dispatch event exists, this filter uses the purchase order date.",
                )
            if isinstance(selected_dates, tuple):
                date_range = (selected_dates[0], selected_dates[-1])
            elif isinstance(selected_dates, date):
                date_range = (selected_dates, selected_dates)
            else:
                date_range = (None, None)

            filtered = filter_shipments(
                shipments,
                statuses=selected_statuses,
                plant=selected_plant,
                buyer=selected_buyer,
                date_range=date_range,
            )
            shipment_total = sum(row["quantity_tonnes"] for row in filtered)
            delayed = sum(row["status"] == "Delayed" for row in filtered)
            delivered = sum(row["quantity_tonnes"] for row in filtered if row["status"] == "Delivered")
            transport_per_tonne = [row["transport_cost_per_tonne"] for row in filtered if row["transport_cost_per_tonne"] is not None]
            kpis = st.columns(4)
            kpis[0].metric("Shipments in view", len(filtered), border=True)
            kpis[1].metric("Ordered quantity", f"{shipment_total:,.1f} MT", border=True)
            kpis[2].metric("Delivered quantity", f"{delivered:,.1f} MT", border=True)
            kpis[3].metric("Delayed shipments", delayed, border=True)

            st.subheader("Network map")
            st.caption(
                "Road geometry and driving-time estimates use OSRM routing over OpenStreetMap data when available. "
                "Routes connect approximate city references because exact facility coordinates are not stored. "
                "No live traffic or vehicle GPS is used; the transport quotation distance remains separate."
            )
            status_legend = st.columns(5)
            legend_colors = {
                "Awaiting dispatch": "orange",
                "Dispatched": "blue",
                "In transit": "green",
                "Delayed": "red",
                "Delivered": "green",
            }
            for column, status in zip(status_legend, SHIPMENT_STATUSES):
                column.badge(status, color=legend_colors[status], icon=":material/local_shipping:")
            routes_by_shipment = calculate_osrm_routes(filtered)
            for shipment in filtered:
                shipment["road_route"] = routes_by_shipment.get(shipment["shipment_id"], {"status": "unavailable", "reason": "Route data is unavailable."})
            routed_count = sum(route.get("status") == "calculated" for route in routes_by_shipment.values())
            if routed_count:
                st.caption(f"Road geometry available for {routed_count} of {len(filtered)} shipments. Only returned OSM road paths are drawn.")
            else:
                st.warning("No OSM road geometry is available for these shipments. Endpoint markers remain visible; no route line is drawn or described as calculated.")
            deck = build_deck(filtered, routes_by_shipment=routes_by_shipment)
            map_event = None
            if deck:
                map_event = st.pydeck_chart(
                    deck,
                    width="stretch",
                    height=620,
                    selection_mode="single-object",
                    on_select="rerun",
                    key="shipment_map",
                    alt="Interactive shipment map with regional plant, buyer and delivery markers, route corridors, and selectable shipment status markers",
                )
            else:
                st.info("Selected shipment records do not include a recognized regional map anchor; no coordinates were guessed.")

            if filtered:
                clicked_id = selected_shipment_id(map_event) if map_event is not None else None
                available_ids = {row["shipment_id"] for row in filtered}
                if clicked_id in available_ids:
                    st.session_state["shipment_selected_control"] = clicked_id

                labels = {row["shipment_id"]: f"{row['shipment_id']} · {row['status']} · {row['batch_id']}" for row in filtered}
                table_event = st.dataframe(
                    _shipment_table(filtered),
                    hide_index=True,
                    width="stretch",
                    on_select="rerun",
                    selection_mode="single-row",
                    key="shipment_manifest_table",
                    alt="Filtered shipment manifest with batch, route, transporter, delivery and saved cost information",
                )
                selected_rows = getattr(getattr(table_event, "selection", None), "rows", [])
                if selected_rows and 0 <= selected_rows[0] < len(filtered):
                    st.session_state["shipment_selected_control"] = filtered[selected_rows[0]]["shipment_id"]

                ids = [row["shipment_id"] for row in filtered]
                existing_selection = st.session_state.get("shipment_selected_control")
                if existing_selection not in ids:
                    st.session_state["shipment_selected_control"] = ids[0]
                selected_id = st.selectbox(
                    "Selected shipment",
                    ids,
                    format_func=lambda value: labels[value],
                    key="shipment_selected_control",
                )
                selected = next(row for row in filtered if row["shipment_id"] == selected_id)
                with st.container(border=True):
                    _show_shipment(selected)
            else:
                st.info("No shipments match the selected status, plant, buyer and date filters.")

            if any(row["simulated"] for row in filtered):
                st.caption(
                    "Processing-facility markers are SIMULATED DEMO hubs associated with the three demo regions. "
                    "The existing database has no processing-facility coordinate record."
                )
