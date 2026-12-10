"""Step 7 ash pond inventory, recovery, inspection, and alert services."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import math

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.marketplace_models import CostEstimate, MarketplacePlant, MarketplaceUser
from database.pond_models import (
    AshPond, EnvironmentalAlert, EnvironmentalInspection,
    EnvironmentalMeasurement, EnvironmentalMonitoringLimit,
    PondInventoryRecord, RecoveryAssessment,
)


def _number(value, label, *, positive=False):
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be numeric.") from exc
    if not math.isfinite(result) or result < 0 or (positive and result <= 0):
        requirement = "finite and greater than zero" if positive else "finite and non-negative"
        raise ValueError(f"{label} must be {requirement}.")
    return result


def _text(value, label, maximum=500):
    value = str(value or "").strip()
    if not value:
        raise ValueError(f"{label} is required.")
    if len(value) > maximum:
        raise ValueError(f"{label} must be {maximum} characters or fewer.")
    return value


def _reading(value, label):
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be numeric.") from exc
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite.")
    return result


def _actor(session: Session, user_id: int, roles: set[str] | None = None):
    actor = session.get(MarketplaceUser, user_id)
    if not actor or (roles and actor.role not in roles):
        raise ValueError("Your account does not have permission for this action.")
    return actor


def _pond_access(session: Session, pond: AshPond, actor: MarketplaceUser):
    if actor.role != "Administrator" and pond.created_by_user_id != actor.id:
        raise ValueError("This pond is outside your account scope.")


@dataclass(frozen=True)
class InventorySnapshot:
    current_inventory_tonnes: float
    remaining_capacity_tonnes: float
    capacity_occupied_pct: float
    capacity_status: str
    last_record_date: date | None


def calculate_inventory(previous_inventory, *, inflow, outflow, recovered, capacity):
    """Apply distinct flows; outflow must exclude recovered quantity."""
    previous = _number(previous_inventory, "Previous inventory")
    incoming = _number(inflow, "Inflow")
    outgoing = _number(outflow, "Outflow")
    recovered_value = _number(recovered, "Recovered quantity")
    total_capacity = _number(capacity, "Pond capacity", positive=True)
    current = previous + incoming - outgoing - recovered_value
    if current < 0:
        raise ValueError("This movement would make inventory negative.")
    remaining = total_capacity - current
    return current, remaining, current / total_capacity * 100


def capacity_status(occupied_pct, *, warning_pct, near_pct):
    if occupied_pct > 100:
        return "Capacity threshold exceeded"
    if occupied_pct >= near_pct:
        return "Near capacity"
    if occupied_pct >= warning_pct:
        return "Capacity warning"
    return "Normal capacity"


def get_inventory_snapshot(session: Session, pond_pk: int) -> InventorySnapshot:
    pond = session.get(AshPond, pond_pk)
    if not pond:
        raise ValueError("Pond not found.")
    latest = session.scalar(select(PondInventoryRecord).where(
        PondInventoryRecord.pond_pk == pond_pk).order_by(
        PondInventoryRecord.record_date.desc(), PondInventoryRecord.id.desc()))
    inventory = latest.estimated_inventory_tonnes if latest else pond.initial_inventory_tonnes
    percent = inventory / pond.total_capacity_tonnes * 100
    return InventorySnapshot(inventory, pond.total_capacity_tonnes - inventory, percent,
        capacity_status(percent, warning_pct=pond.warning_capacity_pct, near_pct=pond.near_capacity_pct),
        latest.record_date if latest else None)


def register_pond(session: Session, *, created_by_user_id: int, pond_id, power_plant,
                  pond_name, location, total_capacity_tonnes, initial_inventory_tonnes,
                  pond_area=None, commissioning_date=None, status="Active", remarks="",
                  warning_capacity_pct=75.0, near_capacity_pct=90.0,
                  inspection_interval_days=30, marketplace_plant_id=None) -> AshPond:
    actor = _actor(session, created_by_user_id, {"Administrator", "Supplier"})
    pond_code = _text(pond_id, "Pond ID", 80)
    capacity = _number(total_capacity_tonnes, "Total capacity", positive=True)
    initial = _number(initial_inventory_tonnes, "Initial inventory")
    if initial > capacity:
        raise ValueError("Initial inventory cannot exceed pond capacity.")
    warning = _number(warning_capacity_pct, "Warning threshold", positive=True)
    near = _number(near_capacity_pct, "Near-capacity threshold", positive=True)
    if actor.role != "Administrator" and (warning != 75.0 or near != 90.0 or int(inspection_interval_days) != 30):
        raise ValueError("Only administrators may configure capacity warning thresholds.")
    if warning >= near or near > 100:
        raise ValueError("Set thresholds so 0 < warning < near capacity ≤ 100%.")
    days = int(inspection_interval_days)
    if days <= 0:
        raise ValueError("Inspection interval must be a positive number of days.")
    if status not in {"Active", "Inactive", "Under rehabilitation", "Closed"}:
        raise ValueError("Invalid pond status.")
    area = None if pond_area in (None, "") else _number(pond_area, "Pond area", positive=True)
    plant = None
    if marketplace_plant_id is not None:
        plant = session.get(MarketplacePlant, marketplace_plant_id)
        if not plant:
            raise ValueError("Selected marketplace plant does not exist.")
        if actor.role == "Supplier" and plant.supplier_id != actor.id:
            raise ValueError("Suppliers may link ponds only to their own plant records.")
    if session.scalar(select(AshPond.id).where(AshPond.pond_id == pond_code)):
        raise ValueError("That pond ID is already registered.")
    pond = AshPond(pond_id=pond_code, power_plant=_text(power_plant, "Power plant", 200),
        pond_name=_text(pond_name, "Pond name", 200), location=_text(location, "Pond location", 300),
        total_capacity_tonnes=capacity, initial_inventory_tonnes=initial, pond_area=area,
        commissioning_date=commissioning_date, status=status,
        marketplace_plant_id=plant.id if plant else None,
        warning_capacity_pct=warning, near_capacity_pct=near, inspection_interval_days=days,
        remarks=str(remarks or "").strip(), created_by_user_id=actor.id)
    try:
        session.add(pond); session.commit(); session.refresh(pond)
        if initial / capacity * 100 >= warning:
            _create_alert(session, pond.id, "Capacity warning", "Warning",
                f"Initial inventory is {initial / capacity * 100:.1f}% of configured capacity. Inventory-based alert only; this is not a structural safety assessment.",
                source_type="Pond registration", source_id=pond.id)
            session.commit()
        return pond
    except IntegrityError as exc:
        session.rollback()
        raise ValueError("Pond ID must be unique; registration was not saved.") from exc


def _create_alert(session, pond_pk, alert_type, severity, message, *, source_type="", source_id=None, follow_up=""):
    query = select(EnvironmentalAlert).where(
        EnvironmentalAlert.pond_pk == pond_pk,
        EnvironmentalAlert.alert_type == alert_type,
        EnvironmentalAlert.status.in_(["Open", "Acknowledged"]))
    if alert_type not in {"Capacity warning", "Near capacity", "Capacity exceeded", "Inspection overdue"}:
        query = query.where(EnvironmentalAlert.source_record_type == source_type,
            EnvironmentalAlert.source_record_id == source_id)
    existing = session.scalar(query)
    if existing:
        existing.severity = severity
        existing.message = message
        existing.source_record_type = source_type
        existing.source_record_id = source_id
        if follow_up:
            existing.follow_up_action = follow_up
        session.add(existing)
        return existing
    alert = EnvironmentalAlert(pond_pk=pond_pk, alert_type=alert_type, severity=severity,
        message=message, source_record_type=source_type, source_record_id=source_id,
        follow_up_action=follow_up)
    session.add(alert)
    return alert


def record_inventory(session: Session, *, pond_pk: int, recorded_by_user_id: int,
                     record_date: date, inflow_tonnes=0, outflow_tonnes=0,
                     recovered_tonnes=0, source_information, source_reference="",
                     capacity_exception=False, exception_reason="") -> PondInventoryRecord:
    actor = _actor(session, recorded_by_user_id)
    pond = session.get(AshPond, pond_pk)
    if not pond:
        raise ValueError("Pond not found.")
    _pond_access(session, pond, actor)
    latest = session.scalar(select(PondInventoryRecord).where(
        PondInventoryRecord.pond_pk == pond_pk).order_by(
        PondInventoryRecord.record_date.desc(), PondInventoryRecord.id.desc()))
    if latest and record_date <= latest.record_date:
        raise ValueError("Inventory dates must be later than the latest saved record; historical records are preserved.")
    previous = latest.estimated_inventory_tonnes if latest else pond.initial_inventory_tonnes
    incoming = _number(inflow_tonnes, "Daily inflow")
    outgoing = _number(outflow_tonnes, "Daily outflow (excluding recovered ash)")
    recovered = _number(recovered_tonnes, "Recovered ash quantity")
    current, remaining, percent = calculate_inventory(previous, inflow=incoming,
        outflow=outgoing, recovered=recovered, capacity=pond.total_capacity_tonnes)
    reason = str(exception_reason or "").strip()
    reviewed_by = None
    if current > pond.total_capacity_tonnes:
        if not capacity_exception:
            raise ValueError("Projected inventory exceeds capacity. An explicit exception and administrator review are required.")
        if actor.role != "Administrator" or not reason:
            raise ValueError("Only an administrator may record an over-capacity exception, with a review reason.")
        reviewed_by = actor.id
    elif capacity_exception:
        raise ValueError("Capacity exception is only appropriate when projected inventory exceeds capacity.")
    row = PondInventoryRecord(pond_pk=pond_pk, record_date=record_date,
        inflow_tonnes=incoming, outflow_tonnes=outgoing, recovered_tonnes=recovered,
        estimated_inventory_tonnes=current, remaining_capacity_tonnes=remaining,
        source_information=_text(source_information, "Inventory source", 500),
        source_reference=str(source_reference or "").strip()[:250],
        capacity_exception=bool(capacity_exception), exception_reason=reason,
        reviewed_by_user_id=reviewed_by, recorded_by_user_id=actor.id)
    try:
        session.add(row); session.flush()
        if percent > 100:
            _create_alert(session, pond_pk, "Capacity exceeded", "High",
                f"Recorded estimated inventory is {percent:.1f}% of configured capacity. Inventory-based alert only; inspect records and follow approved site procedures.",
                source_type="Inventory record", source_id=row.id, follow_up="Review inventory exception and follow approved site procedure.")
        elif percent >= pond.near_capacity_pct:
            _create_alert(session, pond_pk, "Near capacity", "High",
                f"Estimated inventory is {percent:.1f}% of configured capacity. Inventory-based alert only.",
                source_type="Inventory record", source_id=row.id, follow_up="Review capacity and site operating procedure.")
        elif percent >= pond.warning_capacity_pct:
            _create_alert(session, pond_pk, "Capacity warning", "Warning",
                f"Estimated inventory is {percent:.1f}% of configured capacity. Inventory-based alert only.",
                source_type="Inventory record", source_id=row.id, follow_up="Review capacity trend.")
        session.commit(); session.refresh(row)
        return row
    except IntegrityError as exc:
        session.rollback()
        raise ValueError("Only one inventory record per pond per date is allowed.") from exc


def inventory_history(session: Session, pond_pk: int):
    pond = session.get(AshPond, pond_pk)
    if not pond:
        raise ValueError("Pond not found.")
    records = session.scalars(select(PondInventoryRecord).where(
        PondInventoryRecord.pond_pk == pond_pk).order_by(PondInventoryRecord.record_date, PondInventoryRecord.id)).all()
    return [{"date": pond.commissioning_date or (records[0].record_date if records else date.today()),
             "inventory_tonnes": pond.initial_inventory_tonnes, "inflow_tonnes": 0,
             "outflow_tonnes": 0, "recovered_tonnes": 0, "record_type": "Initial inventory"}] + [
        {"date": r.record_date, "inventory_tonnes": r.estimated_inventory_tonnes,
         "inflow_tonnes": r.inflow_tonnes, "outflow_tonnes": r.outflow_tonnes,
         "recovered_tonnes": r.recovered_tonnes, "record_type": "Daily record"} for r in records]


def create_recovery_assessment(session: Session, *, created_by_user_id: int, pond_pk: int,
        estimated_recoverable_tonnes, expected_usable_tonnes, excavation_cost,
        processing_cost, testing_cost, transport_cost, expected_selling_price_per_tonne,
        other_cost=0, potential_buyer_id=None, sampling_status="Not started",
        laboratory_status="Not tested", environmental_assessment_status="Pending",
        applicable_approvals_status="Pending", assessment_date=None, decision_note="",
        marketplace_cost_estimate_id=None, buyer_availability_status="Unconfirmed") -> RecoveryAssessment:
    actor = _actor(session, created_by_user_id, {"Administrator", "Supplier"})
    pond = session.get(AshPond, pond_pk)
    if not pond:
        raise ValueError("Pond not found.")
    _pond_access(session, pond, actor)
    recoverable = _number(estimated_recoverable_tonnes, "Estimated recoverable quantity", positive=True)
    if recoverable > get_inventory_snapshot(session, pond_pk).current_inventory_tonnes:
        raise ValueError("Estimated recovery cannot exceed the pond's current recorded inventory.")
    usable = _number(expected_usable_tonnes, "Expected usable output", positive=True)
    if usable > recoverable:
        raise ValueError("Expected usable quantity cannot exceed estimated recoverable ash.")
    costs = {"excavation_cost": _number(excavation_cost, "Excavation cost"),
        "processing_cost": _number(processing_cost, "Processing cost"),
        "testing_cost": _number(testing_cost, "Testing cost"),
        "transport_cost": _number(transport_cost, "Transport cost"),
        "other_cost": _number(other_cost, "Other cost")}
    price = _number(expected_selling_price_per_tonne, "Expected selling price")
    buyer = None
    if potential_buyer_id is not None:
        buyer = _actor(session, potential_buyer_id, {"Buyer"})
    if buyer_availability_status not in {"Unconfirmed", "Confirmed", "Unavailable"}:
        raise ValueError("Invalid buyer availability status.")
    comparison = None
    if marketplace_cost_estimate_id is not None:
        comparison = session.get(CostEstimate, marketplace_cost_estimate_id)
        if not comparison:
            raise ValueError("Selected Step 6 cost estimate does not exist.")
    if sampling_status not in {"Not started", "In progress", "Complete"}:
        raise ValueError("Invalid sampling status.")
    if laboratory_status not in {"Not tested", "Testing in progress", "Verified"}:
        raise ValueError("Invalid laboratory status.")
    if environmental_assessment_status not in {"Pending", "Under review", "Approved", "Rejected"}:
        raise ValueError("Invalid environmental assessment status.")
    if applicable_approvals_status not in {"Pending", "Under review", "Approved", "Rejected"}:
        raise ValueError("Invalid applicable approvals status.")
    if actor.role != "Administrator" and (laboratory_status == "Verified" or
            environmental_assessment_status == "Approved" or applicable_approvals_status == "Approved" or
            buyer_availability_status == "Confirmed"):
        raise ValueError("Only an administrator may record verified laboratory, confirmed buyer availability, or approved review statuses.")
    if buyer_availability_status == "Confirmed" and buyer is None:
        raise ValueError("Confirming buyer availability requires selecting a buyer account.")
    total = sum(costs.values())
    revenue = usable * price
    row = RecoveryAssessment(pond_pk=pond_pk, estimated_recoverable_tonnes=recoverable,
        expected_usable_tonnes=usable, **costs, expected_selling_price_per_tonne=price,
        potential_buyer_id=buyer.id if buyer else None, sampling_status=sampling_status,
        laboratory_status=laboratory_status,
        environmental_assessment_status=environmental_assessment_status,
        applicable_approvals_status=applicable_approvals_status,
        buyer_availability_status=buyer_availability_status,
        marketplace_cost_estimate_id=comparison.id if comparison else None,
        recovery_cost_total=total, potential_revenue=revenue,
        economic_difference=revenue-total, assessment_date=assessment_date or date.today(),
        approval_status="Pending", decision_note=str(decision_note or "").strip(), created_by_user_id=actor.id)
    session.add(row); session.commit(); session.refresh(row)
    return row


def decide_recovery_assessment(session: Session, *, assessment_id: int,
                               administrator_user_id: int, decision: str, note=""):
    admin = _actor(session, administrator_user_id, {"Administrator"})
    row = session.get(RecoveryAssessment, assessment_id)
    if not row:
        raise ValueError("Recovery assessment not found.")
    if decision not in {"Approved", "Rejected"}:
        raise ValueError("Decision must be Approved or Rejected.")
    if decision == "Approved":
        gates = [row.sampling_status == "Complete", row.laboratory_status == "Verified",
            row.potential_buyer_id is not None, row.buyer_availability_status == "Confirmed",
            row.environmental_assessment_status == "Approved",
            row.applicable_approvals_status == "Approved"]
        if not all(gates):
            raise ValueError("Approval requires completed sampling, verified laboratory results, a selected and confirmed buyer, approved environmental assessment, and applicable approvals.")
        if row.economic_difference < 0:
            raise ValueError("This assessment has negative estimated economics; update or reject it before approval.")
    row.approval_status = decision
    row.decision_note = str(note or "").strip()
    row.decided_by_user_id = admin.id
    row.decided_at = datetime.now()
    session.add(row); session.commit(); session.refresh(row)
    return row


def record_inspection(session: Session, *, created_by_user_id: int, pond_pk: int,
        inspection_id, inspection_date: date, inspector, inspection_status,
        weather_conditions="", visible_dust_observations="", water_level_observations="",
        drainage_observations="", embankment_visual_observations="",
        nearby_water_observations="", document_reference="", remarks="",
        follow_up_action="", follow_up_due_date=None) -> EnvironmentalInspection:
    actor = _actor(session, created_by_user_id, {"Administrator", "Supplier"})
    pond = session.get(AshPond, pond_pk)
    if not pond:
        raise ValueError("Pond not found.")
    _pond_access(session, pond, actor)
    if inspection_status not in {"Normal observation", "Attention required", "Further investigation required"}:
        raise ValueError("Invalid inspection status.")
    if follow_up_due_date and not follow_up_action.strip():
        raise ValueError("Enter a follow-up action when setting a due date.")
    row = EnvironmentalInspection(inspection_id=_text(inspection_id, "Inspection ID", 80),
        pond_pk=pond_pk, inspection_date=inspection_date, inspector=_text(inspector, "Inspector", 200),
        weather_conditions=str(weather_conditions or "").strip(),
        visible_dust_observations=str(visible_dust_observations or "").strip(),
        water_level_observations=str(water_level_observations or "").strip(),
        drainage_observations=str(drainage_observations or "").strip(),
        embankment_visual_observations=str(embankment_visual_observations or "").strip(),
        nearby_water_observations=str(nearby_water_observations or "").strip(),
        document_reference=str(document_reference or "").strip(), remarks=str(remarks or "").strip(),
        follow_up_action=str(follow_up_action or "").strip(), follow_up_due_date=follow_up_due_date,
        inspection_status=inspection_status, created_by_user_id=actor.id)
    try:
        session.add(row); session.flush()
        if pond.last_inspection_date is None or inspection_date > pond.last_inspection_date:
            pond.last_inspection_date = inspection_date
        overdue = session.scalars(select(EnvironmentalAlert).where(
            EnvironmentalAlert.pond_pk == pond_pk,
            EnvironmentalAlert.alert_type == "Inspection overdue",
            EnvironmentalAlert.status.in_(["Open", "Acknowledged"]))).all()
        for alert in overdue:
            alert.status = "Resolved"
            alert.resolved_at = datetime.now()
            alert.resolved_by_user_id = actor.id
            alert.follow_up_action = f"Periodic inspection {row.inspection_id} was recorded. " + alert.follow_up_action
        if inspection_status != "Normal observation" or row.follow_up_action:
            severity = "High" if inspection_status == "Further investigation required" else "Warning"
            _create_alert(session, pond_pk, "Inspection follow-up", severity,
                f"Inspection {row.inspection_id}: {inspection_status}. Visual observations do not prove contamination or structural safety.",
                source_type="Inspection", source_id=row.id, follow_up=row.follow_up_action)
        session.commit(); session.refresh(row); return row
    except IntegrityError as exc:
        session.rollback()
        raise ValueError("Inspection ID must be unique.") from exc


def configure_measurement_limit(session: Session, *, administrator_user_id: int, pond_pk: int,
        parameter_name, measurement_unit, comparison_operator, limit_value,
        approved_procedure_reference, is_active=True) -> EnvironmentalMonitoringLimit:
    admin = _actor(session, administrator_user_id, {"Administrator"})
    if not session.get(AshPond, pond_pk):
        raise ValueError("Pond not found.")
    if comparison_operator not in {"above", "below"}:
        raise ValueError("Comparison must be above or below the site-specific limit.")
    parameter = _text(parameter_name, "Environmental parameter", 200)
    unit = _text(measurement_unit, "Measurement unit", 80)
    row = session.scalar(select(EnvironmentalMonitoringLimit).where(
        EnvironmentalMonitoringLimit.pond_pk == pond_pk,
        EnvironmentalMonitoringLimit.parameter_name == parameter,
        EnvironmentalMonitoringLimit.measurement_unit == unit))
    if row is None:
        row = EnvironmentalMonitoringLimit(pond_pk=pond_pk, parameter_name=parameter, measurement_unit=unit)
    row.comparison_operator = comparison_operator
    row.limit_value = _reading(limit_value, "Configured limit")
    row.approved_procedure_reference = _text(approved_procedure_reference, "Approved procedure reference", 500)
    row.is_active = bool(is_active)
    row.configured_by_user_id = admin.id
    session.add(row); session.commit(); session.refresh(row)
    return row


def record_measurement(session: Session, *, recorded_by_user_id: int, pond_pk: int,
        parameter_name, measured_value, measurement_unit, sampling_location, method,
        measurement_date: date, laboratory="", verification_status="Pending",
        verified_by=None, source_reference="") -> EnvironmentalMeasurement:
    actor = _actor(session, recorded_by_user_id, {"Administrator", "Supplier"})
    if not session.get(AshPond, pond_pk):
        raise ValueError("Pond not found.")
    _pond_access(session, session.get(AshPond, pond_pk), actor)
    if verification_status not in {"Pending", "Verified", "Rejected"}:
        raise ValueError("Verification status must be Pending, Verified, or Rejected.")
    verifier = str(verified_by or "").strip()
    verified = verification_status == "Verified"
    if verified and (actor.role != "Administrator" or not verifier):
        raise ValueError("Only an administrator may record a verified laboratory result, with reviewer details.")
    value = _reading(measured_value, "Measured value")
    row = EnvironmentalMeasurement(pond_pk=pond_pk,
        parameter_name=_text(parameter_name, "Parameter", 200), measured_value=value,
        measurement_unit=_text(measurement_unit, "Unit", 80),
        sampling_location=_text(sampling_location, "Sampling location", 250),
        method=_text(method, "Measurement method", 250), measurement_date=measurement_date,
        laboratory=str(laboratory or "").strip(), verification_status=verification_status,
        is_verified=verified, verified_by=verifier if verified else None,
        source_reference=str(source_reference or "").strip()[:500], recorded_by_user_id=actor.id)
    session.add(row); session.flush()
    limit = session.scalar(select(EnvironmentalMonitoringLimit).where(
        EnvironmentalMonitoringLimit.pond_pk == pond_pk,
        EnvironmentalMonitoringLimit.parameter_name == row.parameter_name,
        EnvironmentalMonitoringLimit.measurement_unit == row.measurement_unit,
        EnvironmentalMonitoringLimit.is_active.is_(True)))
    if limit and verification_status != "Rejected" and ((limit.comparison_operator == "above" and value > limit.limit_value) or
                  (limit.comparison_operator == "below" and value < limit.limit_value)):
        _create_alert(session, pond_pk, "Measurement outside configured limit", "Warning",
            f"{row.parameter_name} measured {value:g} {row.measurement_unit}; site-configured limit is {limit.comparison_operator} {limit.limit_value:g} {limit.measurement_unit}. Verification: {verification_status}. Procedure: {limit.approved_procedure_reference}.",
            source_type="Measurement", source_id=row.id,
            follow_up="Review this measurement under the referenced approved site procedure.")
    session.commit(); session.refresh(row)
    return row


def refresh_pond_alerts(session: Session, pond_pk: int, *, today=None):
    pond = session.get(AshPond, pond_pk)
    if not pond:
        raise ValueError("Pond not found.")
    today = today or date.today()
    snapshot = get_inventory_snapshot(session, pond_pk)
    capacity_types = {"Capacity warning", "Near capacity", "Capacity exceeded"}
    current_capacity_type = {
        "Capacity warning": "Capacity warning",
        "Near capacity": "Near capacity",
        "Capacity threshold exceeded": "Capacity exceeded",
        "Normal capacity": None,
    }[snapshot.capacity_status]
    old_capacity_alerts = session.scalars(select(EnvironmentalAlert).where(
        EnvironmentalAlert.pond_pk == pond_pk,
        EnvironmentalAlert.alert_type.in_(capacity_types),
        EnvironmentalAlert.status.in_(["Open", "Acknowledged"]))).all()
    for alert in old_capacity_alerts:
        if alert.alert_type != current_capacity_type:
            alert.status = "Resolved"
            alert.resolved_at = datetime.now()
            alert.follow_up_action = "Superseded by the latest recorded inventory status. " + alert.follow_up_action
    if snapshot.capacity_status != "Normal capacity":
        severity = "High" if snapshot.capacity_status in {"Near capacity", "Capacity threshold exceeded"} else "Warning"
        alert_type = "Capacity exceeded" if snapshot.capacity_status == "Capacity threshold exceeded" else snapshot.capacity_status
        _create_alert(session, pond_pk, alert_type, severity,
            f"Current estimated inventory is {snapshot.capacity_occupied_pct:.1f}% of configured capacity. Inventory-based alert only; not a structural safety or breach prediction.",
            source_type="Current inventory", source_id=None, follow_up="Review inventory records and approved capacity procedures.")
    last_inspection = pond.last_inspection_date
    overdue = last_inspection is None or (today - last_inspection).days > pond.inspection_interval_days
    if not overdue:
        overdue_alerts = session.scalars(select(EnvironmentalAlert).where(
            EnvironmentalAlert.pond_pk == pond_pk,
            EnvironmentalAlert.alert_type == "Inspection overdue",
            EnvironmentalAlert.status.in_(["Open", "Acknowledged"]))).all()
        for alert in overdue_alerts:
            alert.status = "Resolved"
            alert.resolved_at = datetime.now()
            alert.follow_up_action = "Superseded by a current inspection date. " + alert.follow_up_action
    if overdue:
        _create_alert(session, pond_pk, "Inspection overdue", "Warning",
            f"No inspection is recorded within the configured {pond.inspection_interval_days}-day interval.",
            source_type="Inspection schedule", source_id=None, follow_up="Schedule and record the site inspection.")
    session.commit()
    return session.scalars(select(EnvironmentalAlert).where(
        EnvironmentalAlert.pond_pk == pond_pk,
        EnvironmentalAlert.status.in_(["Open", "Acknowledged"])).order_by(
        EnvironmentalAlert.created_at.desc())).all()


def update_alert_status(session: Session, *, alert_id: int, user_id: int,
                        status: str, follow_up_action=None):
    actor = _actor(session, user_id, {"Administrator", "Supplier"})
    if status not in {"Acknowledged", "Resolved"}:
        raise ValueError("Alert status must be Acknowledged or Resolved.")
    alert = session.get(EnvironmentalAlert, alert_id)
    if not alert:
        raise ValueError("Alert not found.")
    _pond_access(session, alert.pond, actor)
    if alert.status == "Resolved":
        raise ValueError("Resolved alerts are retained as historical records and cannot be reopened.")
    if follow_up_action is not None:
        alert.follow_up_action = str(follow_up_action).strip()
    alert.status = status
    if status == "Resolved":
        alert.resolved_at = datetime.now()
        alert.resolved_by_user_id = actor.id
    session.add(alert); session.commit(); session.refresh(alert)
    return alert


def dashboard_summary(session: Session, pond_pk: int):
    pond = session.get(AshPond, pond_pk)
    if not pond:
        raise ValueError("Pond not found.")
    snapshot = get_inventory_snapshot(session, pond_pk)
    records = session.scalars(select(PondInventoryRecord).where(
        PondInventoryRecord.pond_pk == pond_pk).order_by(PondInventoryRecord.record_date)).all()
    return {"pond": pond, "snapshot": snapshot,
        "daily_inflow": records[-1].inflow_tonnes if records else 0.0,
        "daily_outflow": records[-1].outflow_tonnes if records else 0.0,
        "records": records}


def update_capacity_thresholds(session: Session, *, pond_pk: int, administrator_user_id: int,
                               warning_pct: float, near_pct: float, inspection_interval_days: int):
    _actor(session, administrator_user_id, {"Administrator"})
    pond = session.get(AshPond, pond_pk)
    if not pond:
        raise ValueError("Pond not found.")
    warning = _number(warning_pct, "Warning threshold", positive=True)
    near = _number(near_pct, "Near-capacity threshold", positive=True)
    days = int(inspection_interval_days)
    if warning >= near or near > 100 or days <= 0:
        raise ValueError("Configure 0 < warning < near capacity ≤ 100% and a positive inspection interval.")
    pond.warning_capacity_pct = warning
    pond.near_capacity_pct = near
    pond.inspection_interval_days = days
    session.add(pond); session.commit(); session.refresh(pond)
    return pond


def update_recovery_readiness(session: Session, *, assessment_id: int, user_id: int,
        sampling_status: str, laboratory_status: str,
        environmental_assessment_status: str, applicable_approvals_status: str,
        buyer_availability_status: str, decision_note=""):
    actor = _actor(session, user_id, {"Administrator", "Supplier"})
    row = session.get(RecoveryAssessment, assessment_id)
    if not row:
        raise ValueError("Recovery assessment not found.")
    if actor.role != "Administrator" and row.created_by_user_id != actor.id:
        raise ValueError("This recovery assessment is outside your account scope.")
    if row.approval_status != "Pending":
        raise ValueError("A decided recovery assessment is retained as history and cannot be edited.")
    choices = {
        "sampling_status": ({"Not started", "In progress", "Complete"}, sampling_status),
        "laboratory_status": ({"Not tested", "Testing in progress", "Verified"}, laboratory_status),
        "environmental_assessment_status": ({"Pending", "Under review", "Approved", "Rejected"}, environmental_assessment_status),
        "applicable_approvals_status": ({"Pending", "Under review", "Approved", "Rejected"}, applicable_approvals_status),
        "buyer_availability_status": ({"Unconfirmed", "Confirmed", "Unavailable"}, buyer_availability_status),
    }
    if actor.role != "Administrator" and (laboratory_status == "Verified" or
            environmental_assessment_status == "Approved" or applicable_approvals_status == "Approved" or
            buyer_availability_status == "Confirmed"):
        raise ValueError("Only an administrator may record verified laboratory, confirmed buyer, or approved review statuses.")
    if buyer_availability_status == "Confirmed" and row.potential_buyer_id is None:
        raise ValueError("Buyer availability cannot be confirmed until a potential buyer is selected.")
    for field, (allowed, value) in choices.items():
        if value not in allowed:
            raise ValueError(f"Invalid {field.replace('_', ' ')} value.")
        setattr(row, field, value)
    row.decision_note = str(decision_note or "").strip()
    session.add(row); session.commit(); session.refresh(row)
    return row


def audit_inventory_consistency(session: Session, pond_pk: int, *, create_alerts=True):
    """Check stored daily snapshots against the preceding snapshot and flows."""
    pond = session.get(AshPond, pond_pk)
    if not pond:
        raise ValueError("Pond not found.")
    records = session.scalars(select(PondInventoryRecord).where(
        PondInventoryRecord.pond_pk == pond_pk).order_by(
        PondInventoryRecord.record_date, PondInventoryRecord.id)).all()
    previous = pond.initial_inventory_tonnes
    issues = []
    for record in records:
        expected = previous + record.inflow_tonnes - record.outflow_tonnes - record.recovered_tonnes
        if not math.isclose(expected, record.estimated_inventory_tonnes, rel_tol=1e-9, abs_tol=1e-6):
            issues.append((record, expected))
            if create_alerts:
                _create_alert(session, pond_pk, "Inventory inconsistency", "High",
                    f"Stored inventory for {record.record_date} is {record.estimated_inventory_tonnes:g} t; movement history calculates {expected:g} t.",
                    source_type="Inventory record", source_id=record.id,
                    follow_up="Reconcile source records; preserve the original record and document any correction.")
        previous = record.estimated_inventory_tonnes
    if create_alerts:
        session.commit()
    return issues
