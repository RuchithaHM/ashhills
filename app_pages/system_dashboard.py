"""Unified system overview and source-linked sustainability analytics."""
from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import func, select

from database.connection import SessionLocal
from database.marketplace_models import MarketplaceUser
from database.models import AshBatch, AshSample, BatchHistory, LaboratoryResult, QualityEvaluation
from database.marketplace_models import (BuyerEnquiry, CostEstimate, MarketplaceListing,
    MarketplacePlant, MarketplaceUser, OrderFulfillmentEvent, PurchaseOrder, TransportQuotation)
from database.pond_models import AshPond, EnvironmentalInspection, PondInventoryRecord
from marketplace import available_listing_quantity


st.title("ASHLOOP system overview", icon=":material/dashboard:")
st.caption("Operational totals use recorded database entries. CO₂ savings are unavailable because no approved baseline or emission factors are configured.")
with SessionLocal() as auth_session:
    active_user_id = st.session_state.get("market_user_id")
    active_user = auth_session.get(MarketplaceUser, active_user_id) if active_user_id else None
if not active_user or active_user.role != "Administrator":
    st.info("Sign in with an administrator account to view system-wide operational metrics.")
    st.stop()
today = date.today()
with SessionLocal() as option_session:
    filter_batches = option_session.scalars(select(AshBatch)).all()
plant_options = sorted({row.power_plant for row in filter_batches})
type_options = sorted({row.ash_type for row in filter_batches})
with st.sidebar:
    st.subheader("Dashboard filters")
    start_date, end_date = st.date_input("Production date range", value=(today - timedelta(days=365), today), key="system_dates")
    plants = st.multiselect("Power plant", options=plant_options, key="system_plant_filter")
    ash_types = st.multiselect("Ash type", options=type_options, key="system_type_filter")

with SessionLocal() as session:
    all_batches = session.scalars(select(AshBatch).order_by(AshBatch.production_date)).all()
    selected_batches = [b for b in all_batches if start_date <= b.production_date <= end_date
        and (not plants or b.power_plant in plants) and (not ash_types or b.ash_type in ash_types)]
    ids = [b.id for b in selected_batches]
    batch_tonnes = sum(b.quantity_tonnes for b in selected_batches)
    tests = session.scalar(select(func.count(LaboratoryResult.id)).select_from(LaboratoryResult).join(AshSample, LaboratoryResult.sample_pk == AshSample.id).where(AshSample.batch_pk.in_(ids))) if ids else 0
    samples = session.scalar(select(func.count(AshSample.id)).where(AshSample.batch_pk.in_(ids))) if ids else 0
    verified_batches = session.scalar(select(func.count(func.distinct(AshSample.batch_pk))).select_from(AshSample).join(LaboratoryResult, LaboratoryResult.sample_pk == AshSample.id).where(AshSample.batch_pk.in_(ids), LaboratoryResult.verification_status == "Verified")) if ids else 0
    pending_tests = session.scalar(select(func.count(LaboratoryResult.id)).select_from(LaboratoryResult).join(AshSample, LaboratoryResult.sample_pk == AshSample.id).where(AshSample.batch_pk.in_(ids), LaboratoryResult.verification_status == "Pending")) if ids else 0
    evaluations = session.scalars(select(QualityEvaluation).where(QualityEvaluation.batch_pk.in_(ids))).all() if ids else []
    listings = session.scalars(select(MarketplaceListing).where(MarketplaceListing.status == "Active")).all()
    requirements = session.scalars(select(BuyerEnquiry)).all()
    orders = session.scalars(select(PurchaseOrder).where(PurchaseOrder.batch_pk.in_(ids))).all() if ids else []
    order_ids = [o.id for o in orders]
    dispatch_qty = session.scalar(select(func.coalesce(func.sum(OrderFulfillmentEvent.quantity_tonnes), 0)).where(OrderFulfillmentEvent.event_type == "Dispatch", OrderFulfillmentEvent.purchase_order_id.in_(order_ids))) if order_ids else 0
    delivered_qty = session.scalar(select(func.coalesce(func.sum(OrderFulfillmentEvent.quantity_tonnes), 0)).where(OrderFulfillmentEvent.event_type == "Delivery confirmation", OrderFulfillmentEvent.purchase_order_id.in_(order_ids))) if order_ids else 0
    pond_rows = session.scalars(select(AshPond)).all()
    pond_inventory = 0.0
    recovered = 0.0
    for pond in pond_rows:
        latest = session.scalar(select(PondInventoryRecord).where(PondInventoryRecord.pond_pk == pond.id, PondInventoryRecord.record_date <= end_date).order_by(PondInventoryRecord.record_date.desc()))
        pond_inventory += latest.estimated_inventory_tonnes if latest else pond.initial_inventory_tonnes
        recovered += session.scalar(select(func.coalesce(func.sum(PondInventoryRecord.recovered_tonnes), 0)).where(PondInventoryRecord.pond_pk == pond.id, PondInventoryRecord.record_date.between(start_date, end_date))) or 0
    capacity = sum(p.total_capacity_tonnes for p in pond_rows)
    inspections = session.scalar(select(func.count(EnvironmentalInspection.id)).where(EnvironmentalInspection.inspection_date.between(start_date, end_date))) or 0
    outstanding = session.scalar(select(func.count(EnvironmentalInspection.id)).where(EnvironmentalInspection.follow_up_action != "", EnvironmentalInspection.inspection_status != "Normal observation")) or 0
    suppliers = session.scalar(select(func.count(MarketplaceUser.id)).where(MarketplaceUser.role == "Supplier")) or 0
    buyers = session.scalar(select(func.count(MarketplaceUser.id)).where(MarketplaceUser.role == "Buyer")) or 0
    registered_plants = session.scalar(select(func.count(MarketplacePlant.id))) or 0
    open_enquiries = session.scalar(select(func.count(BuyerEnquiry.id)).where(BuyerEnquiry.status.in_(["New", "Viewed", "Responded", "Negotiation"]))) or 0
    confirmed = sum(1 for o in orders if o.status in {"Confirmed", "Processing", "Dispatched", "Delivered"})
    available = sum(available_listing_quantity(session, listing.id) for listing in listings)
    potential_matches = 0
    # Potential matching count is intentionally not inferred from enquiries.
    from marketplace import find_matches
    from database.marketplace_models import BuyerRequirement
    for req in session.scalars(select(BuyerRequirement).where(BuyerRequirement.status == "Active")):
        potential_matches += sum(1 for result in find_matches(session, req.id) if result["eligible"])
    cost_estimates = session.scalars(select(CostEstimate).where(CostEstimate.batch_pk.in_(ids))).all() if ids else []
    average_estimated_delivered = (sum(c.delivered_cost_per_tonne for c in cost_estimates) / len(cost_estimates)) if cost_estimates else None
    listed_qty = sum(l.quantity_tonnes for l in listings)
    matched_qty = min(available, sum(r.required_quantity for r in session.scalars(select(BuyerRequirement).where(BuyerRequirement.status == "Active")).all()))

st.subheader("System indicators")
cols = st.columns(4)
for col, label, value in zip(cols, ["Registered marketplace plants", "Batches in period", "Generated tonnes", "Samples collected"], [registered_plants, len(selected_batches), f"{batch_tonnes:,.1f} t", samples]):
    col.metric(label, value, border=True)
cols = st.columns(4)
for col, label, value in zip(cols, ["Tests recorded", "Batches with verified result", "Tests pending", "Batches with evaluations"], [tests, verified_batches, pending_tests, len({e.batch_pk for e in evaluations})]):
    col.metric(label, value, border=True)
cols = st.columns(4)
for col, label, value in zip(cols, ["Suppliers", "Buyers", "Active listings", "Potential matches"], [suppliers, buyers, len(listings), potential_matches]):
    col.metric(label, value, border=True)
cols = st.columns(4)
for col, label, value in zip(cols, ["Open enquiries", "Confirmed orders", "Ordered tonnes", "Available listing tonnes"], [open_enquiries, confirmed, f"{sum(o.agreed_quantity for o in orders if o.status not in {'Cancelled'}):,.1f} t", f"{available:,.1f} t"]):
    col.metric(label, value, border=True)
cols = st.columns(4)
for col, label, value in zip(cols, ["Dispatched tonnes", "Delivered tonnes", "Pond inventory tonnes", "Recovered legacy tonnes"], [f"{float(dispatch_qty):,.1f} t", f"{float(delivered_qty):,.1f} t", f"{pond_inventory:,.1f} t", f"{float(recovered):,.1f} t"]):
    col.metric(label, value, border=True)
st.caption(f"Pond capacity {capacity:,.1f} t · inspections in period {inspections} · recorded follow-up actions needing attention {outstanding} · average estimated delivered cost {('₹{:,.2f}/t'.format(average_estimated_delivered) if average_estimated_delivered is not None else 'unavailable')}.")

st.subheader("Sustainability and material-flow distinctions")
utilization_pct = (float(delivered_qty) / batch_tonnes * 100) if batch_tonnes else None
st.write(f"Delivered or reused percentage: {utilization_pct:.1f}%" if utilization_pct is not None else "Delivered or reused percentage: unavailable (no generated quantity in the selected period).")
st.caption("Denominator: registered batch tonnes produced in the selected dates and filters. Numerator: delivery confirmations for purchase orders tied to those batches. Pond recovered tonnes are reported separately because no pond-to-batch lineage exists; do not add them to deliveries. Tested tonnes are unavailable because sampled quantity is not recorded; batches with test records are counted above. CO₂ impact is unavailable without a configured baseline and emission factors.")
flow = pd.DataFrame({"Material state": ["Generated", "Listed (total)", "Potentially matched (rough ceiling)", "Ordered (open/fulfilled)", "Delivered (confirmed)", "Recovered from ponds", "Awaiting buyer (active listing balance)"], "Tonnes": [batch_tonnes, listed_qty, matched_qty, sum(o.agreed_quantity for o in orders if o.status != "Cancelled"), float(delivered_qty), float(recovered), available]})
st.dataframe(flow, hide_index=True, width="stretch", alt="Material flow quantities in tonnes, separated by operational state.")
trend = pd.DataFrame()
with SessionLocal() as session:
    events = session.scalars(select(OrderFulfillmentEvent).where(OrderFulfillmentEvent.event_type == "Delivery confirmation").order_by(OrderFulfillmentEvent.occurred_at)).all()
    trend = pd.DataFrame([{"Month": e.occurred_at.strftime("%Y-%m"), "Delivered tonnes": e.quantity_tonnes} for e in events])
    plant_data = pd.DataFrame([{"Power plant": b.power_plant, "Generated tonnes": b.quantity_tonnes} for b in selected_batches])
generation_chart, delivery_chart = st.columns(2, gap="medium")
with generation_chart.container(border=True):
    if not plant_data.empty:
        st.plotly_chart(px.bar(plant_data.groupby("Power plant", as_index=False).sum(), x="Power plant", y="Generated tonnes", title="Ash generated by power plant"), width="stretch", key="system_generation_chart", config={"displayModeBar": False}, alt="Recorded production tonnage by power plant in the selected period")
    else:
        st.info("No recorded batch production matches these filters.")
with delivery_chart.container(border=True):
    if not trend.empty:
        monthly = trend.groupby("Month", as_index=False).sum()
        st.plotly_chart(px.line(monthly, x="Month", y="Delivered tonnes", markers=True, title="Monthly confirmed deliveries"), width="stretch", key="system_delivery_chart", config={"displayModeBar": False}, alt="Monthly quantities confirmed delivered by buyers")
    else:
        st.info("No delivery confirmations have been recorded yet.")

st.subheader("Batch lifecycle and downloadable traceability")
if not selected_batches:
    st.info("No batches match the selected date range and filters.")
else:
    batch_labels = {b.batch_id: f"{b.batch_id} · {b.power_plant} · {b.ash_type}" for b in selected_batches}
    chosen = st.selectbox("Select batch", list(batch_labels), format_func=lambda key: batch_labels[key])
    with SessionLocal() as session:
        batch = session.scalar(select(AshBatch).where(AshBatch.batch_id == chosen))
        samples_for_batch = session.scalars(select(AshSample).where(AshSample.batch_pk == batch.id)).all()
        result_rows = session.scalars(select(LaboratoryResult).join(AshSample).where(AshSample.batch_pk == batch.id)).all()
        eval_rows = session.scalars(select(QualityEvaluation).where(QualityEvaluation.batch_pk == batch.id)).all()
        history = session.scalars(select(BatchHistory).where(BatchHistory.batch_pk == batch.id).order_by(BatchHistory.occurred_at)).all()
        p_orders = session.scalars(select(PurchaseOrder).where(PurchaseOrder.batch_pk == batch.id)).all()
        p_order_ids = [o.id for o in p_orders]
        fulfills = session.scalars(select(OrderFulfillmentEvent).where(OrderFulfillmentEvent.purchase_order_id.in_(p_order_ids))).all() if p_order_ids else []
        listings_for_batch = session.scalars(select(MarketplaceListing).where(MarketplaceListing.batch_pk == batch.id)).all()
        enquiry_ids = [x.id for x in session.scalars(select(BuyerEnquiry).where(BuyerEnquiry.listing_id.in_([l.id for l in listings_for_batch]))).all()] if listings_for_batch else []
        quotes = session.scalars(select(TransportQuotation).where(TransportQuotation.batch_pk == batch.id)).all()
    stages = [
        ("Batch registration", True, batch.registered_at, "Registered"),
        ("Sample collection", bool(samples_for_batch), min((x.created_at for x in samples_for_batch), default=None), f"{len(samples_for_batch)} sample(s)" if samples_for_batch else "Incomplete"),
        ("Laboratory testing", bool(result_rows), min((x.created_at for x in result_rows), default=None), f"{len(result_rows)} result(s); {sum(x.verification_status == 'Verified' for x in result_rows)} verified" if result_rows else "Incomplete"),
        ("Quality passport", bool(result_rows), None, "Available" if result_rows else "Incomplete"),
        ("Application evaluation", bool(eval_rows), max((x.evaluated_at for x in eval_rows), default=None), f"{len(eval_rows)} evaluation(s)" if eval_rows else "Incomplete"),
        ("Processing assessment", any(x.event_type == "processing_assessment" for x in history), next((x.occurred_at for x in history if x.event_type == "processing_assessment"), None), "Recorded" if any(x.event_type == "processing_assessment" for x in history) else "Incomplete / not linked"),
        ("Marketplace listing", bool(listings_for_batch), min((x.created_at for x in listings_for_batch), default=None), f"{len(listings_for_batch)} listing(s)" if listings_for_batch else "Incomplete"),
        ("Buyer enquiry", bool(enquiry_ids), None, f"{len(enquiry_ids)} enquiry(ies)" if enquiry_ids else "Incomplete"),
        ("Purchase order", bool(p_orders), min((x.created_at for x in p_orders), default=None), f"{len(p_orders)} order(s)" if p_orders else "Incomplete"),
        ("Transport quotation", bool(quotes), max((x.quoted_at for x in quotes), default=None), f"{len(quotes)} quote(s)" if quotes else "Incomplete"),
        ("Dispatch record", any(x.event_type == "Dispatch" for x in fulfills), next((x.occurred_at for x in fulfills if x.event_type == "Dispatch"), None), "Recorded" if any(x.event_type == "Dispatch" for x in fulfills) else "Incomplete"),
        ("Delivery confirmation", any(x.event_type == "Delivery confirmation" for x in fulfills), next((x.occurred_at for x in fulfills if x.event_type == "Delivery confirmation"), None), "Buyer confirmed" if any(x.event_type == "Delivery confirmation" for x in fulfills) else "Incomplete"),
    ]
    lifecycle = pd.DataFrame([{"Stage": n, "Status": s, "Timestamp": t, "Details": d} for n, s, t, d in stages])
    st.dataframe(lifecycle, hide_index=True, width="stretch", alt="Batch lifecycle stages, statuses and recorded timestamps.")
    st.download_button("Download batch traceability CSV", lifecycle.to_csv(index=False).encode("utf-8-sig"), file_name=f"{chosen}-traceability.csv", mime="text/csv")
    if history:
        history_df = pd.DataFrame([{"Event": h.event_type, "Timestamp": h.occurred_at, "Summary": h.summary} for h in history])
        st.dataframe(history_df, hide_index=True, width="stretch", alt="Chronological batch history events.")
