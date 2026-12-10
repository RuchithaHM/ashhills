"""Validated Step 6 cost formulas and marketplace persistence services."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
import math

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database.marketplace_models import (
    BuyerRequirement, CostEstimate, MarketplaceListing, MarketplaceUser,
    ProcessingCostEstimate, TransportQuotation, Transporter,
)
from database.models import AshBatch, QualityEvaluation
from marketplace import available_listing_quantity


def _amount(value, label: str, *, allow_zero: bool = True) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a valid number.") from exc
    if not math.isfinite(number) or (number < 0 if allow_zero else number <= 0):
        condition = "finite and non-negative" if allow_zero else "finite and greater than zero"
        raise ValueError(f"{label} must be {condition}.")
    return number


def _required_text(value, label, maximum=250):
    value = str(value or "").strip()
    if not value:
        raise ValueError(f"{label} is required.")
    if len(value) > maximum:
        raise ValueError(f"{label} must be {maximum} characters or fewer.")
    return value


@dataclass(frozen=True)
class CostBreakdown:
    quantity_tonnes: float
    material_price_per_tonne: float
    distance_km: float
    vehicle_capacity_tonnes: float
    number_of_trips: int
    transport_cost_per_trip: float
    material_cost: float
    transport_cost: float
    loading_cost: float
    unloading_cost: float
    handling_cost: float
    processing_cost: float
    testing_cost: float
    other_cost: float
    total_delivered_cost: float
    delivered_cost_per_tonne: float


def calculate_delivered_cost(
    *,
    quantity_tonnes,
    material_price_per_tonne,
    distance_km,
    vehicle_capacity_tonnes,
    cost_per_trip=None,
    cost_per_km=None,
    loading_per_trip=0.0,
    unloading_per_trip=0.0,
    processing_cost_per_tonne=0.0,
    testing_cost=0.0,
    other_per_trip=0.0,
    other_total=0.0,
) -> CostBreakdown:
    """Return a landed-cost breakdown without silently combining rate types.

    Loading, unloading, and other-per-trip values are multiplied by the trip
    count. ``other_total`` and testing are fixed totals. Processing is per input
    tonne. The caller must enter a trip quote or a distance rate, never both.
    """
    quantity = _amount(quantity_tonnes, "Quantity", allow_zero=False)
    material_rate = _amount(material_price_per_tonne, "Material price per tonne")
    distance = _amount(distance_km, "Distance", allow_zero=False)
    capacity = _amount(vehicle_capacity_tonnes, "Vehicle capacity", allow_zero=False)
    if (cost_per_trip is None) == (cost_per_km is None):
        raise ValueError("Enter exactly one transport rate: cost per trip or cost per kilometre.")
    if cost_per_trip is not None:
        rate_per_trip = _amount(cost_per_trip, "Cost per trip")
    else:
        rate_per_trip = distance * _amount(cost_per_km, "Cost per kilometre")
    trips = math.ceil(quantity / capacity)
    load = _amount(loading_per_trip, "Loading charge per trip") * trips
    unload = _amount(unloading_per_trip, "Unloading charge per trip") * trips
    other = _amount(other_per_trip, "Other charge per trip") * trips + _amount(other_total, "Other total charges")
    material = quantity * material_rate
    transport = trips * rate_per_trip
    processing = quantity * _amount(processing_cost_per_tonne, "Processing cost per tonne")
    testing = _amount(testing_cost, "Testing cost")
    handling = load + unload
    total = material + transport + handling + processing + testing + other
    return CostBreakdown(
        quantity, material_rate, distance, capacity, trips, rate_per_trip,
        material, transport, load, unload, handling, processing, testing,
        other, total, total / quantity,
    )


@dataclass(frozen=True)
class ProcessingEconomics:
    input_quantity_tonnes: float
    current_unprocessed_price_per_tonne: float
    processing_cost_per_tonne: float
    expected_usable_output_tonnes: float
    additional_testing_cost: float
    estimated_post_processing_price_per_tonne: float
    total_processing_cost: float
    current_gross_revenue: float
    projected_revenue: float
    projected_net_return: float
    net_uplift_vs_unprocessed: float
    cost_per_usable_tonne: float
    retesting_status: str = "Retesting required"


def calculate_processing_economics(
    *, input_quantity_tonnes, current_unprocessed_price_per_tonne, processing_cost_per_tonne,
    expected_usable_output_tonnes, additional_testing_cost,
    estimated_post_processing_price_per_tonne,
) -> ProcessingEconomics:
    quantity = _amount(input_quantity_tonnes, "Input quantity", allow_zero=False)
    output = _amount(expected_usable_output_tonnes, "Expected usable output", allow_zero=False)
    if output > quantity:
        raise ValueError("Expected usable output cannot exceed input quantity.")
    processing_rate = _amount(processing_cost_per_tonne, "Processing cost per tonne")
    current_rate = _amount(current_unprocessed_price_per_tonne, "Current unprocessed price per tonne")
    testing = _amount(additional_testing_cost, "Additional testing cost")
    sale_rate = _amount(estimated_post_processing_price_per_tonne, "Estimated post-processing price")
    total_processing = quantity * processing_rate + testing
    revenue = output * sale_rate
    net = revenue - total_processing
    current_revenue = quantity * current_rate
    return ProcessingEconomics(
        quantity, current_rate, processing_rate, output, testing, sale_rate,
        total_processing, current_revenue, revenue, net, net-current_revenue,
        total_processing / output,
    )


def compare_transport_quotations(
    quotations: list[TransportQuotation], *, material_price_per_tonne,
    processing_cost_per_tonne=0.0, testing_cost=0.0, other_total=0.0,
) -> list[dict]:
    """Compare quotations for the same required shipment and sort by landed cost."""
    comparisons = []
    for quote in quotations:
        if quote.status != "Available":
            continue
        result = calculate_delivered_cost(
            quantity_tonnes=quote.quantity_tonnes,
            material_price_per_tonne=material_price_per_tonne,
            distance_km=quote.distance_km,
            vehicle_capacity_tonnes=quote.vehicle_capacity_tonnes,
            cost_per_trip=quote.cost_per_trip,
            cost_per_km=quote.cost_per_km,
            loading_per_trip=quote.loading_per_trip,
            unloading_per_trip=quote.unloading_per_trip,
            processing_cost_per_tonne=processing_cost_per_tonne,
            testing_cost=testing_cost,
            other_per_trip=quote.other_charges_per_trip,
            other_total=other_total,
        )
        comparisons.append({"quotation": quote, "breakdown": result})
    return sorted(comparisons, key=lambda item: (item["breakdown"].total_delivered_cost, item["quotation"].id))


def save_transporter_profile(
    session: Session, *, user_id: int, company_name, contact_details,
    starting_location, service_locations, vehicle_type,
    vehicle_capacity_tonnes, cost_per_km=None, quoted_trip_cost=None,
    additional_charges_per_trip=0.0, availability_status="Available",
) -> Transporter:
    user = session.get(MarketplaceUser, user_id)
    if not user or user.role != "Transporter":
        raise ValueError("A signed-in Transporter account is required.")
    if availability_status not in {"Available", "Unavailable", "Limited"}:
        raise ValueError("Availability must be Available, Unavailable, or Limited.")
    if (cost_per_km is None) == (quoted_trip_cost is None):
        raise ValueError("Enter exactly one default rate: cost per kilometre or quoted cost per trip.")
    service_locations = service_locations or []
    if not isinstance(service_locations, list) or any(not str(item).strip() for item in service_locations):
        raise ValueError("Service locations must be a list of non-empty locations.")
    normalized = {
        "user_id": user_id,
        "company_name": _required_text(company_name, "Company name", 200),
        "contact_details": str(contact_details or "").strip()[:250],
        "starting_location": _required_text(starting_location, "Starting location"),
        "service_locations_json": json.dumps([str(item).strip()[:250] for item in service_locations]),
        "vehicle_type": _required_text(vehicle_type, "Vehicle type", 120),
        "vehicle_capacity_tonnes": _amount(vehicle_capacity_tonnes, "Vehicle capacity", allow_zero=False),
        "cost_per_km": None if cost_per_km is None else _amount(cost_per_km, "Cost per kilometre"),
        "quoted_trip_cost": None if quoted_trip_cost is None else _amount(quoted_trip_cost, "Quoted trip cost"),
        "additional_charges_per_trip": _amount(additional_charges_per_trip, "Additional charges per trip"),
        "availability_status": availability_status,
    }
    profile = session.scalar(select(Transporter).where(Transporter.user_id == user_id))
    try:
        if profile is None:
            profile = Transporter(**normalized)
            session.add(profile)
        else:
            for key, value in normalized.items():
                setattr(profile, key, value)
        session.commit()
        session.refresh(profile)
        return profile
    except Exception:
        session.rollback()
        raise


def create_transport_quotation(
    session: Session, *, actor_user_id: int, requirement_id: int,
    listing_id: int, origin, destination, distance_km, vehicle_type,
    vehicle_capacity_tonnes, cost_per_trip=None, cost_per_km=None,
    loading_per_trip=0.0, unloading_per_trip=0.0,
    other_charges_per_trip=0.0, transporter_id=None,
) -> TransportQuotation:
    actor = session.get(MarketplaceUser, actor_user_id)
    requirement = session.get(BuyerRequirement, requirement_id)
    listing = session.get(MarketplaceListing, listing_id)
    if not actor or actor.role not in {"Supplier", "Transporter"}:
        raise ValueError("A Supplier or Transporter account is required to submit a quotation.")
    if not requirement or requirement.status != "Active":
        raise ValueError("An active buyer requirement is required.")
    if not listing or listing.status != "Active":
        raise ValueError("An active supplier listing is required.")
    batch = session.get(AshBatch, listing.batch_pk)
    if batch.ash_type.casefold() != requirement.ash_type.casefold():
        raise ValueError("Listing ash type does not match this buyer requirement.")
    if available_listing_quantity(session, listing.id) < requirement.required_quantity:
        raise ValueError("Listing does not have enough unreserved quantity for this requirement.")
    if requirement.delivery_location.casefold() not in str(destination).casefold():
        raise ValueError("Quotation destination must include the buyer's required delivery location.")
    if actor.role == "Supplier" and listing.supplier_id != actor_user_id:
        raise ValueError("Suppliers may quote transport only for their own listings.")
    if listing.supplier_id == requirement.buyer_id:
        raise ValueError("Buyer and supplier must be separate accounts.")
    if (cost_per_trip is None) == (cost_per_km is None):
        raise ValueError("Enter exactly one rate: cost per trip or cost per kilometre.")
    capacity = _amount(vehicle_capacity_tonnes, "Vehicle capacity", allow_zero=False)
    quantity = float(requirement.required_quantity)
    trips = math.ceil(quantity / capacity)
    if actor.role == "Transporter":
        profile = session.scalar(select(Transporter).where(Transporter.user_id == actor_user_id))
        if not profile or profile.availability_status == "Unavailable":
            raise ValueError("Create an available transporter profile before quoting.")
        if transporter_id is not None and transporter_id != profile.id:
            raise ValueError("Transporters may quote only under their own transporter profile.")
        transporter_id = profile.id
        capacity = float(profile.vehicle_capacity_tonnes)
        vehicle_type = profile.vehicle_type
        trips = math.ceil(quantity / capacity)
    quote = TransportQuotation(
        quoted_by_user_id=actor_user_id,
        transporter_id=transporter_id,
        supplier_id=listing.supplier_id,
        buyer_id=requirement.buyer_id,
        batch_pk=listing.batch_pk,
        listing_id=listing.id,
        requirement_id=requirement.id,
        origin=_required_text(origin, "Origin"),
        destination=_required_text(destination, "Destination"),
        distance_km=_amount(distance_km, "Distance", allow_zero=False),
        quantity_tonnes=quantity,
        vehicle_type=_required_text(vehicle_type, "Vehicle type", 120),
        vehicle_capacity_tonnes=capacity,
        number_of_trips=trips,
        cost_per_trip=None if cost_per_trip is None else _amount(cost_per_trip, "Cost per trip"),
        cost_per_km=None if cost_per_km is None else _amount(cost_per_km, "Cost per kilometre"),
        loading_per_trip=_amount(loading_per_trip, "Loading charge per trip"),
        unloading_per_trip=_amount(unloading_per_trip, "Unloading charge per trip"),
        other_charges_per_trip=_amount(other_charges_per_trip, "Other charges per trip"),
    )
    try:
        session.add(quote)
        session.commit()
        session.refresh(quote)
        return quote
    except Exception:
        session.rollback()
        raise


def save_cost_estimate(
    session: Session, *, created_by_user_id: int, requirement_id: int,
    listing_id: int, transport_quotation_id=None, distance_km=None,
    vehicle_capacity_tonnes=None, cost_per_trip=None, cost_per_km=None,
    loading_per_trip=0.0, unloading_per_trip=0.0,
    processing_cost_per_tonne=0.0, testing_cost=0.0,
    other_per_trip=0.0, other_total=0.0,
    supplier_applicable_costs=0.0, baseline_delivered_cost=None,
) -> CostEstimate:
    actor = session.get(MarketplaceUser, created_by_user_id)
    requirement = session.get(BuyerRequirement, requirement_id)
    listing = session.get(MarketplaceListing, listing_id)
    if not actor or actor.role not in {"Buyer", "Supplier", "Administrator"}:
        raise ValueError("Buyer, Supplier, or Administrator access is required.")
    if not requirement or not listing or listing.status != "Active":
        raise ValueError("Select an active buyer requirement and supplier listing.")
    batch = session.get(AshBatch, listing.batch_pk)
    if batch.ash_type.casefold() != requirement.ash_type.casefold():
        raise ValueError("Listing ash type does not match this buyer requirement.")
    if available_listing_quantity(session, listing.id) < requirement.required_quantity:
        raise ValueError("Listing does not have enough unreserved quantity for this requirement.")
    if actor.role == "Buyer" and actor.id != requirement.buyer_id:
        raise ValueError("Buyers may estimate costs only for their own requirements.")
    if actor.role == "Supplier" and actor.id != listing.supplier_id:
        raise ValueError("Suppliers may estimate costs only for their own listings.")
    if transport_quotation_id is not None:
        quote = session.get(TransportQuotation, transport_quotation_id)
        if not quote or quote.status != "Available":
            raise ValueError("Selected transport quotation is unavailable.")
        if quote.requirement_id != requirement.id or quote.listing_id != listing.id:
            raise ValueError("Transport quotation must match the selected buyer requirement and supplier listing.")
        distance_km = quote.distance_km
        vehicle_capacity_tonnes = quote.vehicle_capacity_tonnes
        cost_per_trip, cost_per_km = quote.cost_per_trip, quote.cost_per_km
        loading_per_trip = quote.loading_per_trip
        unloading_per_trip = quote.unloading_per_trip
        other_per_trip = quote.other_charges_per_trip
    elif distance_km is None or vehicle_capacity_tonnes is None:
        raise ValueError("A transport quotation or manual distance and vehicle capacity are required.")
    breakdown = calculate_delivered_cost(
        quantity_tonnes=requirement.required_quantity,
        material_price_per_tonne=listing.price_per_tonne,
        distance_km=distance_km,
        vehicle_capacity_tonnes=vehicle_capacity_tonnes,
        cost_per_trip=cost_per_trip,
        cost_per_km=cost_per_km,
        loading_per_trip=loading_per_trip,
        unloading_per_trip=unloading_per_trip,
        processing_cost_per_tonne=processing_cost_per_tonne,
        testing_cost=testing_cost,
        other_per_trip=other_per_trip,
        other_total=other_total,
    )
    supplier_costs = _amount(supplier_applicable_costs, "Supplier applicable costs")
    baseline = None if baseline_delivered_cost is None else _amount(baseline_delivered_cost, "Alternative delivered cost")
    gross = breakdown.material_cost
    estimate = CostEstimate(
        created_by_user_id=actor.id,
        buyer_id=requirement.buyer_id,
        supplier_id=listing.supplier_id,
        batch_pk=listing.batch_pk,
        listing_id=listing.id,
        requirement_id=requirement.id,
        transport_quotation_id=transport_quotation_id,
        quantity_tonnes=breakdown.quantity_tonnes,
        material_price_per_tonne=breakdown.material_price_per_tonne,
        distance_km=breakdown.distance_km,
        vehicle_capacity_tonnes=breakdown.vehicle_capacity_tonnes,
        number_of_trips=breakdown.number_of_trips,
        material_cost=breakdown.material_cost,
        transport_cost=breakdown.transport_cost,
        loading_cost=breakdown.loading_cost,
        unloading_cost=breakdown.unloading_cost,
        processing_cost=breakdown.processing_cost,
        testing_cost=breakdown.testing_cost,
        other_cost=breakdown.other_cost,
        total_delivered_cost=breakdown.total_delivered_cost,
        delivered_cost_per_tonne=breakdown.delivered_cost_per_tonne,
        supplier_gross_revenue=gross,
        supplier_applicable_costs=supplier_costs,
        supplier_estimated_net_return=gross - supplier_costs,
        baseline_delivered_cost=baseline,
        potential_savings=None if baseline is None else baseline - breakdown.total_delivered_cost,
        assumptions_json=json.dumps({
            "transport_source": f"quotation:{transport_quotation_id}" if transport_quotation_id else "manual user quotation",
            "material_price_source": "active supplier listing",
            "handling_and_other_charges": "entered per trip",
            "testing_cost": "entered as a fixed total",
            "supplier_cost_responsibility": "entered explicitly by the estimator; no payer is assumed",
            "savings_baseline": "user-entered alternative total" if baseline is not None else None,
            "calculation": asdict(breakdown),
        }),
    )
    try:
        session.add(estimate)
        session.commit()
        session.refresh(estimate)
        return estimate
    except Exception:
        session.rollback()
        raise


def save_processing_estimate(
    session: Session, *, created_by_user_id: int, batch_pk: int,
    input_quantity_tonnes, current_unprocessed_price_per_tonne, processing_cost_per_tonne,
    expected_usable_output_tonnes, additional_testing_cost,
    estimated_post_processing_price_per_tonne, quality_evaluation_id=None,
) -> ProcessingCostEstimate:
    actor = session.get(MarketplaceUser, created_by_user_id)
    if not actor or actor.role not in {"Supplier", "Administrator"}:
        raise ValueError("Supplier or Administrator access is required.")
    batch = session.get(AshBatch, batch_pk)
    if not batch:
        raise ValueError("Selected ash batch does not exist.")
    if actor.role == "Supplier":
        owned = session.scalar(select(func.count(MarketplaceListing.id)).where(
            MarketplaceListing.supplier_id == actor.id,
            MarketplaceListing.batch_pk == batch_pk,
        ))
        if not owned:
            raise ValueError("Suppliers may assess processing only for a batch in their listings.")
    evaluation = None
    if quality_evaluation_id is not None:
        evaluation = session.get(QualityEvaluation, quality_evaluation_id)
        if not evaluation or evaluation.batch_pk != batch_pk:
            raise ValueError("The selected quality evaluation must belong to this batch.")
    economics = calculate_processing_economics(
        input_quantity_tonnes=input_quantity_tonnes,
        current_unprocessed_price_per_tonne=current_unprocessed_price_per_tonne,
        processing_cost_per_tonne=processing_cost_per_tonne,
        expected_usable_output_tonnes=expected_usable_output_tonnes,
        additional_testing_cost=additional_testing_cost,
        estimated_post_processing_price_per_tonne=estimated_post_processing_price_per_tonne,
    )
    if economics.input_quantity_tonnes > batch.quantity_tonnes:
        raise ValueError("Processing input cannot exceed the registered batch quantity.")
    record = ProcessingCostEstimate(
        created_by_user_id=actor.id,
        batch_pk=batch_pk,
        quality_evaluation_id=quality_evaluation_id,
        input_quantity_tonnes=economics.input_quantity_tonnes,
        current_unprocessed_price_per_tonne=economics.current_unprocessed_price_per_tonne,
        processing_cost_per_tonne=economics.processing_cost_per_tonne,
        expected_usable_output_tonnes=economics.expected_usable_output_tonnes,
        additional_testing_cost=economics.additional_testing_cost,
        estimated_post_processing_price_per_tonne=economics.estimated_post_processing_price_per_tonne,
        total_processing_cost=economics.total_processing_cost,
        current_gross_revenue=economics.current_gross_revenue,
        projected_revenue=economics.projected_revenue,
        projected_net_return=economics.projected_net_return,
        net_uplift_vs_unprocessed=economics.net_uplift_vs_unprocessed,
        cost_per_usable_tonne=economics.cost_per_usable_tonne,
        assumptions_json=json.dumps({
            "processing_improves_quality": "not assumed",
            "quality_approval": "requires actual reprocessing, fresh sampling, laboratory results, verification, and a new Step 4 evaluation",
            "calculation": asdict(economics),
        }),
    )
    try:
        session.add(record)
        session.commit()
        session.refresh(record)
        return record
    except Exception:
        session.rollback()
        raise
