"""Create an isolated, repeatable, clearly simulated ASHLOOP demo dataset.

The utility defaults to ``data/ashloop_demo.db`` and deliberately ignores the
normal ``ASHLOOP_DB_PATH`` setting. Use ``ASHLOOP_DEMO_DB_PATH`` to choose a
different demo-only file. The production/default ``data/ashloop.db`` is never
selected by this script.
"""
from __future__ import annotations

import os
import re
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

from sqlalchemy import func, select, text

PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_PRODUCTION_DB = (PROJECT_DIR / "data" / "ashloop.db").resolve()
DEMO_DB_PATH = Path(
    os.environ.get("ASHLOOP_DEMO_DB_PATH", PROJECT_DIR / "data" / "ashloop_demo.db")
).expanduser().resolve()
if DEMO_DB_PATH == DEFAULT_PRODUCTION_DB:
    raise SystemExit("Refusing to seed the default application database; use a separate demo database.")
os.environ["ASHLOOP_DB_PATH"] = str(DEMO_DB_PATH)

from database.connection import SessionLocal, initialize_database  # noqa: E402
from database.marketplace_models import (  # noqa: E402
    BuyerEnquiry,
    BuyerRequirement,
    CostEstimate,
    EnquiryResponse,
    MarketplaceListing,
    MarketplaceNotification,
    MarketplacePlant,
    MarketplaceUser,
    OrderFulfillmentEvent,
    PurchaseOrder,
    ProcessingCostEstimate,
    TransportQuotation,
    Transporter,
)
from database.models import (  # noqa: E402
    ApplicationSpecification,
    AshBatch,
    AshSample,
    BatchHistory,
    EvaluationParameter,
    LaboratoryResult,
    QualityEvaluation,
    SpecificationRequirement,
)
from database.operations import (  # noqa: E402
    add_specification_requirement,
    create_specification,
    record_laboratory_result,
    set_batch_hold,
    update_result_verification,
)
from database.pond_models import (  # noqa: E402
    AshPond,
    EnvironmentalInspection,
    PondInventoryRecord,
    RecoveryAssessment,
)
from marketplace import (  # noqa: E402
    add_plant,
    add_requirement,
    create_purchase_order,
    find_matches,
    publish_listing,
    register_user,
    respond_to_enquiry,
    send_enquiry,
    set_enquiry_status,
    update_order_status,
)
from cost_optimization import (  # noqa: E402
    create_transport_quotation,
    save_cost_estimate,
    save_processing_estimate,
    save_transporter_profile,
)
from pond_management import (  # noqa: E402
    create_recovery_assessment,
    record_inspection,
    record_inventory,
    register_pond,
)
from quality_evaluation import evaluate_batch  # noqa: E402


DEMO_TAG = "SIMULATED DEMO DATA"
DEMO_PASSWORD = "DemoPass!2026"
DEMO_ADMIN_EMAIL = "demo.admin@ashloop.invalid"
DEMO_ADMIN_TOKEN = "SIMULATED-DEMO-BOOTSTRAP-ONLY"
PLANT_LOCATIONS = [
    ("PLT-01", "North Valley Thermal Station", "Vidarbha, Maharashtra", "Nagpur Industrial Zone"),
    ("PLT-02", "Eastern Basin Thermal Station", "Angul, Odisha", "Angul Works District"),
    ("PLT-03", "Coastal Ridge Thermal Station", "Kutch, Gujarat", "Kutch Industrial Park"),
]
BUYER_COMPANIES = [
    ("B01", "Deccan Cement Works", "Cement"),
    ("B02", "Eastern ReadyMix Industries", "Ready-mix concrete"),
    ("B03", "Kutch Precast Materials", "Precast masonry"),
    ("B04", "Central Infrastructure Fill", "Engineered fill"),
    ("B05", "Riverbend Cement Products", "Cement"),
    ("B06", "Basin Concrete Systems", "Ready-mix concrete"),
    ("B07", "Summit Block and Grout", "Precast masonry"),
    ("B08", "Coastal Earthworks Materials", "Engineered fill"),
]
TRANSPORTER_COMPANIES = [
    ("TRN-01", "DemoLine Bulk Logistics", "Nagpur Industrial Zone"),
    ("TRN-02", "Basin Haulage Cooperative", "Angul Works District"),
    ("TRN-03", "Coastal Materials Transit", "Kutch Industrial Park"),
]
APPLICATIONS = {
    "cement": {
        "application": "Cement replacement",
        "specification": "SIM-DEMO-SPEC-CEMENT",
        "industry": "Cement manufacturing",
        "limits": [
            ("Moisture", "%", "max", None, 2.5, 2.0),
            ("Loss on Ignition", "%", "max", None, 5.0, 1.0),
            ("Fineness", "% passing 45 um", "min", 72.0, None, 2.0),
            ("Silica (SiO2)", "%", "min", 50.0, None, 2.0),
        ],
    },
    "concrete": {
        "application": "Ready-mix concrete",
        "specification": "SIM-DEMO-SPEC-READY-MIX",
        "industry": "Concrete products",
        "limits": [
            ("Moisture", "%", "max", None, 3.0, 2.0),
            ("Loss on Ignition", "%", "max", None, 5.0, 1.0),
            ("Fineness", "% passing 45 um", "min", 70.0, None, 2.0),
            ("Silica (SiO2)", "%", "min", 45.0, None, 1.0),
        ],
    },
    "masonry": {
        "application": "Precast masonry",
        "specification": "SIM-DEMO-SPEC-MASONRY",
        "industry": "Precast blocks and grout",
        "limits": [
            ("Moisture", "%", "max", None, 4.0, 1.0),
            ("Loss on Ignition", "%", "max", None, 6.0, 1.0),
            ("Fineness", "% passing 45 um", "min", 65.0, None, 2.0),
            ("Silica (SiO2)", "%", "min", 40.0, None, 1.0),
        ],
    },
    "fill": {
        "application": "Engineered fill",
        "specification": "SIM-DEMO-SPEC-FILL",
        "industry": "Infrastructure materials",
        "limits": [
            ("Moisture", "%", "max", None, 5.0, 1.0),
            ("Loss on Ignition", "%", "max", None, 8.0, 1.0),
            ("Fineness", "% passing 45 um", "min", 60.0, None, 1.0),
            ("Silica (SiO2)", "%", "min", 35.0, None, 1.0),
        ],
    },
}

# Each value set is synthetic and illustrative. No value is asserted to be a
# real sample, a certified test, or a regulatory/industry limit.
BATCHES = [
    {"plant": 0, "ash": "Class F fly ash", "tonnes": 3_200, "app": "cement", "condition": "suitable", "values": {"Moisture": 1.2, "Loss on Ignition": 3.1, "Fineness": 79.0, "Silica (SiO2)": 54.2, "Alumina (Al2O3)": 24.1, "Iron Oxide (Fe2O3)": 6.3, "Calcium Oxide (CaO)": 4.0}},
    {"plant": 1, "ash": "Class F fly ash", "tonnes": 2_850, "app": "concrete", "condition": "suitable", "values": {"Moisture": 1.6, "Loss on Ignition": 3.6, "Fineness": 76.0, "Silica (SiO2)": 52.6, "Alumina (Al2O3)": 25.0, "Iron Oxide (Fe2O3)": 6.0, "Calcium Oxide (CaO)": 3.8}},
    {"plant": 2, "ash": "Class F fly ash", "tonnes": 2_100, "app": "masonry", "condition": "suitable", "values": {"Moisture": 2.1, "Loss on Ignition": 4.1, "Fineness": 71.0, "Silica (SiO2)": 49.5, "Alumina (Al2O3)": 23.6, "Iron Oxide (Fe2O3)": 7.1, "Calcium Oxide (CaO)": 4.5}},
    {"plant": 0, "ash": "Class F fly ash", "tonnes": 3_750, "app": "fill", "condition": "suitable", "values": {"Moisture": 3.3, "Loss on Ignition": 6.0, "Fineness": 65.0, "Silica (SiO2)": 42.0, "Alumina (Al2O3)": 27.1, "Iron Oxide (Fe2O3)": 8.0, "Calcium Oxide (CaO)": 5.0}},
    {"plant": 1, "ash": "Class F fly ash", "tonnes": 2_600, "app": "cement", "condition": "processing", "values": {"Moisture": 1.9, "Loss on Ignition": 6.2, "Fineness": 68.0, "Silica (SiO2)": 53.0, "Alumina (Al2O3)": 24.5, "Iron Oxide (Fe2O3)": 6.7, "Calcium Oxide (CaO)": 4.2}},
    {"plant": 2, "ash": "Class F fly ash", "tonnes": 2_400, "app": "concrete", "condition": "processing", "values": {"Moisture": 3.8, "Loss on Ignition": 4.0, "Fineness": 73.0, "Silica (SiO2)": 48.4, "Alumina (Al2O3)": 25.2, "Iron Oxide (Fe2O3)": 6.5, "Calcium Oxide (CaO)": 4.1}},
    {"plant": 0, "ash": "Class F fly ash", "tonnes": 1_950, "app": "cement", "condition": "processing", "values": {"Moisture": 2.0, "Loss on Ignition": 4.2, "Fineness": 76.0, "Silica (SiO2)": 47.0, "Alumina (Al2O3)": 25.1, "Iron Oxide (Fe2O3)": 7.4, "Calcium Oxide (CaO)": 4.4}},
    {"plant": 2, "ash": "Class F fly ash", "tonnes": 1_700, "app": "masonry", "condition": "processing", "values": {"Moisture": 2.8, "Loss on Ignition": 5.8, "Fineness": 63.0, "Silica (SiO2)": 44.0, "Alumina (Al2O3)": 26.0, "Iron Oxide (Fe2O3)": 7.0, "Calcium Oxide (CaO)": 4.9}},
    {"plant": 1, "ash": "Class F fly ash", "tonnes": 2_950, "app": "concrete", "condition": "processing", "values": {"Moisture": 2.2, "Loss on Ignition": 6.4, "Fineness": 72.0, "Silica (SiO2)": 48.1, "Alumina (Al2O3)": 25.7, "Iron Oxide (Fe2O3)": 6.8, "Calcium Oxide (CaO)": 4.6}},
    {"plant": 0, "ash": "Class F fly ash", "tonnes": 2_250, "app": "cement", "condition": "hold", "values": {"Moisture": 1.5, "Loss on Ignition": 3.4, "Fineness": 78.0, "Silica (SiO2)": 54.0, "Alumina (Al2O3)": 23.8, "Iron Oxide (Fe2O3)": 6.2, "Calcium Oxide (CaO)": 3.9}},
    {"plant": 1, "ash": "Class C fly ash", "tonnes": 1_650, "app": "cement", "condition": "unmatched", "values": {"Moisture": 1.7, "Loss on Ignition": 3.9, "Fineness": 75.0, "Silica (SiO2)": 51.0, "Alumina (Al2O3)": 22.5, "Iron Oxide (Fe2O3)": 5.8, "Calcium Oxide (CaO)": 17.5}},
    {"plant": 2, "ash": "Class F fly ash", "tonnes": 1_400, "app": "concrete", "condition": "testing", "values": {"Moisture": 1.8, "Loss on Ignition": 3.5, "Fineness": 74.0, "Silica (SiO2)": 50.5, "Alumina (Al2O3)": 24.0, "Iron Oxide (Fe2O3)": 6.2, "Calcium Oxide (CaO)": 4.1}},
]

REPORT_PARAMETERS = [
    ("Moisture", "%", "Gravimetric moisture panel"),
    ("Loss on Ignition", "%", "Illustrative loss-on-ignition panel"),
    ("Fineness", "% passing 45 um", "Illustrative sieve fineness panel"),
    ("Silica (SiO2)", "%", "Illustrative XRF composition panel"),
    ("Alumina (Al2O3)", "%", "Illustrative XRF composition panel"),
    ("Iron Oxide (Fe2O3)", "%", "Illustrative XRF composition panel"),
    ("Calcium Oxide (CaO)", "%", "Illustrative XRF composition panel"),
]
PASSING_REQUIREMENTS = [
    {"buyer": 0, "batch": 0, "application": "cement", "quantity": 160, "location": "Nagpur Industrial Zone", "budget": 4_000},
    {"buyer": 1, "batch": 1, "application": "concrete", "quantity": 200, "location": "Angul Works District", "budget": 3_800},
    {"buyer": 2, "batch": 2, "application": "masonry", "quantity": 90, "location": "Kutch Industrial Park", "budget": 3_400},
    {"buyer": 3, "batch": 3, "application": "fill", "quantity": 280, "location": "Nagpur Industrial Zone", "budget": 3_000},
    {"buyer": 4, "batch": 0, "application": "cement", "quantity": 220, "location": "Angul Works District", "budget": 4_100},
    {"buyer": 5, "batch": 1, "application": "concrete", "quantity": 150, "location": "Kutch Industrial Park", "budget": 3_900},
    {"buyer": 6, "batch": 2, "application": "masonry", "quantity": 130, "location": "Nagpur Industrial Zone", "budget": 3_500},
    {"buyer": 7, "batch": 3, "application": "fill", "quantity": 180, "location": "Angul Works District", "budget": 3_100},
    {"buyer": 0, "batch": 0, "application": "cement", "quantity": 300, "location": "Kutch Industrial Park", "budget": 4_200},
    {"buyer": 1, "batch": 0, "application": "cement", "quantity": 1_800, "location": "Nagpur Industrial Zone", "budget": 4_500},
]
ORDER_REQUIREMENT_INDICES = [0, 1, 2, 3, 4, 5]
TARGET_ORDER_STATUS = ["Delivered", "Delivered", "Dispatched", "Processing", "Confirmed", "Pending confirmation"]
DELIVERY_AREAS = "Nagpur Industrial Zone; Angul Works District; Kutch Industrial Park"
# Scenario dates are relative to the seed day, span about 12 weeks, and stay
# deterministic by batch/requirement/order rather than using random offsets.
BATCH_AGE_DAYS = [88, 82, 76, 70, 62, 56, 50, 44, 36, 28, 18, 3]
REQUIREMENT_DAY_OFFSETS = [5, 5, 5, 5, 21, 17, 27, 25, 39, 49]
POND_MOVEMENT_AGE_DAYS = [[82, 42], [78, 38], [74, 34]]
POND_INSPECTION_AGE_DAYS = [76, 45, 14]
POND_ASSESSMENT_AGE_DAYS = [70, 40, 10]


def _at(day: date, hour: int = 9) -> datetime:
    return datetime.combine(day, time(hour, 0))


def _label_assumptions(raw: str) -> str:
    assumptions = json.loads(raw or "{}")
    assumptions["record_label"] = DEMO_TAG
    assumptions["historical_scenario"] = "Synthetic presentation sequence; not a real plant or transaction record."
    return json.dumps(assumptions, sort_keys=True)


def _demo_email(code: str) -> str:
    return f"{code.casefold()}@ashloop.invalid"


def _ensure_user(session, *, code, role, company, location, industry="", contact="SIMULATED DEMO CONTACT"):
    email = _demo_email(code)
    existing = session.scalar(select(MarketplaceUser).where(MarketplaceUser.email == email))
    if existing:
        if existing.role != role or not existing.company_name.startswith("SIMULATED DEMO"):
            raise RuntimeError(f"Refusing to reuse non-demo account {email}.")
        return existing
    if role == "Administrator":
        os.environ.setdefault("ASHLOOP_ADMIN_BOOTSTRAP_TOKEN", DEMO_ADMIN_TOKEN)
        return register_user(
            session,
            email=email,
            password=DEMO_PASSWORD,
            role=role,
            company_name=company,
            industry_type=industry,
            contact_person=contact,
            location=location,
            business_description=f"{DEMO_TAG}. Synthetic presentation account only.",
            admin_bootstrap_token=os.environ["ASHLOOP_ADMIN_BOOTSTRAP_TOKEN"],
        )
    return register_user(
        session,
        email=email,
        password=DEMO_PASSWORD,
        role=role,
        company_name=company,
        industry_type=industry,
        contact_person=contact,
        location=location,
        contact_details="SIMULATED DEMO CONTACT · not a real business contact",
        business_description=f"{DEMO_TAG}. Synthetic, non-commercial demonstration account.",
    )


def _ensure_plant(session, supplier_id, plant_id, name, location):
    existing = session.scalar(
        select(MarketplacePlant).where(
            MarketplacePlant.supplier_id == supplier_id,
            MarketplacePlant.name == f"{plant_id} · {name}",
        )
    )
    if existing:
        return existing
    return add_plant(session, supplier_id=supplier_id, name=f"{plant_id} · {name}", location=location)


def _ensure_specification(session, definition):
    spec_name = definition["specification"]
    existing = session.scalar(
        select(ApplicationSpecification).where(
            ApplicationSpecification.specification_name == spec_name,
            ApplicationSpecification.buyer_name == f"{DEMO_TAG} · configurable example",
        )
    )
    if existing:
        return existing
    spec = create_specification(
        session,
        application_name=definition["application"],
        specification_name=spec_name,
        buyer_name=f"{DEMO_TAG} · configurable example",
        industry_type=definition["industry"],
        reference=f"{DEMO_TAG} · no external standard or regulatory reference",
        description=(
            "Illustrative synthetic limits for demonstrating configured matching only. "
            "These are not industrial specifications, buyer contracts, certification criteria, or regulatory limits."
        ),
        additional_conditions=f"{DEMO_TAG}; replace with authorized application requirements before operational use.",
        processing_recommended_on_failure=True,
    )
    for name, unit, operator, minimum, maximum, weight in definition["limits"]:
        add_specification_requirement(
            session,
            specification_id=spec.id,
            parameter_name=name,
            measurement_unit=unit,
            comparison_operator=operator,
            minimum_value=minimum,
            maximum_value=maximum,
            weight=weight,
        )
    return spec


def _ensure_batch(session, index, row, supplier_id, plant_name, today):
    batch_id = f"SIM-DEMO-ASH-{index:03d}"
    existing = session.scalar(select(AshBatch).where(AshBatch.batch_id == batch_id))
    if existing:
        if not existing.description.startswith(DEMO_TAG):
            raise RuntimeError(f"Refusing to reuse non-demo batch {batch_id}.")
        return existing
    production_date = today - timedelta(days=BATCH_AGE_DAYS[index - 1])
    batch = AshBatch(
        batch_id=batch_id,
        power_plant=plant_name,
        ash_type=row["ash"],
        quantity_tonnes=float(row["tonnes"]),
        production_date=production_date,
        supplier_id=supplier_id,
        description=(
            f"{DEMO_TAG}. Synthetic illustrative batch from {plant_name}. "
            f"Demo case: {row['condition']}. Not a real weighbridge or production record."
        ),
        registered_at=datetime.combine(production_date, time(8, 15)),
        on_hold=row["condition"] == "hold",
    )
    session.add(batch)
    session.flush()
    session.add(BatchHistory(
        batch_pk=batch.id,
        event_type="batch_registered",
        summary=f"{DEMO_TAG}: {batch_id} registered with illustrative quantity {batch.quantity_tonnes:g} MT.",
        occurred_at=datetime.combine(production_date, time(8, 15)),
    ))
    session.commit()
    return batch


def _ensure_sample(session, batch, index, report_date):
    sample_id = f"SIM-DEMO-SAMPLE-{index:03d}"
    existing = session.scalar(select(AshSample).where(AshSample.sample_id == sample_id))
    if existing:
        if existing.batch_pk != batch.id or not existing.remarks.startswith(DEMO_TAG):
            raise RuntimeError(f"Refusing to reuse non-demo sample {sample_id}.")
        return existing
    sample = AshSample(
        sample_id=sample_id,
        batch_pk=batch.id,
        collection_date=report_date - timedelta(days=1),
        sampling_method="SIMULATED DEMO composite sample protocol",
        collector="SIMULATED DEMO quality operations",
        laboratory="SIMULATED DEMO laboratory · illustrative only",
        remarks=f"{DEMO_TAG}; report package SIM-DEMO-COA-{index:03d}. Synthetic values, not certified.",
        created_at=datetime.combine(report_date - timedelta(days=1), time(10, 0)),
    )
    session.add(sample)
    session.flush()
    session.add(BatchHistory(
        batch_pk=batch.id,
        event_type="sample_collected",
        summary=f"{DEMO_TAG}: sample {sample_id} collected for report SIM-DEMO-COA-{index:03d}.",
        occurred_at=datetime.combine(sample.collection_date, time(10, 0)),
    ))
    session.commit()
    return sample


def _ensure_lab_results(session, sample, index, batch_row, report_date):
    # Batch 12 intentionally has a partial panel with unverified values. The
    # missing composition results keep it in the incomplete-testing state.
    parameters = REPORT_PARAMETERS if batch_row["condition"] != "testing" else REPORT_PARAMETERS[:3]
    for name, unit, method in parameters:
        report_ref = f"SIM-DEMO-COA-{index:03d}"
        result = session.scalar(select(LaboratoryResult).where(
            LaboratoryResult.sample_pk == sample.id,
            LaboratoryResult.parameter_name == name,
            LaboratoryResult.report_reference == report_ref,
        ))
        if result:
            if result.verification_status == "Pending" and batch_row["condition"] != "testing":
                update_result_verification(
                    session, result_id=result.id, verification_status="Verified",
                    reviewer="SIMULATED DEMO WORKFLOW REVIEW · not independent certification",
                )
            continue
        result = record_laboratory_result(
            session,
            sample_id=sample.sample_id,
            parameter_name=name,
            measured_value=float(batch_row["values"][name]),
            measurement_unit=unit,
            test_date=report_date,
            laboratory="SIMULATED DEMO laboratory · illustrative only",
            test_method=f"{DEMO_TAG}: {method}",
            report_reference=report_ref,
        )
        if batch_row["condition"] != "testing":
            update_result_verification(
                session, result_id=result.id, verification_status="Verified",
                reviewer="SIMULATED DEMO WORKFLOW REVIEW · not independent certification",
            )


def _ensure_requirement(session, index, row, buyers, specs):
    buyer = buyers[row["buyer"]]
    definition = APPLICATIONS[row["application"]]
    ash_type = "Class F fly ash"
    location = row["location"]
    existing = session.scalar(select(BuyerRequirement).where(
        BuyerRequirement.buyer_id == buyer.id,
        BuyerRequirement.application == definition["application"],
        BuyerRequirement.delivery_location == location,
        BuyerRequirement.required_quantity == float(row["quantity"]),
    ))
    if existing:
        if not existing.purchase_frequency.startswith("SIMULATED DEMO"):
            raise RuntimeError(
                f"Refusing to reuse buyer requirement #{existing.id} because it is not labeled demo data."
            )
        return existing
    return add_requirement(
        session,
        buyer_id=buyer.id,
        ash_type=ash_type,
        application=definition["application"],
        quantity=float(row["quantity"]),
        delivery_location=location,
        specification_id=specs[row["application"]].id,
        max_delivered_cost=float(row["budget"]),
        delivery_date=date.today() + timedelta(days=21),
        purchase_frequency="SIMULATED DEMO · illustrative monthly requirement",
    )


def _ensure_listing(session, batch, supplier, plant, index):
    existing = session.scalar(select(MarketplaceListing).where(
        MarketplaceListing.batch_pk == batch.id,
        MarketplaceListing.supplier_id == supplier.id,
    ))
    if existing:
        if not existing.delivery_conditions.startswith(DEMO_TAG):
            raise RuntimeError(
                f"Refusing to reuse listing #{existing.id} because it is not labeled demo data."
            )
        return existing
    listing_quantity = min(batch.quantity_tonnes * 0.72, max(500.0, batch.quantity_tonnes - 50.0))
    return publish_listing(
        session,
        supplier_id=supplier.id,
        plant_id=plant.id,
        batch_pk=batch.id,
        quantity=listing_quantity,
        price=[2_450, 2_280, 2_150, 1_950, 2_300, 2_180, 2_260, 2_050, 2_100, 2_400, 2_050, 2_250][index - 1],
        minimum_order=50.0,
        availability_date=date.today(),
        delivery_conditions=(
            f"{DEMO_TAG}; illustrative offer only. Delivery areas: {DELIVERY_AREAS}. "
            "Confirm actual price, quality and logistics before procurement."
        ),
    )


def _ensure_transporter(session, index, user):
    existing = session.scalar(select(Transporter).where(Transporter.user_id == user.id))
    if existing:
        return existing
    _, _, start = TRANSPORTER_COMPANIES[index]
    return save_transporter_profile(
        session,
        user_id=user.id,
        company_name=user.company_name,
        contact_details="SIMULATED DEMO CONTACT · no real carrier",
        starting_location=start,
        service_locations=[area.strip() for area in DELIVERY_AREAS.split(";")],
        vehicle_type=["Bulk tipper", "Covered bulk carrier", "Multi-axle tipper"][index],
        vehicle_capacity_tonnes=[32.0, 36.0, 30.0][index],
        cost_per_km=[92.0, 105.0, 98.0][index],
        additional_charges_per_trip=[450.0, 520.0, 400.0][index],
        availability_status="Available",
    )


def _ensure_transport_quote(session, quote_no, requirement, listing, transporter, index):
    batch = session.get(AshBatch, listing.batch_pk)
    origin = f"SIM-DEMO ORIGIN {quote_no:02d} · {batch.batch_id}"
    existing = session.scalar(select(TransportQuotation).where(
        TransportQuotation.quoted_by_user_id == transporter.id,
        TransportQuotation.requirement_id == requirement.id,
        TransportQuotation.listing_id == listing.id,
        TransportQuotation.origin == origin,
    ))
    if existing:
        return existing
    return create_transport_quotation(
        session,
        actor_user_id=transporter.id,
        requirement_id=requirement.id,
        listing_id=listing.id,
        origin=origin,
        destination=f"SIM-DEMO DESTINATION · {requirement.delivery_location}",
        distance_km=[120.0, 185.0, 95.0, 240.0, 165.0, 210.0, 145.0, 275.0][quote_no - 1],
        vehicle_type="Read from simulated transporter profile",
        vehicle_capacity_tonnes=30.0,
        cost_per_km=[92.0, 105.0, 98.0][index % 3],
        loading_per_trip=420.0 + 20.0 * index,
        unloading_per_trip=380.0 + 15.0 * index,
        other_charges_per_trip=250.0,
        transporter_id=None,
    )


def _ensure_enquiry_and_order(session, order_no, requirement, listing, buyer, supplier, target_status):
    marker = f"SIM-DEMO-ENQ-{order_no:02d}"
    enquiry = session.scalar(select(BuyerEnquiry).where(BuyerEnquiry.message.contains(marker)))
    if enquiry is None:
        enquiry = send_enquiry(
            session,
            buyer_id=buyer.id,
            listing_id=listing.id,
            quantity=float(requirement.required_quantity),
            proposed_price=float(listing.price_per_tonne) * 0.985,
            message=(
                f"{marker} · {DEMO_TAG}. Please confirm illustrative quantity, quality passport, "
                "and delivery terms; synthetic negotiation record."
            ),
        )
    response = session.scalar(select(EnquiryResponse).where(EnquiryResponse.enquiry_id == enquiry.id))
    if response is None:
        respond_to_enquiry(
            session,
            enquiry_id=enquiry.id,
            supplier_id=supplier.id,
            available_quantity=float(requirement.required_quantity),
            quoted_price=float(listing.price_per_tonne),
            delivery_conditions=f"{DEMO_TAG}; no real supply offer or binding quote.",
            expected_dispatch_date=date.today() + timedelta(days=7),
            remarks=f"{DEMO_TAG}; review passport, costs and delivery before a real order.",
        )
    enquiry = session.get(BuyerEnquiry, enquiry.id)
    if enquiry.status not in {"Accepted", "Rejected", "Withdrawn"}:
        set_enquiry_status(session, enquiry_id=enquiry.id, user_id=buyer.id, status="Accepted")
    order = session.scalar(select(PurchaseOrder).where(PurchaseOrder.enquiry_id == enquiry.id))
    if order is None:
        order = create_purchase_order(
            session,
            enquiry_id=enquiry.id,
            buyer_id=buyer.id,
            delivery_location=requirement.delivery_location,
            expected_delivery_date=date.today() + timedelta(days=14),
        )
    _advance_order(session, order, supplier, buyer, target_status)
    return enquiry, session.get(PurchaseOrder, order.id)


def _advance_order(session, order, supplier, buyer, target_status):
    order = session.get(PurchaseOrder, order.id)
    order_rank = {
        "Pending confirmation": 0,
        "Confirmed": 1,
        "Processing": 2,
        "Dispatched": 3,
        "Delivered": 4,
        "Cancelled": -1,
    }
    target_rank = order_rank[target_status]
    if order_rank[order.status] >= target_rank or order.status == "Cancelled":
        return
    path = ["Confirmed", "Processing", "Dispatched", "Delivered"]
    for next_status in path:
        current = session.get(PurchaseOrder, order.id)
        if order_rank[current.status] >= order_rank[next_status]:
            continue
        actor_id = buyer.id if next_status == "Delivered" else supplier.id
        update_order_status(session, order_id=order.id, user_id=actor_id, status=next_status)
        if next_status == target_status:
            break


def _add_history_once(session, batch, event_type, summary, occurred_at):
    existing = session.scalar(select(BatchHistory.id).where(
        BatchHistory.batch_pk == batch.id,
        BatchHistory.event_type == event_type,
        BatchHistory.summary == summary,
    ))
    if existing:
        return
    session.add(BatchHistory(
        batch_pk=batch.id,
        event_type=event_type,
        summary=summary,
        occurred_at=occurred_at,
    ))
    session.commit()


def _ensure_pond_records(session, admin, suppliers, plants, buyers, today):
    pond_specs = [
        {"index": 0, "capacity": 100_000.0, "initial": 62_000.0, "status": "Active", "movements": [(700.0, 300.0, 250.0), (900.0, 500.0, 350.0)]},
        {"index": 1, "capacity": 85_000.0, "initial": 59_000.0, "status": "Active", "movements": [(400.0, 100.0, 180.0), (300.0, 250.0, 220.0)]},
        {"index": 2, "capacity": 95_000.0, "initial": 83_000.0, "status": "Under rehabilitation", "movements": [(500.0, 150.0, 120.0), (350.0, 200.0, 170.0)]},
    ]
    ponds = []
    for spec in pond_specs:
        idx = spec["index"]
        pcode, pname, ploc, _ = PLANT_LOCATIONS[idx]
        pond_id = f"SIM-DEMO-POND-{idx + 1:02d}"
        pond = session.scalar(select(AshPond).where(AshPond.pond_id == pond_id))
        if pond is not None and not pond.remarks.startswith(DEMO_TAG):
            raise RuntimeError(f"Refusing to reuse pond {pond_id} because it is not labeled demo data.")
        if pond is None:
            pond = register_pond(
                session,
                created_by_user_id=suppliers[idx].id,
                pond_id=pond_id,
                power_plant=f"{pcode} · {pname}",
                pond_name=f"{DEMO_TAG} · {pname} ash pond",
                location=ploc,
                total_capacity_tonnes=spec["capacity"],
                initial_inventory_tonnes=spec["initial"],
                pond_area=[31.5, 24.0, 28.5][idx],
                commissioning_date=today - timedelta(days=900 + idx * 80),
                status=spec["status"],
                remarks=f"{DEMO_TAG}; illustrative inventory, not a site survey.",
                warning_capacity_pct=75.0,
                near_capacity_pct=90.0,
                inspection_interval_days=30,
                marketplace_plant_id=plants[idx].id,
            )
        ponds.append(pond)

        for movement_no, movement in enumerate(spec["movements"], start=1):
            movement_date = today - timedelta(days=POND_MOVEMENT_AGE_DAYS[idx][movement_no - 1])
            movement_ref = f"SIM-DEMO-POND-{idx + 1:02d}-MOV-{movement_no:02d}"
            existing = session.scalar(select(PondInventoryRecord).where(
                PondInventoryRecord.pond_pk == pond.id,
                PondInventoryRecord.source_reference == movement_ref,
            ))
            if existing:
                if not existing.source_information.startswith(DEMO_TAG):
                    raise RuntimeError(f"Refusing to reuse movement {movement_ref} because it is not labeled demo data.")
            else:
                record_inventory(
                    session,
                    pond_pk=pond.id,
                    recorded_by_user_id=suppliers[idx].id,
                    record_date=movement_date,
                    inflow_tonnes=movement[0],
                    outflow_tonnes=movement[1],
                    recovered_tonnes=movement[2],
                    source_information=f"{DEMO_TAG} · illustrative shift summary",
                    source_reference=movement_ref,
                )

        inspection_id = f"SIM-DEMO-INSPECTION-{idx + 1:02d}"
        inspection = session.scalar(select(EnvironmentalInspection).where(
            EnvironmentalInspection.inspection_id == inspection_id
        ))
        if inspection and not inspection.remarks.startswith(DEMO_TAG):
            raise RuntimeError(f"Refusing to reuse inspection {inspection_id} because it is not labeled demo data.")
        if not inspection:
            follow_up = "Review the illustrative inventory record and confirm approved site procedure." if idx > 0 else ""
            record_inspection(
                session,
                created_by_user_id=suppliers[idx].id,
                pond_pk=pond.id,
                inspection_id=inspection_id,
                inspection_date=today - timedelta(days=POND_INSPECTION_AGE_DAYS[idx]),
                inspector=f"SIMULATED DEMO INSPECTOR {idx + 1:02d}",
                inspection_status=["Normal observation", "Attention required", "Further investigation required"][idx],
                weather_conditions="SIMULATED DEMO weather notes",
                visible_dust_observations="Illustrative observation only; no air-quality conclusion.",
                water_level_observations="Illustrative recorded water level; not a safety assessment.",
                drainage_observations="Synthetic observation entered for workflow demonstration.",
                embankment_visual_observations="No engineering assessment is represented by this demo note.",
                nearby_water_observations="No sample or contamination conclusion is represented.",
                document_reference=f"SIM-DEMO-INSPECTION-REF-{idx + 1:02d}",
                remarks=f"{DEMO_TAG}; fabricated site observation for presentation workflow only.",
                follow_up_action=follow_up,
                follow_up_due_date=(
                    today - timedelta(days=POND_INSPECTION_AGE_DAYS[idx]) + timedelta(days=14)
                    if follow_up else None
                ),
            )

        recovery_marker = f"SIM-DEMO-RECOVERY-{idx + 1:02d}"
        if not session.scalar(select(RecoveryAssessment.id).where(RecoveryAssessment.decision_note.contains(recovery_marker))):
            available = spec["initial"] + sum(move[0] - move[1] - move[2] for move in spec["movements"])
            recovery = create_recovery_assessment(
                session,
                created_by_user_id=suppliers[idx].id,
                pond_pk=pond.id,
                estimated_recoverable_tonnes=min(420.0 + idx * 90.0, available * 0.01),
                expected_usable_tonnes=min(340.0 + idx * 70.0, available * 0.008),
                excavation_cost=120_000.0 + idx * 15_000.0,
                processing_cost=85_000.0 + idx * 12_000.0,
                testing_cost=18_000.0,
                transport_cost=45_000.0 + idx * 6_000.0,
                other_cost=12_000.0,
                expected_selling_price_per_tonne=1_950.0,
                potential_buyer_id=buyers[idx].id,
                sampling_status="In progress" if idx == 0 else "Not started",
                laboratory_status="Not tested",
                environmental_assessment_status="Pending",
                applicable_approvals_status="Pending",
                assessment_date=today - timedelta(days=POND_ASSESSMENT_AGE_DAYS[idx]),
                decision_note=f"{recovery_marker} · {DEMO_TAG}; estimate only, approval gates remain open.",
                buyer_availability_status="Unconfirmed",
            )
            del recovery
    return ponds


def _apply_demo_timeline(session, today, batches, requirements, quotes, orders, ponds, specs):
    """Set every seeded lifecycle record to its scenario's historical date.

    Only rows selected by the SIM-DEMO IDs/accounts are touched. The normal
    application database is never loaded by this seeder.
    """
    demo_user_ids = [user.id for user in session.scalars(select(MarketplaceUser).where(
        MarketplaceUser.email.like("demo.%@ashloop.invalid")
    )).all()]
    demo_spec_ids = {item.id for item in specs.values()}

    batch_dates = {}
    for index, batch in enumerate(batches):
        generation = today - timedelta(days=BATCH_AGE_DAYS[index])
        batch_dates[batch.id] = generation
        batch.production_date = generation
        batch.registered_at = _at(generation, 8)

        sample = session.scalar(select(AshSample).where(AshSample.batch_pk == batch.id))
        if sample is None or not sample.sample_id.startswith("SIM-DEMO-SAMPLE-"):
            raise RuntimeError(f"Expected a labeled demo sample for {batch.batch_id}.")
        collection_day = generation + timedelta(days=1)
        testing_day = generation + timedelta(days=2)
        verification_day = generation + timedelta(days=3)
        evaluation_day = generation + timedelta(days=4)
        sample.collection_date = collection_day
        sample.created_at = _at(collection_day, 10)
        for result in sample.results:
            if not result.report_reference.startswith("SIM-DEMO-COA-"):
                continue
            result.test_date = testing_day
            result.created_at = _at(testing_day, 11)
            if result.verification_status == "Verified":
                result.verified_at = _at(verification_day, 14)
        for evaluation in session.scalars(select(QualityEvaluation).where(
            QualityEvaluation.batch_pk == batch.id,
            QualityEvaluation.specification_id.in_(demo_spec_ids),
        )).all():
            evaluation.evaluated_at = _at(evaluation_day, 15)
            for estimate in session.scalars(select(ProcessingCostEstimate).where(
                ProcessingCostEstimate.quality_evaluation_id == evaluation.id
            )).all():
                assumptions = json.loads(estimate.assumptions_json or "{}")
                if assumptions.get("record_label") == DEMO_TAG:
                    estimate.created_at = _at(evaluation_day + timedelta(days=1), 11)

        listing = session.scalar(select(MarketplaceListing).where(
            MarketplaceListing.batch_pk == batch.id,
            MarketplaceListing.delivery_conditions.contains(DEMO_TAG),
        ))
        if listing:
            listing.availability_date = evaluation_day
            listing.created_at = _at(evaluation_day, 16)

        for history in batch.history:
            if history.event_type == "batch_registered" and DEMO_TAG in history.summary:
                history.occurred_at = _at(generation, 8)
            elif history.event_type == "sample_collected" and DEMO_TAG in history.summary:
                history.occurred_at = _at(collection_day, 10)
            elif history.event_type == "test_result_entered" and sample.sample_id in history.summary:
                history.occurred_at = _at(testing_day, 11)
                if DEMO_TAG not in history.summary:
                    history.summary = f"{DEMO_TAG}: {history.summary}"
            elif history.event_type == "result_verification_updated" and sample.sample_id in history.summary:
                history.occurred_at = _at(verification_day, 14)
                if DEMO_TAG not in history.summary:
                    history.summary = f"{DEMO_TAG}: {history.summary}"
            elif (
                history.event_type == "hold_status_changed"
                and DEMO_TAG in history.summary
            ) or (
                history.event_type == "hold_status_changed"
                and batch.batch_id == "SIM-DEMO-ASH-010"
                and history.summary == "Batch placed on quality hold."
            ):
                history.occurred_at = _at(verification_day, 16)
                if DEMO_TAG not in history.summary:
                    history.summary = f"{DEMO_TAG}: {history.summary}"
            elif history.event_type == "marketplace_listing" and DEMO_TAG in history.summary:
                history.occurred_at = _at(evaluation_day, 16)

    requirement_dates = {}
    requirement_by_id = {}
    for index, requirement in enumerate(requirements):
        batch_index = PASSING_REQUIREMENTS[index]["batch"]
        scenario_day = batch_dates[batches[batch_index].id] + timedelta(
            days=REQUIREMENT_DAY_OFFSETS[index]
        )
        requirement_dates[requirement.id] = scenario_day
        requirement_by_id[requirement.id] = requirement
        requirement.created_at = _at(scenario_day, 9)

    # Buyer matching is evaluated after the batch quality decision and before
    # transport is quoted. Record that link in the existing traceability log.
    for quote in quotes:
        requirement = requirement_by_id[quote.requirement_id]
        batch = batches[PASSING_REQUIREMENTS[requirements.index(requirement)]["batch"]]
        eligible = any(
            match["eligible"] and match["listing"].id == quote.listing_id
            for match in find_matches(session, requirement.id)
        )
        if not eligible:
            raise RuntimeError(
                f"Expected eligible demo match for requirement #{requirement.id} "
                f"and batch {batch.batch_id}."
            )
        _add_history_once(
            session,
            batch,
            "buyer_matching",
            f"{DEMO_TAG}: configured matching connected requirement #{requirement.id} to batch {batch.batch_id}.",
            _at(requirement_dates[requirement.id], 10),
        )
        match_history = session.scalar(select(BatchHistory).where(
            BatchHistory.batch_pk == batch.id,
            BatchHistory.event_type == "buyer_matching",
            BatchHistory.summary.contains(f"requirement #{requirement.id}"),
        ))
        match_history.occurred_at = _at(requirement_dates[requirement.id], 10)
        quote_day = requirement_dates[requirement.id] + timedelta(days=1)
        quote.quoted_at = _at(quote_day, 11)
        for estimate in session.scalars(select(CostEstimate).where(
            CostEstimate.transport_quotation_id == quote.id
        )).all():
            assumptions = json.loads(estimate.assumptions_json or "{}")
            if assumptions.get("record_label") == DEMO_TAG:
                estimate.created_at = _at(requirement_dates[requirement.id] + timedelta(days=2), 11)
        batch_history = session.scalars(select(BatchHistory).where(
            BatchHistory.batch_pk == batch.id,
            BatchHistory.event_type == "transport_quotation",
            BatchHistory.summary.contains(f"#{quote.id}"),
        )).all()
        for history in batch_history:
            history.occurred_at = quote.quoted_at

    for order_index, order in enumerate(orders):
        enquiry = session.get(BuyerEnquiry, order.enquiry_id)
        requirement = requirements[ORDER_REQUIREMENT_INDICES[order_index]]
        if enquiry.buyer_id != requirement.buyer_id or order.listing_id != enquiry.listing_id:
            raise RuntimeError(f"Demo purchase order #{order.id} has an inconsistent requirement link.")
        requirement_day = requirement_dates[requirement.id]
        enquiry.created_at = _at(requirement_day + timedelta(days=3), 10)
        response = session.scalar(select(EnquiryResponse).where(
            EnquiryResponse.enquiry_id == enquiry.id
        ))
        if response:
            response.created_at = _at(requirement_day + timedelta(days=4), 10)
            response.expected_dispatch_date = requirement_day + timedelta(days=8)

        order_day = requirement_day + timedelta(days=5)
        order.created_at = _at(order_day, 11)
        expected_delivery_days = {
            "Delivered": 4,
            "Dispatched": 4,
            "Processing": 7,
            "Confirmed": 10,
            "Pending confirmation": 14,
        }
        order.expected_delivery_date = order_day + timedelta(days=expected_delivery_days[order.status])
        for event in session.scalars(select(OrderFulfillmentEvent).where(
            OrderFulfillmentEvent.purchase_order_id == order.id
        )).all():
            event_day = order_day + timedelta(
                days=3 if event.event_type == "Dispatch" else 4
            )
            event.occurred_at = _at(event_day, 15)
            event.reference = f"SIM-DEMO-TRACK-{order_index + 1:02d}-{event.event_type.upper().replace(' ', '-')}"
            event.notes = f"{DEMO_TAG}; illustrative movement scan for order #{order.id}."

        for history in session.scalars(select(BatchHistory).where(
            BatchHistory.batch_pk == order.batch_pk
        )).all():
            if history.event_type == "buyer_enquiry" and f"#{enquiry.id}" in history.summary:
                history.occurred_at = enquiry.created_at
            elif history.event_type == "purchase_order" and f"#{order.id}" in history.summary:
                history.occurred_at = order.created_at
            elif history.event_type in {"dispatch", "delivery_confirmation"} and f"#{order.id}" in history.summary:
                history.occurred_at = _at(
                    order_day + timedelta(days=3 if history.event_type == "dispatch" else 4), 15
                )
                if DEMO_TAG not in history.summary:
                    history.summary = f"{DEMO_TAG}: {history.summary}"

    # Historical pond records are independent site scenarios, and remain
    # separate from delivered batches and purchase orders in the schema.
    for pond_index, pond in enumerate(ponds):
        pond.created_at = _at(today - timedelta(days=89 - pond_index * 3), 8)
        inventory = session.scalars(select(PondInventoryRecord).where(
            PondInventoryRecord.pond_pk == pond.id,
            PondInventoryRecord.source_reference.like(
                f"SIM-DEMO-POND-{pond_index + 1:02d}-MOV-%"
            ),
        ).order_by(PondInventoryRecord.source_reference)).all()
        if len(inventory) > len(POND_MOVEMENT_AGE_DAYS[pond_index]):
            raise RuntimeError(f"Unexpected duplicate demo inventory movements for pond {pond.pond_id}.")
        for movement_index, movement in enumerate(inventory):
            day = today - timedelta(days=POND_MOVEMENT_AGE_DAYS[pond_index][movement_index])
            movement.record_date = day
            movement.recorded_at = _at(day, 18)

        inspection = session.scalar(select(EnvironmentalInspection).where(
            EnvironmentalInspection.inspection_id == f"SIM-DEMO-INSPECTION-{pond_index + 1:02d}"
        ))
        if inspection:
            inspection.inspection_date = today - timedelta(days=POND_INSPECTION_AGE_DAYS[pond_index])
            inspection.created_at = _at(inspection.inspection_date, 10)
            pond.last_inspection_date = inspection.inspection_date

        assessment = session.scalar(select(RecoveryAssessment).where(
            RecoveryAssessment.pond_pk == pond.id,
            RecoveryAssessment.decision_note.contains(f"SIM-DEMO-RECOVERY-{pond_index + 1:02d}"),
        ))
        if assessment:
            assessment.assessment_date = today - timedelta(days=POND_ASSESSMENT_AGE_DAYS[pond_index])
            assessment.created_at = _at(assessment.assessment_date, 11)

    # Notification timestamps follow the linked demo activity so recent
    # activity pages reflect the same historical sequence as the records.
    for notice in session.scalars(select(MarketplaceNotification).where(
        MarketplaceNotification.user_id.in_(demo_user_ids)
    )).all():
        if notice.event_type == "Demo data notice":
            notice.created_at = _at(today - timedelta(days=89), 9)
            continue
        batch_match = re.search(r"SIM-DEMO-ASH-\d{3}", notice.message)
        if (
            notice.event_type in {"Quality testing pending", "Quality verification completed"}
            and batch_match
            and batch_match.group(0) in {b.batch_id for b in batches}
        ):
            batch = next(b for b in batches if b.batch_id == batch_match.group(0))
            event_day = batch_dates[batch.id]
            if notice.event_type == "Quality testing pending":
                event_day += timedelta(days=2)
            elif notice.event_type == "Quality verification completed":
                event_day += timedelta(days=3)
            notice.created_at = _at(event_day, 12)
            if DEMO_TAG not in notice.message:
                notice.message = f"{DEMO_TAG}: {notice.message}"
            continue
        requirement_match = (
            re.search(r"buyer requirement #(\d+)", notice.message)
            if notice.event_type == "New potential buyer match" else None
        )
        if requirement_match:
            requirement = requirement_by_id.get(int(requirement_match.group(1)))
            if requirement:
                notice.created_at = _at(requirement_dates[requirement.id], 10)
                if DEMO_TAG not in notice.message:
                    notice.message = f"{DEMO_TAG}: {notice.message}"
                continue
        enquiry_match = (
            re.search(r"enquiry #(\d+)", notice.message, re.IGNORECASE)
            if notice.event_type in {"New buyer enquiry", "Supplier response"}
            or notice.event_type.startswith("Enquiry ") else None
        )
        if enquiry_match:
            enquiry = session.get(BuyerEnquiry, int(enquiry_match.group(1)))
            if enquiry and enquiry.message.startswith("SIM-DEMO-ENQ-"):
                notice.created_at = enquiry.created_at
                if DEMO_TAG not in notice.message:
                    notice.message = f"{DEMO_TAG}: {notice.message}"
                continue
        order_match = (
            re.search(r"order #(\d+)", notice.message, re.IGNORECASE)
            if notice.event_type in {"Purchase order created", "Order status changed", "Delivery confirmed"}
            else None
        )
        if order_match:
            order = next((row for row in orders if row.id == int(order_match.group(1))), None)
            if order:
                notice.created_at = order.created_at
                if DEMO_TAG not in notice.message:
                    notice.message = f"{DEMO_TAG}: {notice.message}"
                if notice.event_type == "Delivery confirmed":
                    notice.created_at = _at(order.created_at.date() + timedelta(days=4), 15)
                elif notice.event_type == "Order status changed":
                    status_match = re.search(r"now (Pending confirmation|Confirmed|Processing|Dispatched|Delivered)", notice.message)
                    if status_match:
                        status_days = {
                            "Pending confirmation": 0, "Confirmed": 1,
                            "Processing": 2, "Dispatched": 3, "Delivered": 4,
                        }
                        notice.created_at = _at(
                            order.created_at.date() + timedelta(days=status_days[status_match.group(1)]),
                            15,
                        )

    session.commit()


def _verify(session, batches, buyers, requirements, quotes, orders, ponds, specs):
    errors = []
    if len(batches) != 12:
        errors.append(f"expected 12 batches; found {len(batches)}")
    if len(buyers) != 8:
        errors.append(f"expected 8 demo buyers; found {len(buyers)}")
    if len(requirements) != 10:
        errors.append(f"expected 10 demo requirements; found {len(requirements)}")
    if len(quotes) != 8:
        errors.append(f"expected 8 demo transport quotations; found {len(quotes)}")
    if len(orders) != 6:
        errors.append(f"expected 6 demo purchase orders; found {len(orders)}")
    if len(ponds) != 3:
        errors.append(f"expected 3 demo ponds; found {len(ponds)}")

    today = date.today()
    oldest_allowed = today - timedelta(days=90)
    for index, batch in enumerate(batches):
        if not oldest_allowed <= batch.production_date <= today:
            errors.append(f"{batch.batch_id} generation date falls outside the previous 90 days")
            continue
        sample = session.scalar(select(AshSample).where(AshSample.batch_pk == batch.id))
        if not sample or not sample.sample_id.startswith("SIM-DEMO-SAMPLE-"):
            errors.append(f"{batch.batch_id} is missing its linked simulated sample")
            continue
        reports = session.scalars(select(LaboratoryResult).where(
            LaboratoryResult.sample_pk == sample.id,
            LaboratoryResult.report_reference == f"SIM-DEMO-COA-{index + 1:03d}",
        )).all()
        if not batch.production_date <= sample.collection_date <= today:
            errors.append(f"{batch.batch_id} sample collection is out of sequence")
        if any(result.test_date < sample.collection_date or result.test_date > today for result in reports):
            errors.append(f"{batch.batch_id} has a lab test outside the sample-to-present window")
        if any(
            result.verification_status == "Verified"
            and (result.verified_at is None or result.verified_at.date() < result.test_date)
            for result in reports
        ):
            errors.append(f"{batch.batch_id} has verification dated before its lab test")
        if len(reports) != (3 if BATCHES[index]["condition"] == "testing" else 7):
            errors.append(f"{batch.batch_id} does not have the expected simulated test panel")
        evaluation = session.scalar(select(QualityEvaluation).where(
            QualityEvaluation.batch_pk == batch.id,
            QualityEvaluation.specification_id == specs[BATCHES[index]["app"]].id,
        ))
        if not evaluation or evaluation.evaluated_at.date() < max(
            (result.verified_at.date() for result in reports if result.verified_at),
            default=sample.collection_date,
        ):
            errors.append(f"{batch.batch_id} evaluation predates its available verification results")
        elif evaluation.status != {
            "suitable": "Suitable for specified application",
            "processing": "Requires processing",
            "hold": "On hold",
            "unmatched": "Suitable for specified application",
            "testing": "Further testing required",
        }[BATCHES[index]["condition"]]:
            errors.append(f"{batch.batch_id} has an unexpected quality decision: {evaluation.status}")
        if BATCHES[index]["condition"] == "testing" and any(
            result.verification_status == "Verified" for result in reports
        ):
            errors.append(f"{batch.batch_id} should remain unverified while testing is pending")

    # Each quote is preceded by its quality decision and matching event; each
    # order then follows quote/cost, enquiry/response, and fulfillment dates.
    for quote in quotes:
        requirement = next((row for row in requirements if row.id == quote.requirement_id), None)
        batch = session.get(AshBatch, quote.batch_pk)
        evaluation = session.scalar(select(QualityEvaluation).where(
            QualityEvaluation.batch_pk == batch.id,
            QualityEvaluation.specification_id == requirement.specification_id,
        )) if requirement and batch else None
        matching_history = session.scalar(select(BatchHistory).where(
            BatchHistory.batch_pk == batch.id,
            BatchHistory.event_type == "buyer_matching",
            BatchHistory.summary.contains(f"requirement #{requirement.id}"),
        )) if requirement and batch else None
        if not requirement or not evaluation or not matching_history:
            errors.append(f"transport quote #{quote.id} is missing a linked requirement, quality evaluation, or match event")
            continue
        if not (
            batch.production_date <= evaluation.evaluated_at.date()
            <= matching_history.occurred_at.date()
            <= quote.quoted_at.date()
        ):
            errors.append(f"transport quote #{quote.id} is out of lifecycle order")

    for order in orders:
        enquiry = session.get(BuyerEnquiry, order.enquiry_id)
        requirement = next((row for row in requirements if (
            row.buyer_id == order.buyer_id
            and row.delivery_location == order.delivery_location
            and row.required_quantity == order.agreed_quantity
        )), None)
        quote = session.scalar(select(TransportQuotation).where(
            TransportQuotation.requirement_id == requirement.id,
            TransportQuotation.listing_id == order.listing_id,
        )) if requirement else None
        response = session.scalar(select(EnquiryResponse).where(
            EnquiryResponse.enquiry_id == enquiry.id
        )) if enquiry else None
        estimate = session.scalar(select(CostEstimate).where(
            CostEstimate.requirement_id == requirement.id,
            CostEstimate.listing_id == order.listing_id,
            CostEstimate.transport_quotation_id == quote.id,
            CostEstimate.assumptions_json.contains(DEMO_TAG),
        )) if requirement and quote else None
        if not all((enquiry, requirement, quote, response, estimate)):
            errors.append(f"purchase order #{order.id} is missing its linked enquiry, response, quote, or cost estimate")
            continue
        if not (
            requirement.created_at <= quote.quoted_at
            <= estimate.created_at <= enquiry.created_at
            <= response.created_at <= order.created_at
        ):
            errors.append(f"purchase order #{order.id} precedes one of its linked procurement steps")
        events = session.scalars(select(OrderFulfillmentEvent).where(
            OrderFulfillmentEvent.purchase_order_id == order.id
        ).order_by(OrderFulfillmentEvent.occurred_at)).all()
        if any(event.occurred_at < order.created_at for event in events):
            errors.append(f"purchase order #{order.id} has a movement event before the order")
        dispatch = next((event for event in events if event.event_type == "Dispatch"), None)
        delivery = next((event for event in events if event.event_type == "Delivery confirmation"), None)
        if dispatch and delivery and dispatch.occurred_at > delivery.occurred_at:
            errors.append(f"purchase order #{order.id} delivery precedes dispatch")
        if dispatch and response.expected_dispatch_date != dispatch.occurred_at.date():
            errors.append(f"purchase order #{order.id} dispatch differs from the simulated dispatch plan")
        if delivery and order.expected_delivery_date != delivery.occurred_at.date():
            errors.append(f"purchase order #{order.id} delivery differs from the simulated delivery plan")
        if any(DEMO_TAG not in event.notes for event in events):
            errors.append(f"purchase order #{order.id} has an unlabeled movement event")

    demo_cost_estimates = session.scalar(select(func.count(CostEstimate.id)).where(
        CostEstimate.assumptions_json.contains(DEMO_TAG)
    )) or 0
    if demo_cost_estimates != len(orders):
        errors.append(f"expected one labeled delivered-cost estimate per order; found {demo_cost_estimates}")
    demo_processing_estimates = session.scalar(select(func.count(ProcessingCostEstimate.id)).where(
        ProcessingCostEstimate.assumptions_json.contains(DEMO_TAG),
        ProcessingCostEstimate.batch_pk.in_([batch.id for batch in batches]),
    )) or 0
    if demo_processing_estimates != 5:
        errors.append(f"expected five labeled processing cost estimates; found {demo_processing_estimates}")

    processing = session.scalar(select(func.count(QualityEvaluation.id)).where(
        QualityEvaluation.status == "Requires processing",
        QualityEvaluation.specification_id.in_([spec.id for spec in specs.values()]),
        QualityEvaluation.batch_pk.in_([batch.id for batch in batches]),
    )) or 0
    if processing != 5:
        errors.append(f"expected 5 processing recommendations; found {processing}")
    report_count = session.scalar(select(func.count(func.distinct(LaboratoryResult.report_reference))).where(
        LaboratoryResult.report_reference.like("SIM-DEMO-COA-%"),
    )) or 0
    if report_count != 12:
        errors.append(f"expected 12 synthetic lab report references; found {report_count}")
    actual_statuses = {order.status for order in orders}
    if not {"Delivered", "Dispatched", "Processing", "Confirmed", "Pending confirmation"}.issubset(actual_statuses):
        errors.append(f"missing one or more requested order states: {sorted(actual_statuses)}")
    events = session.scalars(select(OrderFulfillmentEvent).where(
        OrderFulfillmentEvent.purchase_order_id.in_([order.id for order in orders])
    )).all()
    if not any(event.event_type == "Dispatch" for event in events):
        errors.append("no dispatch event was recorded")
    if not any(event.event_type == "Delivery confirmation" for event in events):
        errors.append("no buyer delivery confirmation was recorded")
    fk_issues = session.execute(text("PRAGMA foreign_key_check")).all()
    if fk_issues:
        errors.append(f"SQLite foreign-key check reported {len(fk_issues)} issue(s)")
    if errors:
        raise RuntimeError("Demo dataset validation failed: " + "; ".join(errors))
    return {"processing_recommendations": int(processing), "lab_reports": int(report_count), "fulfillment_events": len(events)}


def seed_demo_data() -> dict[str, object]:
    initialize_database()
    today = date.today()
    with SessionLocal() as session:
        # Bootstrap marker is also an ordinary demo administrator, so the app
        # can use its existing secure authentication and admin-only dashboard.
        admin = _ensure_user(
            session,
            code="demo.admin",
            role="Administrator",
            company=f"SIMULATED DEMO ADMINISTRATION",
            location="SIMULATED DEMO ENVIRONMENT",
            industry="Demonstration",
        )
        suppliers = []
        plants = []
        for index, (plant_code, plant_name, location, _) in enumerate(PLANT_LOCATIONS):
            supplier = _ensure_user(
                session,
                code=f"demo.supplier{index + 1:02d}",
                role="Supplier",
                company=f"SIMULATED DEMO SUPPLIER S{index + 1:02d} · {plant_name}",
                location=location,
                industry="Thermal power generation",
            )
            suppliers.append(supplier)
            plants.append(_ensure_plant(session, supplier.id, plant_code, plant_name, location))

        buyers = []
        for buyer_code, company, industry in BUYER_COMPANIES:
            buyers.append(_ensure_user(
                session,
                code=f"demo.buyer{buyer_code[-2:]}",
                role="Buyer",
                company=f"SIMULATED DEMO {buyer_code} · {company}",
                location=PLANT_LOCATIONS[(int(buyer_code[-2:]) - 1) % 3][2],
                industry=industry,
            ))

        transporter_users = []
        for index, (code, company, location) in enumerate(TRANSPORTER_COMPANIES):
            user = _ensure_user(
                session,
                code=f"demo.transporter{index + 1:02d}",
                role="Transporter",
                company=f"SIMULATED DEMO {code} · {company}",
                location=location,
                industry="Bulk materials transport",
            )
            transporter_users.append(user)
            _ensure_transporter(session, index, user)

        specs = {key: _ensure_specification(session, value) for key, value in APPLICATIONS.items()}

        batches = []
        samples = []
        for index, row in enumerate(BATCHES, start=1):
            plant_index = row["plant"]
            plant_name = plants[plant_index].name
            batch = _ensure_batch(session, index, row, suppliers[plant_index].id, plant_name, today)
            batches.append(batch)
            report_date = batch.production_date + timedelta(days=2)
            sample = _ensure_sample(session, batch, index, report_date)
            samples.append(sample)
            _ensure_lab_results(session, sample, index, row, report_date)
            if row["condition"] == "hold" and not batch.on_hold:
                set_batch_hold(session, batch.batch_id, True)

        # Save one application-specific result for each batch. The five
        # processing cases are generated by the existing verified-result rule
        # engine. Batch 12 has a partial, unverified panel and stays in review.
        evaluation_for_batch = {}
        for batch_index, (batch, row) in enumerate(zip(batches, BATCHES)):
            app_key = row["app"]
            spec = specs[app_key]
            existing = session.scalar(select(QualityEvaluation).where(
                QualityEvaluation.batch_pk == batch.id,
                QualityEvaluation.specification_id == spec.id,
            ).order_by(QualityEvaluation.id))
            evaluation = existing or evaluate_batch(session, batch=batch, specification=spec)
            evaluation_for_batch[batch_index] = evaluation

        listings_by_batch = {}
        for index, (batch, row) in enumerate(zip(batches, BATCHES), start=1):
            plant_index = row["plant"]
            # Leave the incomplete-test batch unlisted; list the verified,
            # processing, hold, and buyer-unmatched cases for comparison.
            if row["condition"] == "testing":
                continue
            listing = _ensure_listing(session, batch, suppliers[plant_index], plants[plant_index], index)
            listings_by_batch[index - 1] = listing

        requirements = []
        for req_index, row in enumerate(PASSING_REQUIREMENTS, start=1):
            requirement = _ensure_requirement(session, req_index, row, buyers, specs)
            requirements.append(requirement)

        # Five contextual processing economics records accompany the five
        # application evaluations that recommend further processing. They
        # remain estimates and do not imply improved or approved quality.
        for batch_index in range(4, 9):
            batch = batches[batch_index]
            eval_row = evaluation_for_batch[batch_index]
            expected_input = min(300.0, batch.quantity_tonnes)
            expected_output = min(270.0, batch.quantity_tonnes * 0.9)
            processing_record = session.scalar(select(ProcessingCostEstimate).where(
                ProcessingCostEstimate.batch_pk == batch.id,
                ProcessingCostEstimate.quality_evaluation_id == eval_row.id,
                ProcessingCostEstimate.created_by_user_id == suppliers[BATCHES[batch_index]["plant"]].id,
                ProcessingCostEstimate.input_quantity_tonnes == expected_input,
                ProcessingCostEstimate.current_unprocessed_price_per_tonne == 1_650.0,
                ProcessingCostEstimate.processing_cost_per_tonne == 420.0 + batch_index * 12.0,
                ProcessingCostEstimate.expected_usable_output_tonnes == expected_output,
                ProcessingCostEstimate.additional_testing_cost == 18_000.0,
                ProcessingCostEstimate.estimated_post_processing_price_per_tonne == 2_050.0,
            ))
            if not processing_record:
                processing_record = save_processing_estimate(
                    session,
                    created_by_user_id=suppliers[BATCHES[batch_index]["plant"]].id,
                    batch_pk=batch.id,
                    input_quantity_tonnes=expected_input,
                    current_unprocessed_price_per_tonne=1_650.0,
                    processing_cost_per_tonne=420.0 + batch_index * 12.0,
                    expected_usable_output_tonnes=expected_output,
                    additional_testing_cost=18_000.0,
                    estimated_post_processing_price_per_tonne=2_050.0,
                    quality_evaluation_id=eval_row.id,
                )
            processing_record.assumptions_json = _label_assumptions(processing_record.assumptions_json)

        # Eight transport quotations: one for each of requirements 1–8.
        transport_quotes = []
        for quote_no, req_index in enumerate(range(8), start=1):
            requirement = requirements[req_index]
            listing = listings_by_batch[PASSING_REQUIREMENTS[req_index]["batch"]]
            transporter_index = (quote_no - 1) % len(transporter_users)
            quote = _ensure_transport_quote(
                session, quote_no, requirement, listing, transporter_users[transporter_index], transporter_index
            )
            transport_quotes.append(quote)

        orders = []
        enquiries = []
        for order_no, req_index in enumerate(ORDER_REQUIREMENT_INDICES, start=1):
            req_row = PASSING_REQUIREMENTS[req_index]
            requirement = requirements[req_index]
            listing = listings_by_batch[req_row["batch"]]
            supplier = suppliers[BATCHES[req_row["batch"]]["plant"]]
            buyer = buyers[req_row["buyer"]]
            enquiry, order = _ensure_enquiry_and_order(
                session,
                order_no,
                requirement,
                listing,
                buyer,
                supplier,
                TARGET_ORDER_STATUS[order_no - 1],
            )
            enquiries.append(enquiry)
            orders.append(order)

            # Keep estimates discoverable by the same batch, listing,
            # requirement and transport quote because this schema does not
            # include a purchase-order foreign key on cost estimates.
            quote = transport_quotes[order_no - 1]
            estimate_matches = session.scalars(select(CostEstimate).where(
                CostEstimate.requirement_id == requirement.id,
                CostEstimate.listing_id == listing.id,
                CostEstimate.transport_quotation_id == quote.id,
                CostEstimate.created_by_user_id == buyer.id,
                CostEstimate.quantity_tonnes == float(requirement.required_quantity),
                CostEstimate.processing_cost == float(requirement.required_quantity) * 95.0,
                CostEstimate.testing_cost == 16_500.0,
                CostEstimate.supplier_applicable_costs == 22_000.0,
                CostEstimate.baseline_delivered_cost == float(requirement.required_quantity) * 3_250.0,
            ).order_by(CostEstimate.id)).all()
            estimate = estimate_matches[0] if estimate_matches else None
            if not estimate:
                estimate = save_cost_estimate(
                    session,
                    created_by_user_id=buyer.id,
                    requirement_id=requirement.id,
                    listing_id=listing.id,
                    transport_quotation_id=quote.id,
                    processing_cost_per_tonne=95.0,
                    testing_cost=16_500.0,
                    other_total=4_800.0,
                    supplier_applicable_costs=22_000.0,
                    baseline_delivered_cost=float(requirement.required_quantity) * 3_250.0,
                )
            estimate.assumptions_json = _label_assumptions(estimate.assumptions_json)
            for duplicate in estimate_matches[1:]:
                duplicate_assumptions = json.loads(duplicate.assumptions_json or "{}")
                # Remove only the duplicate simulated estimate created by this
                # seeder after its earlier preflight query missed the scaled
                # processing-cost field. Unlabeled or user-entered estimates
                # are kept intact.
                if (
                    duplicate_assumptions.get("record_label") == DEMO_TAG
                    and duplicate_assumptions.get("historical_scenario")
                    == "Synthetic presentation sequence; not a real plant or transaction record."
                ):
                    session.delete(duplicate)

            _add_history_once(
                session,
                batches[req_row["batch"]],
                "marketplace_listing",
                f"{DEMO_TAG}: supplier listing #{listing.id} created for batch {batches[req_row['batch']].batch_id}.",
                datetime.combine(batches[req_row["batch"]].production_date + timedelta(days=3), time(11, 0)),
            )
            _add_history_once(
                session,
                batches[req_row["batch"]],
                "buyer_enquiry",
                f"{DEMO_TAG}: enquiry #{enquiry.id} from buyer {buyer.company_name}.",
                enquiry.created_at,
            )
            _add_history_once(
                session,
                batches[req_row["batch"]],
                "purchase_order",
                f"{DEMO_TAG}: purchase order #{order.id} is {order.status}.",
                order.created_at,
            )
            _add_history_once(
                session,
                batches[req_row["batch"]],
                "transport_quotation",
                f"{DEMO_TAG}: transport quotation #{quote.id} recorded for requirement #{requirement.id}.",
                quote.quoted_at,
            )

        ponds = _ensure_pond_records(session, admin, suppliers, plants, buyers, today)

        # In-app notices make the notification route useful without creating
        # external messages or claiming real procurement activity.
        for user in [admin, *suppliers, *buyers, *transporter_users]:
            notification = session.scalar(select(MarketplaceNotification.id).where(
                MarketplaceNotification.user_id == user.id,
                MarketplaceNotification.event_type == "Demo data notice",
            ))
            if not notification:
                session.add(MarketplaceNotification(
                    user_id=user.id,
                    event_type="Demo data notice",
                    message=f"{DEMO_TAG}. All companies, samples, orders, quotes and site records are synthetic presentation fixtures.",
                ))
        session.commit()

        _apply_demo_timeline(
            session, today, batches, requirements, transport_quotes, orders, ponds, specs
        )

        # Refresh identity-map rows whose service calls may have committed in
        # between, then validate actual persisted relationships and states.
        batches = [session.scalar(select(AshBatch).where(AshBatch.batch_id == f"SIM-DEMO-ASH-{i:03d}")) for i in range(1, 13)]
        buyers = [session.scalar(select(MarketplaceUser).where(MarketplaceUser.email == _demo_email(f"demo.buyer{i:02d}"))) for i in range(1, 9)]
        requirements = session.scalars(select(BuyerRequirement).where(BuyerRequirement.buyer_id.in_([buyer.id for buyer in buyers]))).all()
        quotes = session.scalars(select(TransportQuotation).where(TransportQuotation.origin.like("SIM-DEMO ORIGIN %"))).all()
        demo_enquiries = session.scalars(select(BuyerEnquiry).where(BuyerEnquiry.message.like("SIM-DEMO-ENQ-%"))).all()
        orders = session.scalars(select(PurchaseOrder).where(PurchaseOrder.enquiry_id.in_([enquiry.id for enquiry in demo_enquiries]))).all()
        ponds = session.scalars(select(AshPond).where(AshPond.pond_id.like("SIM-DEMO-POND-%"))).all()
        result = _verify(session, batches, buyers, requirements, quotes, orders, ponds, specs)
        eligible_pairs = sum(
            1
            for requirement in requirements
            for match in find_matches(session, requirement.id)
            if match["eligible"]
        )
        result.update({
            "database": str(DEMO_DB_PATH),
            "plants": len(plants),
            "batches": len(batches),
            "sample_report_packages": len(samples),
            "laboratory_results": session.scalar(select(func.count(LaboratoryResult.id)).where(LaboratoryResult.report_reference.like("SIM-DEMO-COA-%"))),
            "buyers": len(buyers),
            "buyer_requirements": len(requirements),
            "transport_quotations": len(quotes),
            "purchase_orders": len(orders),
            "ponds": len(ponds),
            "potential_match_pairs": eligible_pairs,
            "order_statuses": {status: sum(order.status == status for order in orders) for status in TARGET_ORDER_STATUS},
        })
        return result


def main() -> None:
    result = seed_demo_data()
    print(f"Seeded / verified {DEMO_TAG} in: {result['database']}")
    for key in (
        "plants", "batches", "sample_report_packages", "laboratory_results", "buyers",
        "buyer_requirements", "processing_recommendations", "transport_quotations",
        "purchase_orders", "fulfillment_events", "ponds", "potential_match_pairs",
    ):
        print(f"{key.replace('_', ' ').title()}: {result.get(key, 0)}")
    print(f"Order statuses: {result['order_statuses']}")
    print("All readings, organizations, offers, orders and site records are synthetic; not certified or independently verified.")
    print(f"Demo login: {DEMO_ADMIN_EMAIL} / {DEMO_PASSWORD}")
    print("Use run_demo.ps1 to launch ASHLOOP against this separate demo database.")


if __name__ == "__main__":
    main()
