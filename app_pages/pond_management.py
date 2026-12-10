"""Step 7 ash pond and environmental monitoring pages."""
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import select

from database.connection import SessionLocal
from database.marketplace_models import CostEstimate, MarketplacePlant, MarketplaceUser
from database.pond_models import (
    AshPond, EnvironmentalAlert, EnvironmentalInspection,
    EnvironmentalMeasurement, EnvironmentalMonitoringLimit,
    PondInventoryRecord, RecoveryAssessment,
)
from pond_management import (
    audit_inventory_consistency, configure_measurement_limit,
    create_recovery_assessment, dashboard_summary, decide_recovery_assessment,
    get_inventory_snapshot, inventory_history, record_inspection,
    record_inventory, record_measurement, refresh_pond_alerts,
    register_pond, update_alert_status, update_capacity_thresholds,
    update_recovery_readiness,
)


PAGE = st.session_state.get("ashloop_active_page_title", "Capacity Monitoring Dashboard")


def _ponds(db, user):
    query = select(AshPond).order_by(AshPond.pond_id)
    if user.role != "Administrator":
        query = query.where(AshPond.created_by_user_id == user.id)
    return db.scalars(query).all()


def _pond_select(db, user, key="pond_select"):
    ponds = _ponds(db, user)
    if not ponds:
        st.info("No ash ponds are available in your account scope. Register a pond first.")
        return None
    labels = {f"{p.pond_id} · {p.pond_name} · {p.power_plant}": p for p in ponds}
    label = st.selectbox("Ash pond", list(labels), key=key)
    return labels[label]


def _pond_registration(db, user):
    st.title("Ash pond registration")
    if user.role not in {"Administrator", "Supplier"}:
        st.info("Administrator or supplier access is required to register ponds.")
        return
    plants = db.scalars(select(MarketplacePlant).order_by(MarketplacePlant.name)).all()
    if user.role == "Supplier":
        plants = [p for p in plants if p.supplier_id == user.id]
    plant_options = {"Enter plant details manually": None} | {
        f"{p.name} · {p.location}": p for p in plants}
    with st.form("pond_registration", border=True):
        plant_label = st.selectbox("Link existing marketplace plant (optional)", list(plant_options))
        c1, c2 = st.columns(2)
        pond_id = c1.text_input("Unique pond ID")
        pond_name = c2.text_input("Pond name")
        power_plant = c1.text_input("Power plant name")
        location = c2.text_input("Pond location")
        capacity = c1.number_input("Total storage capacity (tonnes)", min_value=0.01, value=100000.0)
        initial = c2.number_input("Initial ash inventory (tonnes)", min_value=0.0, value=0.0)
        area = c1.number_input("Pond area (optional; enter 0 if unknown)", min_value=0.0, value=0.0)
        commissioned = c2.date_input("Commissioning date (optional)", value=None)
        status = st.selectbox("Pond status", ["Active", "Inactive", "Under rehabilitation", "Closed"])
        remarks = st.text_area("Additional remarks")
        warning, near, interval = 75.0, 90.0, 30
        if user.role == "Administrator":
            st.caption("Configure alert and inspection thresholds from the approved site procedure.")
            warning = st.number_input("Capacity warning threshold (%)", min_value=0.01, max_value=99.0, value=75.0)
            near = st.number_input("Near-capacity threshold (%)", min_value=0.02, max_value=100.0, value=90.0)
            interval = st.number_input("Periodic inspection interval (days)", min_value=1, value=30)
        submitted = st.form_submit_button("Register ash pond", type="primary")
    if submitted:
        plant = plant_options[plant_label]
        try:
            result = register_pond(db, created_by_user_id=user.id, pond_id=pond_id,
                power_plant=power_plant or (plant.name if plant else ""), pond_name=pond_name,
                location=location or (plant.location if plant else ""), total_capacity_tonnes=capacity,
                initial_inventory_tonnes=initial, pond_area=area if area else None,
                commissioning_date=commissioned, status=status, remarks=remarks,
                warning_capacity_pct=warning, near_capacity_pct=near,
                inspection_interval_days=int(interval), marketplace_plant_id=plant.id if plant else None)
            st.success(f"Pond {result.pond_id} registered.")
        except ValueError as exc:
            st.error(str(exc))
    ponds = _ponds(db, user)
    if user.role == "Administrator" and ponds:
        with st.expander("Update capacity alert settings"):
            p = _pond_select(db, user, "registration_settings_pond")
            if p:
                with st.form("capacity_settings", border=True):
                    warn = st.number_input("Warning %", min_value=0.01, max_value=99.0, value=float(p.warning_capacity_pct))
                    near_pct = st.number_input("Near capacity %", min_value=0.02, max_value=100.0, value=float(p.near_capacity_pct))
                    days = st.number_input("Inspection interval (days)", min_value=1, value=int(p.inspection_interval_days))
                    save = st.form_submit_button("Save settings")
                if save:
                    try:
                        update_capacity_thresholds(db, pond_pk=p.id, administrator_user_id=user.id,
                            warning_pct=warn, near_pct=near_pct, inspection_interval_days=days)
                        st.success("Site capacity and inspection thresholds updated.")
                    except ValueError as exc:
                        st.error(str(exc))


def _inventory(db, user):
    st.title("Pond inventory management")
    pond = _pond_select(db, user, "inventory_pond")
    if not pond:
        return
    snap = get_inventory_snapshot(db, pond.id)
    c1, c2, c3 = st.columns(3)
    c1.metric("Current estimated inventory", f"{snap.current_inventory_tonnes:,.2f} t", border=True)
    c2.metric("Remaining capacity", f"{snap.remaining_capacity_tonnes:,.2f} t", border=True)
    c3.metric("Capacity occupied", f"{snap.capacity_occupied_pct:.1f}%", snap.capacity_status, border=True)
    st.caption("Daily outflow must exclude recovered ash. Recovered quantity is subtracted separately by the inventory formula.")
    with st.form("daily_inventory", border=True):
        record_date = st.date_input("Record date", value=date.today())
        a, b, c = st.columns(3)
        inflow = a.number_input("Daily inflow (tonnes)", min_value=0.0, value=0.0)
        outflow = b.number_input("Daily outflow excluding recovered ash (tonnes)", min_value=0.0, value=0.0)
        recovered = c.number_input("Ash recovered (tonnes)", min_value=0.0, value=0.0)
        source = st.text_input("Source information", placeholder="Shift log, weighbridge summary, survey, etc.")
        ref = st.text_input("Source reference (optional)")
        exception = st.checkbox("Administrator-reviewed capacity exception (only for inventory above capacity)", disabled=user.role != "Administrator")
        reason = st.text_area("Exception review reason") if exception else ""
        save = st.form_submit_button("Record daily inventory", type="primary")
    if save:
        try:
            row = record_inventory(db, pond_pk=pond.id, recorded_by_user_id=user.id,
                record_date=record_date, inflow_tonnes=inflow, outflow_tonnes=outflow,
                recovered_tonnes=recovered, source_information=source, source_reference=ref,
                capacity_exception=exception, exception_reason=reason)
            st.success(f"Saved inventory {row.estimated_inventory_tonnes:,.2f} t; remaining capacity {row.remaining_capacity_tonnes:,.2f} t.")
        except ValueError as exc:
            st.error(str(exc))
    records = db.scalars(select(PondInventoryRecord).where(PondInventoryRecord.pond_pk == pond.id).order_by(PondInventoryRecord.record_date.desc())).all()
    if records:
        st.subheader("Saved daily records")
        st.dataframe(pd.DataFrame([{"Date": r.record_date, "Inflow (t)": r.inflow_tonnes,
            "Outflow excluding recovery (t)": r.outflow_tonnes, "Recovered (t)": r.recovered_tonnes,
            "Estimated inventory (t)": r.estimated_inventory_tonnes,
            "Remaining capacity (t)": r.remaining_capacity_tonnes, "Source": r.source_information,
            "Capacity exception": r.capacity_exception} for r in records]), hide_index=True,
            alt="Daily ash pond movements and calculated inventory")


def _capacity(db, user):
    st.title("Capacity monitoring dashboard")
    pond = _pond_select(db, user, "capacity_pond")
    if not pond:
        return
    refresh_pond_alerts(db, pond.id)
    issues = audit_inventory_consistency(db, pond.id)
    data = dashboard_summary(db, pond.id)
    snap = data["snapshot"]
    cols = st.columns(4)
    cols[0].metric("Total pond capacity", f"{pond.total_capacity_tonnes:,.0f} t", border=True)
    cols[1].metric("Estimated inventory", f"{snap.current_inventory_tonnes:,.0f} t", border=True)
    cols[2].metric("Remaining capacity", f"{snap.remaining_capacity_tonnes:,.0f} t", border=True)
    cols[3].metric("Capacity occupied", f"{snap.capacity_occupied_pct:.1f}%", snap.capacity_status, border=True)
    st.caption(f"Latest daily inflow: {data['daily_inflow']:,.1f} t · latest daily outflow: {data['daily_outflow']:,.1f} t. Alerts use configured inventory thresholds only; they are not structural safety or breach predictions.")
    if issues:
        st.error(f"{len(issues)} inventory history inconsistency(ies) need reconciliation.")
    history = pd.DataFrame(inventory_history(db, pond.id))
    st.plotly_chart(px.line(history, x="date", y="inventory_tonnes", markers=True,
        title=f"{pond.pond_id}: estimated inventory history", labels={"date": "Record date", "inventory_tonnes": "Inventory (tonnes)"}), width="stretch", theme="streamlit",
        alt=f"Estimated inventory is {snap.current_inventory_tonnes:,.0f} tonnes at the latest recorded date")
    if not data["records"]:
        st.info("Only initial inventory is recorded. No daily movements have been entered.")


def _recovery(db, user):
    st.title("Legacy ash recovery assessment")
    if user.role not in {"Administrator", "Supplier"}:
        st.info("Administrator or supplier access is required to create assessments.")
        return
    pond = _pond_select(db, user, "recovery_pond")
    if not pond:
        return
    inventory = get_inventory_snapshot(db, pond.id).current_inventory_tonnes
    buyers = db.scalars(select(MarketplaceUser).where(MarketplaceUser.role == "Buyer").order_by(MarketplaceUser.company_name)).all()
    estimates = db.scalars(select(CostEstimate).order_by(CostEstimate.created_at.desc())).all()
    with st.form("recovery_assessment", border=True):
        c1, c2 = st.columns(2)
        recoverable = c1.number_input("Estimated recoverable quantity (t)", min_value=0.01, max_value=max(inventory, 0.01), value=min(1.0, max(inventory, 0.01)))
        usable = c2.number_input("Expected usable output (t)", min_value=0.01, max_value=max(inventory, 0.01), value=min(1.0, max(inventory, 0.01)))
        c1, c2, c3 = st.columns(3)
        excavation = c1.number_input("Excavation cost (₹)", min_value=0.0, value=0.0)
        processing = c2.number_input("Processing cost (₹)", min_value=0.0, value=0.0)
        testing = c3.number_input("Testing cost (₹)", min_value=0.0, value=0.0)
        c1, c2, c3 = st.columns(3)
        transport = c1.number_input("Transport cost (₹)", min_value=0.0, value=0.0)
        other = c2.number_input("Other recovery costs (₹)", min_value=0.0, value=0.0)
        price = c3.number_input("Expected selling price (₹/usable tonne)", min_value=0.0, value=0.0)
        buyer_options = {"No buyer identified": None} | {f"{b.company_name} · {b.location}": b.id for b in buyers}
        buyer_label = st.selectbox("Potential buyer", list(buyer_options))
        buyer_status_options = ["Unconfirmed", "Confirmed", "Unavailable"] if user.role == "Administrator" else ["Unconfirmed", "Unavailable"]
        buyer_status = st.selectbox("Buyer availability", buyer_status_options)
        market_options = {"No Step 6 estimate selected": None} | {
            f"Cost estimate #{e.id} · ₹{e.delivered_cost_per_tonne:,.2f}/t · {e.batch.batch_id}": e.id for e in estimates}
        market_label = st.selectbox("Compare against Step 6 marketplace estimate (optional)", list(market_options))
        sample_status = st.selectbox("Sampling status", ["Not started", "In progress", "Complete"])
        lab_status = st.selectbox("Laboratory testing status", ["Not tested", "Testing in progress", "Verified"] if user.role == "Administrator" else ["Not tested", "Testing in progress"])
        environmental = st.selectbox("Environmental assessment", ["Pending", "Under review", "Approved", "Rejected"] if user.role == "Administrator" else ["Pending", "Under review"])
        approvals = st.selectbox("Applicable approvals", ["Pending", "Under review", "Approved", "Rejected"] if user.role == "Administrator" else ["Pending", "Under review"])
        assess_date = st.date_input("Assessment date", value=date.today())
        note = st.text_area("Assessment notes")
        submitted = st.form_submit_button("Save recovery assessment", type="primary")
    if submitted:
        st.caption("Recovery assessment is planning only. After recovery occurs, enter the recovered tonnes once in Pond Inventory Management; creating this assessment does not change inventory.")
        try:
            row = create_recovery_assessment(db, created_by_user_id=user.id, pond_pk=pond.id,
                estimated_recoverable_tonnes=recoverable, expected_usable_tonnes=usable,
                excavation_cost=excavation, processing_cost=processing, testing_cost=testing,
                transport_cost=transport, other_cost=other, expected_selling_price_per_tonne=price,
                potential_buyer_id=buyer_options[buyer_label], sampling_status=sample_status,
                laboratory_status=lab_status, environmental_assessment_status=environmental,
                applicable_approvals_status=approvals, assessment_date=assess_date,
                decision_note=note, marketplace_cost_estimate_id=market_options[market_label],
                buyer_availability_status=buyer_status)
            st.success(f"Assessment #{row.id} saved. Cost ₹{row.recovery_cost_total:,.2f}; potential revenue ₹{row.potential_revenue:,.2f}; estimated difference ₹{row.economic_difference:,.2f}.")
            st.warning("Positive estimated economics do not approve recovery. Quality verification, buyer availability, environmental review, and applicable approvals are required.")
            if row.marketplace_cost_estimate_id:
                market = db.get(CostEstimate, row.marketplace_cost_estimate_id)
                recovery_cost_per_tonne = row.recovery_cost_total / row.expected_usable_tonnes
                difference = recovery_cost_per_tonne - market.delivered_cost_per_tonne
                st.info(f"Cost comparison: estimated recovery cost ₹{recovery_cost_per_tonne:,.2f}/usable tonne versus Step 6 delivered cost ₹{market.delivered_cost_per_tonne:,.2f}/tonne (difference ₹{difference:,.2f}/tonne). This compares estimates with different scopes; review their assumptions before using it.")
        except ValueError as exc:
            st.error(str(exc))
    rows = db.scalars(select(RecoveryAssessment).where(RecoveryAssessment.pond_pk == pond.id).order_by(RecoveryAssessment.assessment_date.desc())).all()
    if rows:
        st.subheader("Saved assessments and decisions")
        st.dataframe(pd.DataFrame([{"ID": r.id, "Date": r.assessment_date,
            "Recoverable (t)": r.estimated_recoverable_tonnes, "Usable (t)": r.expected_usable_tonnes,
            "Cost": r.recovery_cost_total, "Revenue": r.potential_revenue,
            "Difference": r.economic_difference, "Approval": r.approval_status,
            "Step 6 estimate": r.marketplace_cost_estimate_id} for r in rows]), hide_index=True,
            alt="Legacy ash recovery cost and approval assessments")
        if user.role == "Administrator":
            pending = [r for r in rows if r.approval_status == "Pending"]
            if pending:
                selected = st.selectbox("Assessment for explicit review", [r.id for r in pending])
                record = next(r for r in pending if r.id == selected)
                a, b = st.columns(2)
                a.write(f"Sampling: {record.sampling_status} · Lab: {record.laboratory_status}")
                b.write(f"Buyer: {'identified' if record.potential_buyer_id else 'not identified'} ({record.buyer_availability_status}) · Environmental: {record.environmental_assessment_status} · Approvals: {record.applicable_approvals_status}")
                with st.expander("Update readiness evidence before decision"):
                    with st.form(f"readiness_{record.id}", border=True):
                        rs = st.selectbox("Sampling status", ["Not started", "In progress", "Complete"], index=["Not started", "In progress", "Complete"].index(record.sampling_status))
                        rl = st.selectbox("Laboratory status", ["Not tested", "Testing in progress", "Verified"], index=["Not tested", "Testing in progress", "Verified"].index(record.laboratory_status))
                        re = st.selectbox("Environmental assessment", ["Pending", "Under review", "Approved", "Rejected"], index=["Pending", "Under review", "Approved", "Rejected"].index(record.environmental_assessment_status))
                        ra = st.selectbox("Applicable approvals", ["Pending", "Under review", "Approved", "Rejected"], index=["Pending", "Under review", "Approved", "Rejected"].index(record.applicable_approvals_status))
                        rb = st.selectbox("Buyer availability", ["Unconfirmed", "Confirmed", "Unavailable"], index=["Unconfirmed", "Confirmed", "Unavailable"].index(record.buyer_availability_status))
                        rn = st.text_input("Readiness note", value=record.decision_note)
                        update = st.form_submit_button("Save readiness status")
                    if update:
                        try:
                            update_recovery_readiness(db, assessment_id=record.id, user_id=user.id,
                                sampling_status=rs, laboratory_status=rl,
                                environmental_assessment_status=re,
                                applicable_approvals_status=ra, buyer_availability_status=rb,
                                decision_note=rn)
                            st.success("Readiness statuses updated."); st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
                decision_note = st.text_input("Decision note", key="recovery_decision_note")
                c1, c2 = st.columns(2)
                if c1.button("Approve recovery assessment"):
                    try:
                        decide_recovery_assessment(db, assessment_id=record.id, administrator_user_id=user.id, decision="Approved", note=decision_note)
                        st.success("Assessment approved after required gates passed."); st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
                if c2.button("Reject recovery assessment"):
                    decide_recovery_assessment(db, assessment_id=record.id, administrator_user_id=user.id, decision="Rejected", note=decision_note)
                    st.success("Assessment rejected."); st.rerun()


def _inspections(db, user):
    st.title("Environmental inspection records")
    if user.role not in {"Administrator", "Supplier"}:
        st.info("Administrator or supplier access is required to record inspections.")
        return
    pond = _pond_select(db, user, "inspection_pond")
    if not pond:
        return
    with st.form("inspection_record", border=True):
        c1, c2 = st.columns(2)
        inspection_id = c1.text_input("Unique inspection ID")
        inspection_date = c2.date_input("Inspection date", value=date.today())
        inspector = c1.text_input("Inspector")
        weather = c2.text_input("Weather conditions")
        dust = st.text_area("Visible dust observations")
        water = st.text_area("Water-level observations")
        drainage = st.text_area("Drainage observations")
        embankment = st.text_area("Embankment visual observations")
        water_obs = st.text_area("Nearby stream / groundwater observations (if available)")
        document = st.text_input("Photograph or document reference (optional; path/reference only)")
        remarks = st.text_area("Remarks")
        status = st.selectbox("Inspection status", ["Normal observation", "Attention required", "Further investigation required"])
        action = st.text_area("Follow-up action (optional)")
        due = st.date_input("Follow-up due date (optional)", value=None)
        submitted = st.form_submit_button("Save inspection", type="primary")
    if submitted:
        try:
            row = record_inspection(db, created_by_user_id=user.id, pond_pk=pond.id,
                inspection_id=inspection_id, inspection_date=inspection_date, inspector=inspector,
                inspection_status=status, weather_conditions=weather,
                visible_dust_observations=dust, water_level_observations=water,
                drainage_observations=drainage, embankment_visual_observations=embankment,
                nearby_water_observations=water_obs, document_reference=document,
                remarks=remarks, follow_up_action=action, follow_up_due_date=due)
            st.success(f"Inspection {row.inspection_id} recorded.")
            st.caption("Visual notes are observations only; they do not establish contamination status or structural safety.")
        except ValueError as exc:
            st.error(str(exc))
    inspections = db.scalars(select(EnvironmentalInspection).where(EnvironmentalInspection.pond_pk == pond.id).order_by(EnvironmentalInspection.inspection_date.desc())).all()
    st.dataframe(pd.DataFrame([{"Inspection": r.inspection_id, "Date": r.inspection_date,
        "Inspector": r.inspector, "Status": r.inspection_status,
        "Follow-up": r.follow_up_action, "Due": r.follow_up_due_date,
        "Reference": r.document_reference} for r in inspections]), hide_index=True,
        alt="Environmental inspection observations and follow-up status")


def _measurements(db, user):
    st.title("Environmental measurements")
    if user.role not in {"Administrator", "Supplier"}:
        st.info("Administrator or supplier access is required to record site measurements.")
        return
    pond = _pond_select(db, user, "measurement_pond")
    if not pond:
        return
    if user.role == "Administrator":
        with st.expander("Configure a site-specific measurement alert limit"):
            st.caption("Use only an approved site procedure. No regulatory or universal thresholds are preloaded.")
            with st.form("measurement_limit", border=True):
                parameter = st.text_input("Parameter")
                unit = st.text_input("Unit")
                operator = st.selectbox("Alert when result is", ["above", "below"])
                limit = st.number_input("Approved limit value", value=0.0)
                reference = st.text_input("Approved procedure reference")
                active = st.checkbox("Active", value=True)
                save_limit = st.form_submit_button("Save monitoring limit")
            if save_limit:
                try:
                    configure_measurement_limit(db, administrator_user_id=user.id, pond_pk=pond.id,
                        parameter_name=parameter, measurement_unit=unit, comparison_operator=operator,
                        limit_value=limit, approved_procedure_reference=reference, is_active=active)
                    st.success("Site-specific alert limit saved.")
                except ValueError as exc:
                    st.error(str(exc))
    with st.form("pond_measurement", border=True):
        c1, c2 = st.columns(2)
        parameter = c1.text_input("Measured parameter")
        value = c2.number_input("Measured value", value=0.0)
        unit = c1.text_input("Measurement unit")
        location = c2.text_input("Sampling location")
        method = st.text_input("Sampling / measurement method")
        measured = st.date_input("Measurement date", value=date.today())
        lab = st.text_input("Laboratory (if applicable)")
        ref = st.text_input("Report or source reference")
        verified = user.role == "Administrator" and st.checkbox("Laboratory result verified by administrator")
        verifier = st.text_input("Reviewer name") if verified else ""
        saved = st.form_submit_button("Record environmental measurement", type="primary")
    if saved:
        try:
            record_measurement(db, recorded_by_user_id=user.id, pond_pk=pond.id,
                parameter_name=parameter, measured_value=value, measurement_unit=unit,
                sampling_location=location, method=method, measurement_date=measured,
                laboratory=lab, verification_status="Verified" if verified else "Pending",
                verified_by=verifier, source_reference=ref)
            st.success("Measurement recorded. It is not treated as laboratory-verified unless explicitly verified by an administrator.")
        except ValueError as exc:
            st.error(str(exc))
    limits = db.scalars(select(EnvironmentalMonitoringLimit).where(EnvironmentalMonitoringLimit.pond_pk == pond.id)).all()
    if limits:
        st.subheader("Configured approved site limits")
        st.dataframe(pd.DataFrame([{"Parameter": x.parameter_name, "Unit": x.measurement_unit,
            "Rule": f"{x.comparison_operator} {x.limit_value:g}", "Procedure": x.approved_procedure_reference,
            "Active": x.is_active} for x in limits]), hide_index=True,
            alt="Approved site-specific environmental monitoring limits")
    rows = db.scalars(select(EnvironmentalMeasurement).where(EnvironmentalMeasurement.pond_pk == pond.id).order_by(EnvironmentalMeasurement.measurement_date.desc())).all()
    st.subheader("Recorded environmental measurements")
    st.dataframe(pd.DataFrame([{"Parameter": r.parameter_name, "Value": r.measured_value,
        "Unit": r.measurement_unit, "Location": r.sampling_location, "Method": r.method,
        "Date": r.measurement_date, "Laboratory": r.laboratory,
        "Verification": r.verification_status, "Reference": r.source_reference} for r in rows]), hide_index=True,
        alt="Environmental measurement values, units, locations, and verification status")


def _alerts(db, user):
    st.title("Alerts and follow-up actions")
    pond = _pond_select(db, user, "alerts_pond")
    if not pond:
        return
    refresh_pond_alerts(db, pond.id)
    audit_inventory_consistency(db, pond.id)
    alerts = db.scalars(select(EnvironmentalAlert).where(EnvironmentalAlert.pond_pk == pond.id).order_by(EnvironmentalAlert.created_at.desc())).all()
    open_rows = [a for a in alerts if a.status in {"Open", "Acknowledged"}]
    if open_rows:
        st.warning(f"{len(open_rows)} open or acknowledged alert(s). Review site procedures and document follow-up.")
        st.dataframe(pd.DataFrame([{"ID": a.id, "Type": a.alert_type, "Severity": a.severity,
            "Status": a.status, "Message": a.message, "Follow-up action": a.follow_up_action,
            "Created": a.created_at} for a in open_rows]), hide_index=True,
            alt="Open pond alerts and their follow-up actions")
        selected = st.selectbox("Select alert", [a.id for a in open_rows])
        alert = next(a for a in open_rows if a.id == selected)
        action = st.text_input("Document follow-up", value=alert.follow_up_action)
        c1, c2 = st.columns(2)
        if c1.button("Acknowledge alert"):
            update_alert_status(db, alert_id=alert.id, user_id=user.id,
                status="Acknowledged", follow_up_action=action)
            st.success("Alert acknowledged."); st.rerun()
        if c2.button("Resolve alert"):
            if not action.strip():
                st.error("Document the follow-up action before resolving.")
            else:
                update_alert_status(db, alert_id=alert.id, user_id=user.id,
                    status="Resolved", follow_up_action=action)
                st.success("Alert resolved and retained in history."); st.rerun()
    else:
        st.success("No open alerts for this pond.")
    inspections = db.scalars(select(EnvironmentalInspection).where(
        EnvironmentalInspection.pond_pk == pond.id,
        EnvironmentalInspection.follow_up_action != "").order_by(EnvironmentalInspection.follow_up_due_date)).all()
    st.subheader("Inspection follow-up actions")
    st.dataframe(pd.DataFrame([{"Inspection": x.inspection_id, "Action": x.follow_up_action,
        "Due date": x.follow_up_due_date, "Status": x.inspection_status} for x in inspections]), hide_index=True,
        alt="Inspection follow-up actions and due dates")
    st.subheader("Alert history")
    st.dataframe(pd.DataFrame([{"ID": x.id, "Type": x.alert_type, "Severity": x.severity,
        "Status": x.status, "Created": x.created_at, "Resolved": x.resolved_at} for x in alerts]), hide_index=True,
        alt="Historical pond alert and resolution records")
    st.caption("Capacity alerts are based on entered inventory only. No live sensors, contamination conclusions, or breach predictions are provided.")


def _analytics(db, user):
    st.title("Historical pond analytics")
    pond = _pond_select(db, user, "analytics_pond")
    if not pond:
        return
    hist = pd.DataFrame(inventory_history(db, pond.id))
    st.plotly_chart(px.line(hist, x="date", y="inventory_tonnes", markers=True,
        title="Pond inventory over time", labels={"date": "Date", "inventory_tonnes": "Inventory (tonnes)"}), width="stretch", theme="streamlit",
        alt="Recorded ash pond inventory trend over time")
    records = db.scalars(select(PondInventoryRecord).where(PondInventoryRecord.pond_pk == pond.id).order_by(PondInventoryRecord.record_date)).all()
    if records:
        flow = pd.DataFrame([{"Date": r.record_date, "Inflow": r.inflow_tonnes,
            "Outflow": r.outflow_tonnes, "Recovered": r.recovered_tonnes} for r in records]).melt("Date", var_name="Movement", value_name="Tonnes")
        st.plotly_chart(px.bar(flow, x="Date", y="Tonnes", color="Movement", barmode="group", title="Daily inflow, outflow, and recovered ash (separate movements)"), width="stretch", theme="streamlit",
            alt="Daily inflow, outflow excluding recovery, and recovered ash quantities")
        util = pd.DataFrame([{"Date": r.record_date, "Capacity utilisation (%)": r.estimated_inventory_tonnes / pond.total_capacity_tonnes * 100} for r in records])
        st.plotly_chart(px.line(util, x="Date", y="Capacity utilisation (%)", markers=True, title="Capacity utilisation"), width="stretch", theme="streamlit",
            alt="Recorded pond capacity utilisation over time")
    recoveries = db.scalars(select(RecoveryAssessment).where(RecoveryAssessment.pond_pk == pond.id).order_by(RecoveryAssessment.assessment_date)).all()
    if recoveries:
        recovery = pd.DataFrame([{"Assessment": f"#{r.id}", "Recovery cost": r.recovery_cost_total,
            "Potential revenue": r.potential_revenue, "Estimated difference": r.economic_difference} for r in recoveries])
        st.plotly_chart(px.bar(recovery, x="Assessment", y=["Recovery cost", "Potential revenue"], barmode="group", title="Recovery economics (estimates)"), width="stretch", theme="streamlit",
            alt="Estimated recovery cost compared with potential revenue by assessment")
    inspections = db.scalars(select(EnvironmentalInspection).where(EnvironmentalInspection.pond_pk == pond.id).order_by(EnvironmentalInspection.inspection_date)).all()
    if inspections:
        idf = pd.DataFrame([{"Date": x.inspection_date, "Status": x.inspection_status, "Inspection": x.inspection_id} for x in inspections])
        st.plotly_chart(px.scatter(idf, x="Date", y="Status", color="Status", hover_name="Inspection", title="Inspection history"), width="stretch", theme="streamlit",
            alt="Inspection dates and recorded attention status")
    actions = [x for x in inspections if x.follow_up_action]
    st.subheader("Outstanding inspection follow-ups")
    st.dataframe(pd.DataFrame([{"Inspection": x.inspection_id, "Action": x.follow_up_action, "Due": x.follow_up_due_date} for x in actions]), hide_index=True,
        alt="Outstanding environmental inspection actions and deadlines")
    st.caption("Analytics show recorded estimates and observations. No structural risk or contamination status is inferred.")


with SessionLocal() as db:
    user_id = st.session_state.get("market_user_id")
    user = db.get(MarketplaceUser, user_id) if user_id else None
    if not user:
        st.info("Sign in through Marketplace home to access ash pond and environmental monitoring.")
    elif PAGE == "Ash Pond Registration":
        _pond_registration(db, user)
    elif PAGE == "Pond Inventory Management":
        _inventory(db, user)
    elif PAGE == "Capacity Monitoring Dashboard":
        _capacity(db, user)
    elif PAGE == "Legacy Ash Recovery Assessment":
        _recovery(db, user)
    elif PAGE == "Environmental Inspection Records":
        _inspections(db, user)
    elif PAGE == "Environmental Measurements":
        _measurements(db, user)
    elif PAGE == "Alerts and Follow-up Actions":
        _alerts(db, user)
    elif PAGE == "Historical Analytics":
        _analytics(db, user)
