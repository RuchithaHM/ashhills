"""Step 6 role-aware transport and cost views."""
import json
import math

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import select

from cost_optimization import (
    calculate_delivered_cost, compare_transport_quotations,
    create_transport_quotation, save_cost_estimate,
    save_processing_estimate, save_transporter_profile,
)
from database.connection import SessionLocal
from database.marketplace_models import (
    BuyerRequirement, CostEstimate, MarketplaceListing, MarketplaceUser,
    ProcessingCostEstimate, TransportQuotation, Transporter,
)
from database.models import AshBatch, QualityEvaluation


PAGE = st.session_state.get("ashloop_active_page_title", "Economic viability dashboard")


def _user(session):
    user_id = st.session_state.get("market_user_id")
    return session.get(MarketplaceUser, user_id) if user_id else None


def _login_needed():
    st.info("Sign in through the Marketplace home page to use Step 6.")


def _scope(session, user):
    requirements = session.scalars(select(BuyerRequirement).where(BuyerRequirement.status == "Active")).all()
    listings = session.scalars(select(MarketplaceListing).where(MarketplaceListing.status == "Active")).all()
    if user.role == "Buyer":
        requirements = [r for r in requirements if r.buyer_id == user.id]
    if user.role == "Supplier":
        listings = [l for l in listings if l.supplier_id == user.id]
    return requirements, listings


def _requirement_and_listing(session, user):
    requirements, listings = _scope(session, user)
    if not requirements or not listings:
        st.info("An active buyer requirement and active supplier listing are needed.")
        return None, None
    labels = {f"#{r.id} · {r.ash_type} · {r.required_quantity:g} t · {r.delivery_location}": r for r in requirements}
    req = st.selectbox("Buyer requirement", labels, key=f"req_{PAGE}")
    req = labels[req]
    candidates = [l for l in listings if session.get(AshBatch, l.batch_pk).ash_type.casefold() == req.ash_type.casefold()]
    if user.role == "Buyer":
        candidates = listings
    if not candidates:
        st.info("No active listing matches this requirement's ash type.")
        return None, None
    choices = {f"#{l.id} · {session.get(AshBatch, l.batch_pk).ash_type} · {session.get(AshBatch, l.batch_pk).batch_id} · ₹{l.price_per_tonne:,.2f}/t": l for l in candidates}
    label = st.selectbox("Supplier listing", choices, key=f"listing_{PAGE}")
    return req, choices[label]


def _show_breakdown(b):
    st.subheader("Delivered cost breakdown")
    st.dataframe(pd.DataFrame([
        ("Material", b.material_cost), ("Transport", b.transport_cost),
        ("Loading", b.loading_cost), ("Unloading", b.unloading_cost),
        ("Processing", b.processing_cost), ("Testing", b.testing_cost),
        ("Other", b.other_cost), ("Total delivered cost", b.total_delivered_cost),
    ], columns=["Cost component", "Amount"]), hide_index=True, width="stretch", alt="Estimated material, transport, handling and processing cost components")
    c1, c2, c3 = st.columns(3)
    c1.metric("Vehicle trips", b.number_of_trips, border=True)
    c2.metric("Total landed cost", f"₹{b.total_delivered_cost:,.2f}", border=True)
    c3.metric("Delivered cost / tonne", f"₹{b.delivered_cost_per_tonne:,.2f}", border=True)


def _transporter_page(session, user):
    st.title("Transporter management")
    existing = session.scalar(select(Transporter).where(Transporter.user_id == user.id))
    if user.role != "Transporter":
        st.info("This page is available to transporter accounts.")
        return
    with st.form("transporter_profile", border=True):
        c1, c2 = st.columns(2)
        company = c1.text_input("Company name", value=existing.company_name if existing else user.company_name)
        contacts = c2.text_input("Contact details", value=existing.contact_details if existing else user.contact_details or "")
        origin = c1.text_input("Starting location", value=existing.starting_location if existing else user.location or "")
        locations = c2.text_input("Service locations (comma separated)", value=", ".join(json.loads(existing.service_locations_json)) if existing else "")
        vehicle = c1.text_input("Vehicle type", value=existing.vehicle_type if existing else "")
        capacity = c2.number_input("Vehicle capacity (tonnes)", min_value=0.01, value=float(existing.vehicle_capacity_tonnes) if existing else 30.0)
        rate_type = st.radio("Default rate", ["Quoted cost per trip", "Cost per kilometre"], horizontal=True)
        amount = st.number_input("Default rate amount (₹)", min_value=0.0, value=float(existing.quoted_trip_cost if rate_type.startswith("Quoted") and existing and existing.quoted_trip_cost is not None else existing.cost_per_km if existing and existing.cost_per_km is not None else 0.0))
        extra = st.number_input("Additional charges per trip (₹)", min_value=0.0, value=float(existing.additional_charges_per_trip) if existing else 0.0)
        status = st.selectbox("Availability", ["Available", "Limited", "Unavailable"], index=["Available", "Limited", "Unavailable"].index(existing.availability_status) if existing else 0)
        submitted = st.form_submit_button("Save transporter profile", type="primary")
    if submitted:
        try:
            save_transporter_profile(session, user_id=user.id, company_name=company, contact_details=contacts,
                starting_location=origin, service_locations=[x.strip() for x in locations.split(",") if x.strip()],
                vehicle_type=vehicle, vehicle_capacity_tonnes=capacity,
                quoted_trip_cost=amount if rate_type.startswith("Quoted") else None,
                cost_per_km=amount if rate_type.startswith("Cost") else None,
                additional_charges_per_trip=extra, availability_status=status)
            st.success("Transporter profile saved.")
        except ValueError as exc:
            st.error(str(exc))


def _quotation_page(session, user):
    st.title("Add transport quotation")
    if user.role not in {"Supplier", "Transporter"}:
        st.info("Supplier and transporter accounts can submit transport quotations.")
        return
    requirements, listings = _scope(session, user)
    if user.role == "Transporter":
        requirements = session.scalars(select(BuyerRequirement).where(BuyerRequirement.status == "Active")).all()
        listings = session.scalars(select(MarketplaceListing).where(MarketplaceListing.status == "Active")).all()
    if not requirements or not listings:
        st.info("Active requirements and listings are needed before a quotation can be entered.")
        return
    rmap = {f"#{r.id} · {r.ash_type} · {r.required_quantity:g} t · {r.delivery_location}": r for r in requirements}
    rlabel = st.selectbox("Buyer requirement", rmap)
    req = rmap[rlabel]
    lmap = {f"#{l.id} · {session.get(AshBatch, l.batch_pk).ash_type} · {session.get(AshBatch, l.batch_pk).batch_id} · {session.get(MarketplaceUser, l.supplier_id).company_name}": l for l in listings if session.get(AshBatch, l.batch_pk).ash_type.casefold() == req.ash_type.casefold()}
    if not lmap:
        st.info("No matching active listings.")
        return
    llabel = st.selectbox("Supplier listing", lmap)
    listing = lmap[llabel]
    profile = session.scalar(select(Transporter).where(Transporter.user_id == user.id)) if user.role == "Transporter" else None
    if user.role == "Transporter" and not profile:
        st.warning("Save a transporter profile before submitting a quote.")
        return
    with st.form("transport_quote", border=True):
        origin = st.text_input("Origin", value=profile.starting_location if profile else "")
        destination = st.text_input("Destination (include buyer delivery location)", value=req.delivery_location)
        distance = st.number_input("Manually quoted distance (km)", min_value=0.01, value=1.0)
        vehicle = st.text_input("Vehicle type", value=profile.vehicle_type if profile else "")
        capacity = st.number_input("Vehicle capacity (tonnes)", min_value=0.01, value=float(profile.vehicle_capacity_tonnes) if profile else 30.0, disabled=bool(profile))
        rate_type = st.radio("Transport rate", ["Cost per trip", "Cost per kilometre"], horizontal=True)
        rate = st.number_input("Rate (₹)", min_value=0.0, value=0.0)
        c1, c2, c3 = st.columns(3)
        loading = c1.number_input("Loading / trip (₹)", min_value=0.0, value=0.0)
        unloading = c2.number_input("Unloading / trip (₹)", min_value=0.0, value=0.0)
        other = c3.number_input("Other transport / trip (₹)", min_value=0.0, value=float(profile.additional_charges_per_trip) if profile else 0.0)
        submitted = st.form_submit_button("Submit transport quotation", type="primary")
    if submitted:
        try:
            row = create_transport_quotation(session, actor_user_id=user.id, requirement_id=req.id,
                listing_id=listing.id, origin=origin, destination=destination, distance_km=distance,
                vehicle_type=vehicle, vehicle_capacity_tonnes=capacity,
                cost_per_trip=rate if rate_type == "Cost per trip" else None,
                cost_per_km=rate if rate_type == "Cost per kilometre" else None,
                loading_per_trip=loading, unloading_per_trip=unloading,
                other_charges_per_trip=other, transporter_id=profile.id if profile else None)
            st.success(f"Quotation #{row.id} saved · {row.number_of_trips} trips · manually entered distance/rates.")
        except ValueError as exc:
            st.error(str(exc))


def _cost_page(session, user, compare=False):
    st.title("Transport comparison" if compare else "Cost calculator")
    if user.role not in {"Buyer", "Supplier", "Administrator"}:
        st.info("Sign in as a buyer, supplier, or administrator to estimate delivered costs.")
        return
    req, listing = _requirement_and_listing(session, user)
    if not req or not listing:
        return
    quotes = session.scalars(select(TransportQuotation).where(TransportQuotation.requirement_id == req.id, TransportQuotation.listing_id == listing.id, TransportQuotation.status == "Available")).all()
    quote_map = {f"#{q.id} · {q.transporter.user.company_name if q.transporter else q.quoted_by.company_name} · {q.distance_km:g} km · {q.vehicle_capacity_tonnes:g} t": q for q in quotes}
    quote_label = st.selectbox("Transport quotation", ["Manual transport quote"] + list(quote_map), key=f"quote_{PAGE}")
    quote = quote_map.get(quote_label)
    processing = st.number_input("Processing cost per tonne (₹)", min_value=0.0, value=0.0, key=f"proc_{PAGE}")
    testing = st.number_input("Testing charges total (₹)", min_value=0.0, value=0.0, key=f"test_{PAGE}")
    other_total = st.number_input("Other fixed charges total (₹)", min_value=0.0, value=0.0, key=f"other_{PAGE}")
    supplier_costs = st.number_input("Supplier applicable costs (for net return, ₹)", min_value=0.0, value=0.0, key=f"suppcost_{PAGE}")
    baseline = st.number_input("Alternative total delivered cost (optional, ₹; 0 means not entered)", min_value=0.0, value=0.0, key=f"baseline_{PAGE}")
    if compare:
        if st.button("Compare available quotations", type="primary"):
            rows = compare_transport_quotations(quotes, material_price_per_tonne=listing.price_per_tonne,
                processing_cost_per_tonne=processing, testing_cost=testing, other_total=other_total)
            if rows:
                st.dataframe(pd.DataFrame([{
                    "Transporter": x["quotation"].transporter.user.company_name if x["quotation"].transporter else x["quotation"].quoted_by.company_name,
                    "Distance (km)": x["quotation"].distance_km, "Capacity (t)": x["quotation"].vehicle_capacity_tonnes,
                    "Trips": x["breakdown"].number_of_trips, "Transport cost (₹)": x["breakdown"].transport_cost,
                    "Delivered total (₹)": x["breakdown"].total_delivered_cost,
                    "Delivered ₹/t": x["breakdown"].delivered_cost_per_tonne,
                } for x in rows]), hide_index=True, width="stretch", alt="Transport quotations and estimated delivered cost comparison")
                st.success(f"Lowest delivered cost: quotation #{rows[0]['quotation'].id}. Shortest distance does not determine the recommendation.")
                st.caption("Comparison uses the active listing price, the entered processing/testing/fixed charges, and each available transport quote. No booking is made.")
            else:
                st.info("No available transport quotations for this requirement and listing.")
        return
    manual = {}
    if not quote:
        c1, c2 = st.columns(2)
        manual["distance_km"] = c1.number_input("Manual distance (km)", min_value=0.01, value=1.0)
        manual["vehicle_capacity_tonnes"] = c2.number_input("Vehicle capacity (tonnes)", min_value=0.01, value=30.0)
        rate_type = st.radio("Manual rate", ["Cost per trip", "Cost per kilometre"], horizontal=True)
        rate = st.number_input("Manual transport rate (₹)", min_value=0.0, value=0.0)
        manual["cost_per_trip"] = rate if rate_type == "Cost per trip" else None
        manual["cost_per_km"] = rate if rate_type == "Cost per kilometre" else None
        c1, c2 = st.columns(2)
        manual["loading_per_trip"] = c1.number_input("Loading / trip (₹)", min_value=0.0, value=0.0)
        manual["unloading_per_trip"] = c2.number_input("Unloading / trip (₹)", min_value=0.0, value=0.0)
        manual["other_per_trip"] = st.number_input("Other / trip (₹)", min_value=0.0, value=0.0)
    if st.button("Calculate and save estimate", type="primary"):
        try:
            kwargs = dict(transport_quotation_id=quote.id if quote else None, processing_cost_per_tonne=processing,
                testing_cost=testing, other_total=other_total, supplier_applicable_costs=supplier_costs,
                baseline_delivered_cost=baseline if baseline > 0 else None, **manual)
            estimate = save_cost_estimate(session, created_by_user_id=user.id, requirement_id=req.id, listing_id=listing.id, **kwargs)
            for label, val in [("Material", estimate.material_cost), ("Transport", estimate.transport_cost),
                               ("Loading", estimate.loading_cost), ("Unloading", estimate.unloading_cost),
                               ("Processing", estimate.processing_cost), ("Testing", estimate.testing_cost), ("Other", estimate.other_cost)]:
                st.write(f"**{label}:** ₹{val:,.2f}")
            st.metric("Total delivered cost", f"₹{estimate.total_delivered_cost:,.2f}", border=True)
            st.metric("Delivered cost per tonne", f"₹{estimate.delivered_cost_per_tonne:,.2f}", border=True)
            st.write(f"Supplier gross revenue: ₹{estimate.supplier_gross_revenue:,.2f} · estimated net after entered supplier costs: ₹{estimate.supplier_estimated_net_return:,.2f}")
            if estimate.potential_savings is not None:
                st.write(f"Difference vs entered alternative: ₹{estimate.potential_savings:,.2f} (positive means lower cost than baseline).")
            st.caption("Assumptions: listing price is the material price; listed transport and handling values are used as quoted; supplier cost responsibility is explicitly entered; no distance, route or rate was inferred.")
        except ValueError as exc:
            st.error(str(exc))


def _processing_page(session, user):
    st.title("Processing cost analysis")
    if user.role not in {"Supplier", "Administrator"}:
        st.info("Supplier or administrator access is required.")
        return
    batches = session.scalars(select(AshBatch).order_by(AshBatch.batch_id)).all()
    if user.role == "Supplier":
        batch_pks = {x.batch_pk for x in session.scalars(select(MarketplaceListing).where(MarketplaceListing.supplier_id == user.id)).all()}
        batches = [b for b in batches if b.id in batch_pks]
    if not batches:
        st.info("No listed batches are available for processing analysis.")
        return
    bmap = {f"{b.batch_id} · {b.ash_type} · {b.quantity_tonnes:g} t": b for b in batches}
    batch = bmap[st.selectbox("Ash batch", bmap)]
    evals = session.scalars(select(QualityEvaluation).where(QualityEvaluation.batch_pk == batch.id)).all()
    emap = {"No evaluation selected": None} | {f"Evaluation #{e.id} · {e.status} · {e.evaluated_at}": e.id for e in evals}
    evlabel = st.selectbox("Current Step 4 evaluation (optional context)", emap)
    with st.form("processing_estimate", border=True):
        input_qty = st.number_input("Quantity to process (tonnes)", min_value=0.01, max_value=float(batch.quantity_tonnes), value=float(batch.quantity_tonnes))
        current_price = st.number_input("Current unprocessed selling price (₹/t)", min_value=0.0, value=0.0)
        cost = st.number_input("Processing cost (₹/input tonne)", min_value=0.0, value=0.0)
        output = st.number_input("Expected usable output (tonnes)", min_value=0.01, max_value=float(batch.quantity_tonnes), value=float(batch.quantity_tonnes))
        testing = st.number_input("Additional testing cost (₹)", min_value=0.0, value=0.0)
        sale_price = st.number_input("Estimated post-processing selling price (₹/output tonne)", min_value=0.0, value=0.0)
        submitted = st.form_submit_button("Calculate processing economics", type="primary")
    if submitted:
        try:
            row = save_processing_estimate(session, created_by_user_id=user.id, batch_pk=batch.id,
                input_quantity_tonnes=input_qty, current_unprocessed_price_per_tonne=current_price,
                processing_cost_per_tonne=cost, expected_usable_output_tonnes=output,
                additional_testing_cost=testing, estimated_post_processing_price_per_tonne=sale_price,
                quality_evaluation_id=emap[evlabel])
            cols = st.columns(4)
            cols[0].metric("Current gross revenue", f"₹{row.current_gross_revenue:,.2f}", border=True)
            cols[1].metric("Projected revenue", f"₹{row.projected_revenue:,.2f}", border=True)
            cols[2].metric("Projected net return", f"₹{row.projected_net_return:,.2f}", border=True)
            cols[3].metric("Net uplift", f"₹{row.net_uplift_vs_unprocessed:,.2f}", border=True)
            st.warning("Retesting required. Processing does not imply improved quality or suitability. Take a fresh sample, obtain verified laboratory results, and complete a new Step 4 evaluation before representing processed ash as suitable.")
        except ValueError as exc:
            st.error(str(exc))


def _dashboard(session, user):
    st.title("Economic viability dashboard")
    quotes = session.scalars(select(TransportQuotation).where(TransportQuotation.status == "Available")).all()
    estimates = session.scalars(select(CostEstimate).order_by(CostEstimate.created_at.desc())).all()
    if user.role == "Buyer":
        quotes = [q for q in quotes if q.buyer_id == user.id]
        estimates = [e for e in estimates if e.buyer_id == user.id]
    elif user.role == "Supplier":
        quotes = [q for q in quotes if q.supplier_id == user.id]
        estimates = [e for e in estimates if e.supplier_id == user.id]
    elif user.role == "Transporter":
        quotes = [q for q in quotes if q.quoted_by_user_id == user.id]
        estimates = []
    table = [{"Transporter": q.transporter.user.company_name if q.transporter else q.quoted_by.company_name,
        "Buyer": session.get(MarketplaceUser, q.buyer_id).company_name,
        "Distance (km)": q.distance_km, "Trips": q.number_of_trips,
        "Capacity (t)": q.vehicle_capacity_tonnes, "Rate (₹/trip)": q.cost_per_trip,
        "Rate (₹/km)": q.cost_per_km} for q in quotes]
    # Display saved delivered-cost estimates only; quotes alone do not provide the material price.
    st.metric("Available transport quotations", len(quotes), border=True)
    if estimates:
        st.metric("Lowest saved delivered cost", f"₹{min(e.delivered_cost_per_tonne for e in estimates):,.2f}/t", border=True)
        st.metric("Average transport cost", f"₹{sum(e.transport_cost / e.quantity_tonnes for e in estimates)/len(estimates):,.2f}/t", border=True)
        totals = st.columns(4)
        totals[0].metric("Material cost total", f"₹{sum(e.material_cost for e in estimates):,.2f}", border=True)
        totals[1].metric("Transport cost total", f"₹{sum(e.transport_cost for e in estimates):,.2f}", border=True)
        totals[2].metric("Handling cost total", f"₹{sum(e.loading_cost + e.unloading_cost for e in estimates):,.2f}", border=True)
        totals[3].metric("Processing cost total", f"₹{sum(e.processing_cost for e in estimates):,.2f}", border=True)
        df = pd.DataFrame([{"Buyer": str(e.buyer_id), "Transporter": (e.transport_quotation.transporter.user.company_name if e.transport_quotation and e.transport_quotation.transporter else "Manual / supplier quote"), "Material": e.material_cost, "Transport": e.transport_cost, "Handling": e.loading_cost + e.unloading_cost, "Processing": e.processing_cost, "Delivered ₹/t": e.delivered_cost_per_tonne} for e in estimates])
        st.subheader("Saved cost estimates")
        st.dataframe(df, hide_index=True, width="stretch", alt="Saved delivered cost estimates by buyer and transporter")
        st.plotly_chart(px.bar(df, x="Buyer", y="Delivered ₹/t", color="Transporter", barmode="group", title="Delivered cost by buyer and transporter"), width="stretch", theme="streamlit", alt="Estimated delivered cost per tonne compared across buyers and transporters")
        st.plotly_chart(px.bar(df, x="Transporter", y="Transport", color="Buyer", barmode="group", title="Transport cost comparison"), width="stretch", theme="streamlit", alt="Estimated transport cost compared across transporters and buyers")
    else:
        st.info("No saved delivered-cost estimates in your account scope yet. A transport quote alone cannot establish delivered cost without a material price.")
    if table:
        st.subheader("Available transport quotations")
        st.dataframe(pd.DataFrame(table), hide_index=True, width="stretch", alt="Available transport quotations, capacity and route details")


def _report(session, user):
    st.title("Detailed cost report")
    estimates = session.scalars(select(CostEstimate).order_by(CostEstimate.created_at.desc())).all()
    processing = session.scalars(select(ProcessingCostEstimate).order_by(ProcessingCostEstimate.created_at.desc())).all()
    if user.role == "Buyer":
        estimates = [e for e in estimates if e.buyer_id == user.id]
        processing = []
    elif user.role == "Supplier":
        estimates = [e for e in estimates if e.supplier_id == user.id]
        processing = [p for p in processing if p.created_by_user_id == user.id]
    elif user.role == "Transporter":
        estimates, processing = [], []
    if estimates:
        data = [{"Estimate": e.id, "Buyer": session.get(MarketplaceUser, e.buyer_id).company_name, "Supplier": session.get(MarketplaceUser, e.supplier_id).company_name, "Batch": e.batch.batch_id,
            "Quantity (t)": e.quantity_tonnes, "Material": e.material_cost, "Transport": e.transport_cost,
            "Loading": e.loading_cost, "Unloading": e.unloading_cost, "Processing": e.processing_cost,
            "Testing": e.testing_cost, "Other": e.other_cost, "Delivered total": e.total_delivered_cost,
            "Delivered / t": e.delivered_cost_per_tonne, "Supplier gross": e.supplier_gross_revenue,
            "Supplier net": e.supplier_estimated_net_return, "Savings vs entered baseline": e.potential_savings,
            "Assumptions": e.assumptions_json} for e in estimates]
        df = pd.DataFrame(data)
        st.dataframe(df.drop(columns=["Assumptions"]), hide_index=True, width="stretch", alt="Saved delivered cost analysis records")
        st.download_button("Download delivered cost report CSV", df.to_csv(index=False).encode("utf-8-sig"), "ashloop_cost_report.csv", "text/csv")
        selected = st.selectbox("Inspect estimate assumptions", [e.id for e in estimates])
        st.json(json.loads(next(e.assumptions_json for e in estimates if e.id == selected)))
    else:
        st.info("No delivered cost estimates are available in your account scope.")
    if processing:
        st.subheader("Processing cost estimates")
        pdf = pd.DataFrame([{"Estimate": p.id, "Batch": p.batch.batch_id, "Input (t)": p.input_quantity_tonnes,
            "Usable output (t)": p.expected_usable_output_tonnes, "Processing total": p.total_processing_cost,
            "Current gross": p.current_gross_revenue, "Projected net": p.projected_net_return,
            "Net uplift": p.net_uplift_vs_unprocessed, "Quality status": p.retesting_status} for p in processing])
        st.dataframe(pdf, hide_index=True, width="stretch", alt="Saved ash processing cost and yield estimates")
        st.download_button("Download processing report CSV", pdf.to_csv(index=False).encode("utf-8-sig"), "ashloop_processing_report.csv", "text/csv")
        st.warning("All processed material remains subject to retesting and a new verified Step 4 quality evaluation.")


with SessionLocal() as db:
    user = _user(db)
    if not user:
        _login_needed()
    elif PAGE == "Transporter management":
        _transporter_page(db, user)
    elif PAGE == "Add transport quotation":
        _quotation_page(db, user)
    elif PAGE == "Cost calculator":
        _cost_page(db, user)
    elif PAGE == "Transport comparison":
        _cost_page(db, user, compare=True)
    elif PAGE == "Processing cost analysis":
        _processing_page(db, user)
    elif PAGE == "Detailed cost report":
        _report(db, user)
    else:
        _dashboard(db, user)
