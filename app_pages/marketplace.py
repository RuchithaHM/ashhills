"""Role-aware Step 5 marketplace views; business rules live in marketplace.py."""
from datetime import date
import os

import pandas as pd
import streamlit as st
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from database.connection import SessionLocal
from database.marketplace_models import (
    BuyerEnquiry, BuyerRequirement, EnquiryResponse, MarketplaceListing,
    MarketplaceNotification, MarketplacePlant, MarketplaceUser, PurchaseOrder,
)
from database.models import ApplicationSpecification, AshBatch, LaboratoryResult, QualityEvaluation
from marketplace import (
    add_plant, add_requirement, authenticate, available_listing_quantity, create_purchase_order, find_matches,
    marketplace_counts, publish_listing, register_user, respond_to_enquiry,
    send_enquiry, set_enquiry_status, set_requirement_status, update_order_status,
    update_requirement, withdraw_listing,
)
from ui_helpers import render_quality_passport


def show_error(title, error):
    st.error(f"{title}: {error}")


def current_user():
    user_id = st.session_state.get("market_user_id")
    if not user_id:
        return None
    with SessionLocal() as session:
        return session.get(MarketplaceUser, user_id)


def login_panel():
    st.subheader("Sign in or create an account")
    login_tab, register_tab = st.tabs(["Sign in", "Register"])
    with login_tab:
        with st.form("market_login", border=True):
            email = st.text_input("Email", key="market_login_email")
            password = st.text_input("Password", type="password", key="market_login_password")
            submitted = st.form_submit_button("Sign in", type="primary")
        if submitted:
            with SessionLocal() as session:
                user = authenticate(session, email, password)
            if user:
                st.session_state.market_user_id = user.id
                st.rerun()
            st.error("Email or password is incorrect.")
    with register_tab:
        with st.form("market_register", border=True):
            roles = ["Buyer", "Supplier", "Transporter"]
            if os.environ.get("ASHLOOP_ADMIN_BOOTSTRAP_TOKEN"):
                roles.append("Administrator")
            role = st.selectbox("Account type", roles)
            company = st.text_input("Company name", max_chars=200)
            email = st.text_input("Business email", key="market_register_email")
            password = st.text_input("Password (12 characters minimum)", type="password", key="market_register_password")
            admin_token = st.text_input("Administrator bootstrap token", type="password") if role == "Administrator" else ""
            industry = st.text_input("Industry type")
            contact = st.text_input("Contact person")
            location = st.text_input("Company location")
            contacts = st.text_input("Contact details")
            description = st.text_area("Business description")
            submitted = st.form_submit_button("Create account", type="primary")
        if submitted:
            try:
                with SessionLocal() as session:
                    user = register_user(session, email=email, password=password, role=role,
                        company_name=company, industry_type=industry, contact_person=contact,
                        location=location, contact_details=contacts, business_description=description,
                        admin_bootstrap_token=admin_token)
                st.session_state.market_user_id = user.id
                st.success("Account created. Add your plants or requirements to continue.")
                st.rerun()
            except (ValueError, SQLAlchemyError) as exc:
                show_error("Account could not be created", exc)


def passport(batch_id):
    with st.expander(f"Quality passport · {batch_id}"):
        render_quality_passport(batch_id)


def show_listing(row, user):
    listing, batch, plant, supplier = row["listing"], row["batch"], row["plant"], row["supplier"]
    verified = row.get("quality_ok", False)
    with st.container(border=True):
        st.subheader(f"{batch.ash_type} · {batch.batch_id}")
        st.write(f"Supplier: {supplier.company_name} · Plant: {plant.name} · Location: {plant.location or supplier.location or 'Not provided'}")
        st.write(f"Available: {row['available']:,.3f} tonnes · Minimum: {listing.minimum_order_tonnes:g} tonnes · ₹{listing.price_per_tonne:,.2f}/tonne")
        st.badge("Potential fit" if row.get("eligible") else "Review requirements", icon=":material/verified:" if row.get("eligible") else ":material/pending:", color="green" if row.get("eligible") else "orange")
        st.badge("Suitability verified" if verified else "Suitability not verified", icon=":material/check_circle:" if verified else ":material/info:", color="green" if verified else "orange")
        applications = row.get("potential_applications", [])
        st.write("Potential applications: " + (", ".join(applications) if applications else "No recorded suitable application evaluation"))
        st.write(f"Quality passport: {'Verified for buyer specification' if verified else 'Not verified as suitable'} · Available from {listing.availability_date.isoformat()}")
        if listing.delivery_conditions:
            st.caption(f"Delivery conditions: {listing.delivery_conditions}")
        passport(batch.batch_id)
        if user and user.role == "Buyer" and row["available"] > 0:
            with st.form(f"enquiry_{listing.id}", border=True):
                qty = st.number_input("Requested tonnes", min_value=float(listing.minimum_order_tonnes), max_value=float(row["available"]), value=float(min(listing.minimum_order_tonnes, row["available"])), key=f"enq_qty_{listing.id}")
                offered = st.number_input("Proposed price per tonne (0 uses no offer)", min_value=0.0, value=0.0, key=f"enq_price_{listing.id}")
                message = st.text_area("Message to supplier", key=f"enq_message_{listing.id}")
                submitted = st.form_submit_button("Send enquiry")
            if submitted:
                try:
                    with SessionLocal() as session:
                        send_enquiry(session, buyer_id=user.id, listing_id=listing.id, quantity=qty, proposed_price=offered or None, message=message)
                    st.success("Enquiry sent. No order has been placed.")
                except (ValueError, SQLAlchemyError) as exc:
                    show_error("Enquiry could not be sent", exc)


route_by_title = {
    "Marketplace home": "marketplace", "Supplier dashboard": "supplier-dashboard",
    "Create ash listing": "create-listing", "Buyer dashboard": "buyer-dashboard",
    "Submit buyer requirement": "submit-requirement", "Browse ash listings": "browse-listings",
    "Smart matching results": "smart-matching", "Enquiries and negotiation": "enquiries",
    "Purchase orders": "purchase-orders", "Notifications": "notifications",
    "Administrator dashboard": "admin-marketplace", "Transporter portal": "transporter-portal",
}
route = route_by_title.get(st.session_state.get("ashloop_active_page_title"), "marketplace")
titles = {
    "marketplace": "Marketplace home", "supplier-dashboard": "Supplier dashboard",
    "create-listing": "Create ash listing", "buyer-dashboard": "Buyer dashboard",
    "submit-requirement": "Submit buyer requirement", "browse-listings": "Browse ash listings",
    "smart-matching": "Smart matching results", "enquiries": "Enquiries and negotiation",
    "purchase-orders": "Purchase orders", "notifications": "Notifications",
    "admin-marketplace": "Administrator dashboard", "transporter-portal": "Transporter portal",
}
st.title(titles.get(route, "Marketplace home"), icon=":material/storefront:")
st.caption("ASHLOOP connects industrial buyers and ash suppliers. Potential matches are informational; orders require explicit acceptance and confirmation.")
user = current_user()
with st.sidebar:
    if user:
        st.write(f"**{user.company_name}** · {user.role}")
        if st.button("Sign out", key="market_signout"):
            st.session_state.pop("market_user_id", None); st.rerun()
    else:
        st.caption("Sign in to access buyer and supplier actions.")

if not user:
    if route == "marketplace":
        story, access = st.columns([1.2, 0.9], gap="large")
        with story.container(border=True, height="stretch"):
            st.caption("CIRCULAR MATERIALS | INDUSTRIAL SUPPLY")
            st.subheader("Make industrial ash a trusted resource.", icon=":material/recycling:")
            st.write("Connect verified batch records, buyer requirements, and supplier offers in one traceable workflow.")
            st.caption("Sign in or create an account to access ASHLOOP workspaces and operational records.")
        with access.container(border=True, height="stretch"):
            login_panel()
    else:
        st.warning("Sign in from Marketplace home to access this page.")
    st.stop()

allowed = {
    "supplier-dashboard": {"Supplier", "Administrator"}, "create-listing": {"Supplier", "Administrator"},
    "buyer-dashboard": {"Buyer", "Administrator"}, "submit-requirement": {"Buyer", "Administrator"},
    "browse-listings": {"Buyer", "Supplier", "Administrator"}, "smart-matching": {"Buyer", "Administrator"},
    "enquiries": {"Buyer", "Supplier", "Administrator"}, "purchase-orders": {"Buyer", "Supplier", "Administrator"},
    "notifications": {"Buyer", "Supplier", "Transporter", "Administrator"},
    "admin-marketplace": {"Administrator"}, "transporter-portal": {"Transporter", "Administrator"},
}
if route in allowed and user.role not in allowed[route]:
    st.error("This page is not available for your account role.")
    st.stop()

if route in {"marketplace", "admin-marketplace"}:
    if route == "marketplace":
        with st.container(border=True):
            st.caption(f"YOUR WORKSPACE · {user.role.upper()}")
            st.subheader(f"Welcome back, {user.company_name}.", icon=":material/waving_hand:")
            st.caption("Your account is active. Use the navigation to continue with role-specific marketplace, quality, transport, and environmental workflows.")
    with SessionLocal() as session:
        c = marketplace_counts(session)
    st.subheader("Marketplace activity")
    with st.grid(4, gap="small"):
        st.metric("Active listings", c["active_listings"], border=True)
        st.metric("Suppliers", c["suppliers"], border=True)
        st.metric("Buyers", c["buyers"], border=True)
        st.metric("Active requirements", c["requirements"], border=True)
        st.metric("Listed quantity", f"{c['listed_quantity']:,.1f} t", border=True)
        st.metric("Available listing quantity", f"{c['available_quantity']:,.1f} t", border=True)
        st.metric("Enquired quantity", f"{c['enquired_quantity']:,.1f} t", border=True)
        st.metric("Undelivered ordered quantity", f"{c['ordered_quantity']:,.1f} t", border=True)
        st.metric("Delivered quantity", f"{c['delivered_quantity']:,.1f} t", border=True)
        st.metric("Potential buyer-supplier matches", c["potential_matches"], border=True)
        st.metric("Open enquiries", c["open_enquiries"], border=True)
        st.metric("Confirmed or later orders", c["confirmed_orders"], border=True)
    st.caption("Proposed matches are not orders. Delivered quantity counts only purchase orders explicitly marked Delivered by the buyer.")
    if not user:
        login_panel()

elif route in {"supplier-dashboard", "create-listing"}:
    with SessionLocal() as session:
        plants = session.scalars(select(MarketplacePlant).where(MarketplacePlant.supplier_id == user.id)).all()
        batches = session.scalars(select(AshBatch).order_by(AshBatch.registered_at.desc())).all()
        plant_names = {p.name.casefold() for p in plants}
        batches = [b for b in batches if b.power_plant.casefold() in plant_names]
        listings = session.scalars(select(MarketplaceListing).where(MarketplaceListing.supplier_id == user.id).order_by(MarketplaceListing.created_at.desc())).all()
    st.subheader("Registered power plants")
    with st.form("add_market_plant", border=True):
        plant_name = st.text_input("Plant name")
        plant_location = st.text_input("Plant location")
        add_plant_submit = st.form_submit_button("Register plant")
    if add_plant_submit:
        try:
            with SessionLocal() as session: add_plant(session, supplier_id=user.id, name=plant_name, location=plant_location)
            st.success("Plant registered."); st.rerun()
        except (ValueError, SQLAlchemyError) as exc: show_error("Plant could not be registered", exc)
    if route == "create-listing":
        if not plants: st.info("Register a plant whose name matches the existing batch record before listing.")
        if not batches: st.info("Register an ash batch in Quality operations before creating a listing.")
        if plants and batches:
            with st.form("publish_market_listing", border=True):
                plant = st.selectbox("Your power plant", plants, format_func=lambda x: x.name)
                batch = st.selectbox("Batch from registered inventory", batches, format_func=lambda x: f"{x.batch_id} · {x.ash_type} · {x.quantity_tonnes:g} tonnes")
                qty = st.number_input("Listing quantity (tonnes)", min_value=0.001, max_value=float(batch.quantity_tonnes), value=min(1.0, float(batch.quantity_tonnes)))
                price = st.number_input("Offered price per tonne", min_value=0.0, value=0.0)
                moq = st.number_input("Minimum order quantity (tonnes)", min_value=0.001, max_value=float(qty), value=min(1.0, float(qty)))
                available_date = st.date_input("Availability date", value=date.today())
                conditions = st.text_area("Delivery conditions")
                publish = st.form_submit_button("Publish listing", type="primary")
            if publish:
                try:
                    with SessionLocal() as session:
                        publish_listing(session, supplier_id=user.id, plant_id=plant.id, batch_pk=batch.id, quantity=qty, price=price, minimum_order=moq, availability_date=available_date, delivery_conditions=conditions)
                    st.success("Listing published. Quality status is checked from current verified laboratory data.")
                except (ValueError, SQLAlchemyError) as exc: show_error("Listing could not be published", exc)
    st.subheader("Your listings")
    if listings:
        for item in listings:
            batch = next((b for b in batches if b.id == item.batch_pk), None)
            st.write(f"{item.id} · {batch.batch_id if batch else 'Batch'} · {item.quantity_tonnes:g} tonnes · ₹{item.price_per_tonne:g}/t · {item.status}")
            if item.status == "Active" and st.button("Withdraw listing", key=f"withdraw_{item.id}"):
                try:
                    with SessionLocal() as session: withdraw_listing(session, listing_id=item.id, supplier_id=user.id)
                    st.success("Listing withdrawn."); st.rerun()
                except (ValueError, SQLAlchemyError) as exc: show_error("Listing could not be withdrawn", exc)
    else: st.info("No marketplace listings yet.")

elif route in {"buyer-dashboard", "submit-requirement"}:
    with SessionLocal() as session:
        requirements = session.scalars(select(BuyerRequirement).where(BuyerRequirement.buyer_id == user.id).order_by(BuyerRequirement.created_at.desc())).all()
        specs = session.scalars(select(ApplicationSpecification).where(ApplicationSpecification.is_active.is_(True))).all()
    if route == "submit-requirement":
        with st.form("buyer_requirement", border=True):
            ash_type = st.text_input("Ash type")
            application = st.text_input("Intended application")
            qty = st.number_input("Required quantity (tonnes)", min_value=0.001, value=1.0)
            location = st.text_input("Delivery location")
            quality_json = st.text_area("Mandatory quality limits as JSON", value='{}', help='Example: {"Fineness":{"unit":"%","min":70},"Loss on Ignition":{"unit":"%","max":5}}')
            spec = st.selectbox("Configured application specification", [None] + specs, format_func=lambda x: "No linked specification" if x is None else f"{x.application_name} · {x.specification_name}")
            budget = st.number_input("Maximum acceptable delivered cost per tonne (0 = no limit)", min_value=0.0, value=0.0)
            delivery = st.date_input("Required delivery date", value=date.today())
            frequency = st.selectbox("Purchase frequency", ["One-time", "Weekly", "Monthly", "Quarterly", "Other"])
            submitted = st.form_submit_button("Submit requirement", type="primary")
        if submitted:
            try:
                import json
                custom_quality = json.loads(quality_json or "{}")
                if not isinstance(custom_quality, dict): raise ValueError("Quality limits must be a JSON object.")
                with SessionLocal() as session: add_requirement(session,buyer_id=user.id,ash_type=ash_type,application=application,quantity=qty,delivery_location=location,quality_parameters=custom_quality,specification_id=spec.id if spec else None,max_delivered_cost=budget or None,delivery_date=delivery,purchase_frequency=frequency)
                st.success("Requirement saved. Quality matching requires verified results for every mandatory limit.")
            except (ValueError, SQLAlchemyError) as exc: show_error("Requirement could not be saved", exc)
    st.subheader("Your requirements")
    for req in requirements:
        st.write(f"#{req.id} · {req.ash_type} for {req.application} · {req.required_quantity:g} tonnes · {req.status}")
        with st.expander(f"Edit requirement #{req.id}"):
            try:
                saved_quality = __import__("json").dumps(__import__("json").loads(req.quality_parameters_json or "{}"), indent=2)
            except (ValueError, TypeError):
                saved_quality = "{}"
            edit_spec = next((x for x in specs if x.id == req.specification_id), None)
            with st.form(f"edit_requirement_{req.id}", border=True):
                edit_type = st.text_input("Ash type", value=req.ash_type, key=f"edit_type_{req.id}")
                edit_application = st.text_input("Intended application", value=req.application, key=f"edit_app_{req.id}")
                edit_quantity = st.number_input("Required quantity (tonnes)", min_value=0.001, value=float(req.required_quantity), key=f"edit_qty_{req.id}")
                edit_location = st.text_input("Delivery location", value=req.delivery_location, key=f"edit_loc_{req.id}")
                edit_quality = st.text_area("Mandatory quality limits as JSON", value=saved_quality, key=f"edit_quality_{req.id}")
                edit_spec = st.selectbox("Configured application specification", [None] + specs, index=(1 + specs.index(edit_spec) if edit_spec in specs else 0), format_func=lambda x: "No linked specification" if x is None else f"{x.application_name} · {x.specification_name}", key=f"edit_spec_{req.id}")
                edit_budget = st.number_input("Maximum delivered cost per tonne (0 = no limit)", min_value=0.0, value=float(req.max_delivered_cost or 0), key=f"edit_budget_{req.id}")
                edit_date = st.date_input("Required delivery date", value=req.delivery_date or date.today(), key=f"edit_date_{req.id}")
                edit_frequency = st.selectbox("Purchase frequency", ["One-time", "Weekly", "Monthly", "Quarterly", "Other"], index=( ["One-time", "Weekly", "Monthly", "Quarterly", "Other"].index(req.purchase_frequency) if req.purchase_frequency in ["One-time", "Weekly", "Monthly", "Quarterly", "Other"] else 0), key=f"edit_frequency_{req.id}")
                edit_submit = st.form_submit_button("Save requirement changes")
            if edit_submit:
                try:
                    import json
                    limits = json.loads(edit_quality or "{}")
                    with SessionLocal() as session:
                        update_requirement(session, requirement_id=req.id, buyer_id=user.id, ash_type=edit_type, application=edit_application, quantity=edit_quantity, delivery_location=edit_location, quality_parameters=limits, specification_id=edit_spec.id if edit_spec else None, max_delivered_cost=edit_budget or None, delivery_date=edit_date, purchase_frequency=edit_frequency)
                    st.success("Requirement updated."); st.rerun()
                except (ValueError, SQLAlchemyError) as exc: show_error("Requirement could not be updated", exc)
        a, b, c = st.columns(3)
        a.write(f"Open Smart matching results to compare listings for requirement #{req.id}.")
        if b.button("Pause / resume", key=f"req_pause_{req.id}"):
            with SessionLocal() as session: set_requirement_status(session, requirement_id=req.id, buyer_id=user.id, status="Paused" if req.status == "Active" else "Active")
            st.rerun()
        if c.button("Withdraw", key=f"req_withdraw_{req.id}"):
            with SessionLocal() as session: set_requirement_status(session, requirement_id=req.id, buyer_id=user.id, status="Withdrawn")
            st.rerun()

elif route == "browse-listings":
    buyer_requirements = []
    if user.role == "Buyer":
        with SessionLocal() as session:
            buyer_requirements = session.scalars(select(BuyerRequirement).where(BuyerRequirement.buyer_id == user.id, BuyerRequirement.status == "Active")).all()
    quality_requirement = st.selectbox("Check quality against requirement", [None] + buyer_requirements,
        format_func=lambda x: "No requirement selected" if x is None else f"#{x.id} · {x.ash_type} for {x.application}",
        key="browse_quality_requirement") if user.role == "Buyer" else None
    with SessionLocal() as session:
        listings = session.scalars(select(MarketplaceListing).where(MarketplaceListing.status=="Active")).all()
        checked = find_matches(session, quality_requirement.id) if quality_requirement else []
        checked_by_listing = {x["listing"].id: x for x in checked}
        raw=[]
        for listing in listings:
            batch=session.get(AshBatch,listing.batch_pk); plant=session.get(MarketplacePlant,listing.plant_id); supplier=session.get(MarketplaceUser,listing.supplier_id)
            if batch and plant and supplier:
                item = checked_by_listing.get(listing.id)
                applications=sorted({ev.application_name_snapshot for ev in batch.evaluations if ev.status=="Suitable for specified application"})
                row = {"listing":listing,"batch":batch,"plant":plant,"supplier":supplier,"available":available_listing_quantity(session, listing.id),"quality_ok":bool(item and item["quality_ok"]),"quality_explanation":item["quality_explanation"] if item else "Select a buyer requirement to evaluate quality.","quality_failures":item["quality_failures"] if item else [],"potential_applications":applications}
                raw.append(row)
    all_types=sorted({x["batch"].ash_type for x in raw})
    apps=sorted({ev.application_name_snapshot for x in raw for ev in x["batch"].evaluations})
    max_qty=max([x["available"] for x in raw],default=1.0)
    max_price=max([x["listing"].price_per_tonne for x in raw],default=1.0)
    f1,f2=st.columns(2)
    type_filter=f1.multiselect("Ash type",all_types)
    loc_filter=f2.text_input("Supplier or plant location contains")
    f3,f4=st.columns(2)
    application_filter=f3.multiselect("Application",apps)
    verification_options=["All listings"]
    if user.role=="Buyer" and quality_requirement:
        verification_options += ["Suitable for selected requirement","Fails or unverified"]
    verification=f4.selectbox("Quality verification status",verification_options)
    f5,f6=st.columns(2)
    quantity_range=f5.slider("Available quantity range (tonnes)",min_value=0.0,max_value=float(max(1.0,max_qty)),value=(0.0,float(max(1.0,max_qty))) if max_qty>0 else (0.0,1.0))
    price_range=f6.slider("Price range per tonne",min_value=0.0,max_value=float(max(1.0,max_price)),value=(0.0,float(max(1.0,max_price))) if max_price>0 else (0.0,1.0))
    for item in raw:
        if type_filter and item["batch"].ash_type not in type_filter: continue
        if loc_filter and loc_filter.casefold() not in (item["plant"].location+item["supplier"].location).casefold(): continue
        if application_filter and not any(app in application_filter for app in [ev.application_name_snapshot for ev in item["batch"].evaluations]): continue
        if not quantity_range[0] <= item["available"] <= quantity_range[1]: continue
        if not price_range[0] <= item["listing"].price_per_tonne <= price_range[1]: continue
        if verification == "Suitable for selected requirement" and not item["quality_ok"]: continue
        if verification == "Fails or unverified" and item["quality_ok"]: continue
        show_listing(item,user)

elif route == "smart-matching":
    with SessionLocal() as session:
        requirements=session.scalars(select(BuyerRequirement).where(BuyerRequirement.buyer_id==user.id,BuyerRequirement.status=="Active")).all()
    if requirements:
        req=st.selectbox("Buyer requirement",requirements,format_func=lambda x:f"#{x.id} · {x.ash_type} for {x.application} · {x.required_quantity:g} t",key="smart_match_req")
        with SessionLocal() as session: results=find_matches(session,req.id)
        if not req.specification_id: st.warning("No configured quality specification is linked. No listing can be recommended as suitable.")
        for row in results:
            with st.container(border=True):
                st.subheader(f"{'Potential match' if row['eligible'] else 'Does not meet all match conditions'} · {row['batch'].batch_id}")
                st.write(f"Supplier: {row['supplier'].company_name} · Plant: {row['plant'].name} · {row['batch'].ash_type}")
                st.write(f"Available {row['available']:g} t; requested {req.required_quantity:g} t; quantity shortfall {row['shortfall']:g} t.")
                st.write(f"Price: ₹{row['listing'].price_per_tonne:g}/t; difference to budget: {row['price_difference']}")
                st.write(f"Type: {'pass' if row['type_ok'] else 'fail'} · Application: {'pass' if row['application_ok'] else 'fail'} · Quality: {'pass' if row['quality_ok'] else 'fail'} · Price: {'within budget' if row['price_ok'] else 'over budget'} · Location: {'match' if row['location_ok'] else 'not confirmed'} · Availability: {'pass' if row['availability_ok'] else 'late'}")
                st.caption(row['quality_explanation'])
                if row['quality_failures']: st.warning("Quality requirements: " + "; ".join(row['quality_failures']))
                if not row['location_ok']: st.info("Delivery location is missing from supplier location and delivery conditions.")
                if not row['availability_ok']: st.info("Listing availability is after the requested delivery date.")
                st.caption(row['warning'])
                passport(row['batch'].batch_id)
                if row['eligible']: show_listing(row,user)
    else: st.info("Submit an active buyer requirement to view matches.")

elif route == "enquiries":
    with SessionLocal() as session:
        query=select(BuyerEnquiry).where(BuyerEnquiry.buyer_id==user.id if user.role=="Buyer" else BuyerEnquiry.supplier_id==user.id).order_by(BuyerEnquiry.created_at.desc())
        enquiries=session.scalars(query).all()
    for enquiry in enquiries:
        with st.container(border=True):
            st.subheader(f"Enquiry #{enquiry.id} · {enquiry.status}")
            st.write(f"Requested {enquiry.requested_quantity:g} tonnes · Proposed price {enquiry.proposed_price}")
            st.write(enquiry.message)
            with SessionLocal() as session: responses=session.scalars(select(EnquiryResponse).where(EnquiryResponse.enquiry_id==enquiry.id).order_by(EnquiryResponse.created_at.desc())).all()
            for response in responses:
                st.write(f"Supplier quote: {response.available_quantity:g} t at ₹{response.quoted_price:g}/t · {response.delivery_conditions} · {response.remarks}")
            if user.role=="Supplier" and enquiry.status in {"New","Viewed","Responded","Negotiation"}:
                if enquiry.status == "New" and st.button("Mark as viewed", key=f"view_enquiry_{enquiry.id}"):
                    with SessionLocal() as session: set_enquiry_status(session,enquiry_id=enquiry.id,user_id=user.id,status="Viewed")
                    st.rerun()
                with st.form(f"respond_{enquiry.id}", border=True):
                    qty=st.number_input("Quoted available quantity",min_value=0.001,value=float(enquiry.requested_quantity),key=f"resp_qty_{enquiry.id}")
                    price=st.number_input("Quoted price per tonne",min_value=0.0,value=0.0,key=f"resp_price_{enquiry.id}")
                    cond=st.text_input("Delivery conditions",key=f"resp_cond_{enquiry.id}")
                    dispatch=st.date_input("Expected dispatch date",value=date.today(),key=f"resp_dispatch_{enquiry.id}")
                    remarks=st.text_area("Additional remarks",key=f"resp_rem_{enquiry.id}")
                    send=st.form_submit_button("Send response")
                if send:
                    try:
                        with SessionLocal() as session: respond_to_enquiry(session,enquiry_id=enquiry.id,supplier_id=user.id,available_quantity=qty,quoted_price=price,delivery_conditions=cond,expected_dispatch_date=dispatch,remarks=remarks)
                        st.success("Response sent."); st.rerun()
                    except (ValueError,SQLAlchemyError) as exc: show_error("Response could not be saved",exc)
            if user.role=="Buyer" and enquiry.status in {"New","Viewed","Responded","Negotiation"}:
                a,b=st.columns(2)
                if enquiry.status == "Responded" and a.button("Continue negotiation",key=f"negotiate_{enquiry.id}"):
                    with SessionLocal() as session: set_enquiry_status(session,enquiry_id=enquiry.id,user_id=user.id,status="Negotiation")
                    st.rerun()
                if a.button("Accept enquiry",key=f"accept_{enquiry.id}"):
                    with SessionLocal() as session: set_enquiry_status(session,enquiry_id=enquiry.id,user_id=user.id,status="Accepted")
                    st.success("Accepted; create the purchase order when ready."); st.rerun()
                if b.button("Reject enquiry",key=f"reject_{enquiry.id}"):
                    with SessionLocal() as session: set_enquiry_status(session,enquiry_id=enquiry.id,user_id=user.id,status="Rejected")
                    st.rerun()

elif route == "purchase-orders":
    with SessionLocal() as session:
        enquiries=session.scalars(select(BuyerEnquiry).where(BuyerEnquiry.buyer_id==user.id,BuyerEnquiry.status=="Accepted")).all() if user.role=="Buyer" else []
        orders=session.scalars(select(PurchaseOrder).where(PurchaseOrder.buyer_id==user.id if user.role=="Buyer" else PurchaseOrder.supplier_id==user.id).order_by(PurchaseOrder.created_at.desc())).all()
    if enquiries:
        st.subheader("Create purchase order from accepted enquiry")
        choice=st.selectbox("Accepted enquiry",enquiries,format_func=lambda x:f"#{x.id} · {x.requested_quantity:g} tonnes",key="po_enquiry")
        delivery=st.text_input("Delivery location",key="po_delivery_location")
        expected=st.date_input("Expected delivery date",value=date.today(),key="po_expected_date")
        if st.button("Generate purchase order",type="primary"):
            try:
                with SessionLocal() as session: order=create_purchase_order(session,enquiry_id=choice.id,buyer_id=user.id,delivery_location=delivery,expected_delivery_date=expected)
                st.success(f"Purchase order #{order.id} created as Pending confirmation."); st.rerun()
            except (ValueError,SQLAlchemyError) as exc: show_error("Purchase order could not be created",exc)
    for order in orders:
        with st.container(border=True):
            st.subheader(f"Purchase order #{order.id} · {order.status}")
            st.write(f"{order.agreed_quantity:g} tonnes × ₹{order.agreed_price:g}/tonne · Material total ₹{order.total_material_cost:,.2f} · Delivery: {order.delivery_location}")
            options={"Pending confirmation":["Confirmed","Cancelled"],"Confirmed":["Processing","Cancelled"],"Processing":["Dispatched","Cancelled"],"Dispatched":["Delivered"],"Delivered":[],"Cancelled":[]}[order.status]
            permitted=[x for x in options if (x=="Delivered" and user.role=="Buyer") or (x!="Delivered" and user.role=="Supplier")]
            if permitted:
                target=st.selectbox("Next status",permitted,key=f"order_status_{order.id}")
                if st.button("Update order status",key=f"update_order_{order.id}"):
                    try:
                        with SessionLocal() as session: update_order_status(session,order_id=order.id,user_id=user.id,status=target)
                        st.success("Order status updated."); st.rerun()
                    except (ValueError,SQLAlchemyError) as exc: show_error("Order status could not be updated",exc)

elif route == "notifications":
    with SessionLocal() as session: notices=session.scalars(select(MarketplaceNotification).where(MarketplaceNotification.user_id==user.id).order_by(MarketplaceNotification.created_at.desc())).all()
    if notices:
        st.dataframe(pd.DataFrame([{"Event":n.event_type,"Message":n.message,"Read":bool(n.read_at),"Date":n.created_at.isoformat(timespec="minutes")} for n in notices]),hide_index=True,alt="Your marketplace notifications")
    else: st.info("No notifications yet.")

elif route == "transporter-portal":
    st.info("Transporter profiles are supported for registration. Load assignment and delivery integrations are planned for a later step.")
