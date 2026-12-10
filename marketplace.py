"""Validated marketplace services. UI code should call these functions only."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import os
import re
import uuid
from datetime import date, datetime
from types import SimpleNamespace

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from database.marketplace_models import (
    BuyerEnquiry, BuyerRequirement, EnquiryResponse, MarketplaceListing,
    MarketplaceNotification, MarketplacePlant, MarketplaceUser, PurchaseOrder,
    OrderFulfillmentEvent,
)
from database.models import (
    ApplicationSpecification, AshBatch, AshSample, BatchHistory, LaboratoryResult,
)
from database.operations import get_results_for_batch
from quality_evaluation import evaluate_quality

ROLES = {"Administrator", "Supplier", "Buyer", "Transporter"}
ENQUIRY_STATUSES = {"New", "Viewed", "Responded", "Negotiation", "Accepted", "Rejected", "Withdrawn"}
ORDER_STATUSES = {"Pending confirmation", "Confirmed", "Processing", "Dispatched", "Delivered", "Cancelled"}


def _text(value, label, limit=500):
    value = str(value or "").strip()
    if not value or len(value) > limit:
        raise ValueError(f"{label} is required and must be {limit} characters or fewer.")
    return value


def _positive(value, label, zero=False):
    try:
        value = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a number.") from exc
    if not math.isfinite(value) or (value < 0 if zero else value <= 0):
        raise ValueError(f"{label} must be a finite {'non-negative' if zero else 'positive'} number.")
    return value


def _validate_quality_parameters(parameters):
    if not isinstance(parameters, dict):
        raise ValueError("Quality parameters must be a JSON object.")
    normalized = {}
    for raw_name, raw_limits in parameters.items():
        name = _text(raw_name, "Quality parameter", 200)
        if not isinstance(raw_limits, dict):
            raise ValueError(f"Limits for {name} must be an object with unit and min/max values.")
        unit = _text(raw_limits.get("unit"), f"Unit for {name}", 80)
        minimum, maximum = raw_limits.get("min"), raw_limits.get("max")
        if minimum is None and maximum is None:
            raise ValueError(f"Provide a min or max limit for {name}.")
        if minimum is not None:
            minimum = _positive(minimum, f"Minimum for {name}", zero=True)
        if maximum is not None:
            maximum = _positive(maximum, f"Maximum for {name}", zero=True)
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError(f"Minimum for {name} cannot exceed its maximum.")
        normalized[name] = {"unit": unit, **({"min": minimum} if minimum is not None else {}), **({"max": maximum} if maximum is not None else {})}
    return normalized


def _hash_password(password: str) -> str:
    password = str(password or "")
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")
    salt = os.urandom(16)
    derived = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt$16384$8$1${salt.hex()}${derived.hex()}"


def _verify_password(password, encoded):
    try:
        password = str(password or "")
        scheme, n, r, p, salt, expected = encoded.split("$")
        if scheme != "scrypt":
            return False
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False


def register_user(session: Session, *, email, password, role, company_name,
                  industry_type="", contact_person="", location="", contact_details="",
                  business_description="", admin_bootstrap_token="") -> MarketplaceUser:
    email = _text(email, "Email", 254).casefold()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Enter a valid email address.")
    if role not in {"Supplier", "Buyer", "Transporter", "Administrator"}:
        raise ValueError("Select a supported marketplace role.")
    if role == "Administrator":
        expected = os.environ.get("ASHLOOP_ADMIN_BOOTSTRAP_TOKEN", "")
        if not expected or not hmac.compare_digest(str(admin_bootstrap_token), expected):
            raise ValueError("Administrator registration requires the configured bootstrap token.")
    if session.scalar(select(MarketplaceUser.id).where(MarketplaceUser.email == email)):
        raise ValueError("An account with that email already exists.")
    user = MarketplaceUser(email=email, password_hash=_hash_password(password), role=role,
        company_name=_text(company_name, "Company name", 200),
        industry_type=str(industry_type or "").strip()[:150],
        contact_person=str(contact_person or "").strip()[:200],
        location=str(location or "").strip()[:250], contact_details=str(contact_details or "").strip()[:250],
        business_description=str(business_description or "").strip()[:4000])
    try:
        session.add(user); session.commit(); session.refresh(user)
        return user
    except Exception:
        session.rollback(); raise


def authenticate(session: Session, email, password) -> MarketplaceUser | None:
    user = session.scalar(select(MarketplaceUser).where(MarketplaceUser.email == str(email or "").strip().casefold()))
    return user if user and _verify_password(password or "", user.password_hash) else None


def add_plant(session, *, supplier_id, name, location=""):
    supplier = session.get(MarketplaceUser, supplier_id)
    if not supplier or supplier.role != "Supplier": raise ValueError("A supplier account is required.")
    plant = MarketplacePlant(supplier_id=supplier_id, name=_text(name, "Plant name", 200), location=str(location or "").strip()[:250])
    session.add(plant)
    try: session.commit(); session.refresh(plant); return plant
    except Exception: session.rollback(); raise


def add_requirement(session, *, buyer_id, ash_type, application, quantity, delivery_location,
                    quality_parameters=None, specification_id=None, max_delivered_cost=None,
                    delivery_date=None, purchase_frequency="One-time"):
    buyer = session.get(MarketplaceUser, buyer_id)
    if not buyer or buyer.role != "Buyer": raise ValueError("A buyer account is required.")
    params = _validate_quality_parameters(quality_parameters or {})
    if specification_id and not session.get(ApplicationSpecification, specification_id): raise ValueError("Selected quality specification does not exist.")
    budget = None if max_delivered_cost is None else _positive(max_delivered_cost, "Maximum delivered cost", zero=True)
    if delivery_date is not None and delivery_date < date.today():
        raise ValueError("Required delivery date cannot be in the past.")
    row = BuyerRequirement(buyer_id=buyer_id, ash_type=_text(ash_type, "Ash type", 100), application=_text(application, "Application", 200), required_quantity=_positive(quantity, "Required quantity"), quality_parameters_json=json.dumps(params), specification_id=specification_id, delivery_location=_text(delivery_location, "Delivery location", 250), max_delivered_cost=budget, delivery_date=delivery_date, purchase_frequency=str(purchase_frequency or "One-time")[:100])
    session.add(row)
    try:
        session.flush()
        for match in find_matches(session, row.id):
            if match["eligible"]:
                session.add(MarketplaceNotification(user_id=buyer_id,event_type="New potential buyer match",message=f"Listing #{match['listing'].id} may fit buyer requirement #{row.id}. Confirm its quality passport and delivered terms."))
        session.commit(); session.refresh(row); return row
    except Exception:
        session.rollback(); raise


def set_requirement_status(session, *, requirement_id, buyer_id, status):
    if status not in {"Active", "Paused", "Withdrawn"}: raise ValueError("Invalid requirement status.")
    row = session.get(BuyerRequirement, requirement_id)
    if not row or row.buyer_id != buyer_id: raise ValueError("Requirement is not owned by this buyer.")
    row.status = status; session.commit(); return row


def update_requirement(session, *, requirement_id, buyer_id, ash_type, application,
                       quantity, delivery_location, quality_parameters=None,
                       specification_id=None, max_delivered_cost=None,
                       delivery_date=None, purchase_frequency="One-time"):
    row = session.get(BuyerRequirement, requirement_id)
    if not row or row.buyer_id != buyer_id:
        raise ValueError("Requirement is not owned by this buyer.")
    params = _validate_quality_parameters(quality_parameters or {})
    budget = None if max_delivered_cost is None else _positive(max_delivered_cost, "Maximum delivered cost", zero=True)
    if delivery_date is not None and delivery_date < date.today():
        raise ValueError("Required delivery date cannot be in the past.")
    row.ash_type = _text(ash_type, "Ash type", 100)
    row.application = _text(application, "Application", 200)
    row.required_quantity = _positive(quantity, "Required quantity")
    row.delivery_location = _text(delivery_location, "Delivery location", 250)
    row.quality_parameters_json = json.dumps(params)
    row.specification_id = specification_id
    row.max_delivered_cost = budget
    row.delivery_date = delivery_date
    row.purchase_frequency = str(purchase_frequency or "One-time")[:100]
    try:
        session.commit()
        return row
    except Exception:
        session.rollback()
        raise


def available_listing_quantity(session, listing_id):
    listing = session.get(MarketplaceListing, listing_id)
    if not listing: return 0.0
    reserved = session.scalar(select(func.coalesce(func.sum(PurchaseOrder.agreed_quantity), 0)).where(PurchaseOrder.listing_id == listing_id, PurchaseOrder.status != "Cancelled")) or 0
    return max(0.0, listing.quantity_tonnes - float(reserved))


def publish_listing(session, *, supplier_id, plant_id, batch_pk, quantity, price,
                    minimum_order, availability_date, delivery_conditions=""):
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    supplier = session.get(MarketplaceUser, supplier_id)
    plant = session.get(MarketplacePlant, plant_id)
    batch = session.get(AshBatch, batch_pk)
    if not supplier or supplier.role != "Supplier" or not plant or plant.supplier_id != supplier_id:
        raise ValueError("You may only list a batch from your registered plant.")
    if not batch or batch.power_plant.casefold() != plant.name.casefold():
        raise ValueError("The batch's registered plant does not match your plant record.")
    if batch.supplier_id is not None and batch.supplier_id != supplier_id:
        raise ValueError("This batch belongs to another supplier account.")
    quantity = _positive(quantity, "Listing quantity")
    price = _positive(price, "Price per tonne", zero=True)
    minimum_order = _positive(minimum_order, "Minimum order")
    listed = session.scalar(select(func.coalesce(func.sum(MarketplaceListing.quantity_tonnes), 0)).where(MarketplaceListing.batch_pk == batch_pk, MarketplaceListing.status == "Active")) or 0
    if quantity + float(listed) > batch.quantity_tonnes:
        raise ValueError(f"Only {batch.quantity_tonnes-float(listed):g} tonnes remain unlisted from this batch.")
    if minimum_order > quantity: raise ValueError("Minimum order cannot exceed listing quantity.")
    if availability_date < date.today(): raise ValueError("Availability date cannot be in the past.")
    row = MarketplaceListing(supplier_id=supplier_id, plant_id=plant_id, batch_pk=batch_pk, quantity_tonnes=quantity, price_per_tonne=price, minimum_order_tonnes=minimum_order, availability_date=availability_date, delivery_conditions=str(delivery_conditions or "").strip()[:4000])
    try:
        session.add(row)
        session.flush()
        active_requirements = session.scalars(select(BuyerRequirement).where(BuyerRequirement.status == "Active", func.lower(BuyerRequirement.ash_type) == batch.ash_type.casefold())).all()
        for requirement in active_requirements:
            if any(match["listing"].id == row.id and match["eligible"] for match in find_matches(session, requirement.id)):
                session.add(MarketplaceNotification(user_id=requirement.buyer_id, event_type="New potential buyer match", message=f"A new listing may fit buyer requirement #{requirement.id}. Confirm the quality passport, delivery terms, and price before proceeding."))
        session.commit(); session.refresh(row); return row
    except Exception: session.rollback(); raise


def withdraw_listing(session, *, listing_id, supplier_id):
    row = session.get(MarketplaceListing, listing_id)
    if not row or row.supplier_id != supplier_id: raise ValueError("Listing is not owned by this supplier.")
    if session.scalar(select(PurchaseOrder.id).where(PurchaseOrder.listing_id == listing_id, PurchaseOrder.status != "Cancelled")):
        raise ValueError("A listing with an open purchase order cannot be withdrawn.")
    row.status = "Withdrawn"; session.commit(); return row


def _quality_for(session, listing, requirement):
    batch = session.get(AshBatch, listing.batch_pk)
    if batch.on_hold: return False, "Batch is on quality hold.", ["On hold"]
    spec = session.get(ApplicationSpecification, requirement.specification_id) if requirement.specification_id else None
    if requirement.specification_id and (not spec or not spec.is_active): return False, "Buyer specification is unavailable or inactive.", ["Missing specification"]
    requirements = list(spec.requirements) if spec else []
    try:
        custom = json.loads(requirement.quality_parameters_json or "{}")
    except (TypeError, json.JSONDecodeError):
        custom = {}
    # Buyer-entered limits use {"Parameter": {"unit":"%", "min":0,
    # "max":10}}. Build read-only requirement objects for the existing
    # Step 4 evaluator; no second quality engine is introduced.
    for index, (name, limit) in enumerate(custom.items(), start=1):
        if not isinstance(limit, dict):
            continue
        unit = str(limit.get("unit", "")).strip()
        minimum, maximum = limit.get("min"), limit.get("max")
        if not unit or (minimum is None and maximum is None):
            continue
        if minimum is not None and maximum is not None:
            op = "between"
        elif maximum is not None:
            op, minimum = "max", None
        else:
            op, maximum = "min", None
        requirements.append(SimpleNamespace(id=-(index), parameter_name=str(name), measurement_unit=unit,
            comparison_operator=op, minimum_value=minimum, maximum_value=maximum,
            is_required=True, weight=1.0, required_verification_status="Verified"))
    if not requirements:
        return False, "Buyer has not provided mandatory quality limits; quality fit is unknown.", ["Missing required specifications"]
    results = get_results_for_batch(session, batch.batch_id)
    report = evaluate_quality(requirements=requirements, results=results, on_hold=batch.on_hold, processing_recommended_on_failure=bool(spec and spec.processing_recommended_on_failure))
    failures = [f"{p.parameter_name}: {p.status} ({p.explanation})" for p in report.parameters if p.status != "Passed"]
    return report.status == "Suitable for specified application", report.explanation, failures


def find_matches(session, requirement_id):
    req = session.get(BuyerRequirement, requirement_id)
    if not req: raise ValueError("Requirement not found.")
    listings = session.scalars(select(MarketplaceListing).where(MarketplaceListing.status == "Active").order_by(MarketplaceListing.created_at.desc())).all()
    # Keep matches informational: no record or transaction is created here.
    output=[]
    for listing in listings:
        batch=session.get(AshBatch, listing.batch_pk); plant=session.get(MarketplacePlant, listing.plant_id); supplier=session.get(MarketplaceUser, listing.supplier_id)
        available=available_listing_quantity(session, listing.id)
        type_ok=batch.ash_type.casefold()==req.ash_type.casefold()
        quality_ok, explanation, failures = _quality_for(session, listing, req)
        selected_spec = session.get(ApplicationSpecification, req.specification_id) if req.specification_id else None
        app_ok = (not req.application.strip() or
            bool(selected_spec and req.application.casefold() == selected_spec.application_name.casefold()) or
            any(req.application.casefold() in (ev.application_name_snapshot or "").casefold() and ev.status == "Suitable for specified application" for ev in batch.evaluations))
        quantity_ok=available >= req.required_quantity
        price_ok=req.max_delivered_cost is None or listing.price_per_tonne <= req.max_delivered_cost
        location_text = " ".join([plant.location or "", supplier.location or "", listing.delivery_conditions or ""]).casefold()
        location_ok = bool(req.delivery_location and req.delivery_location.casefold() in location_text)
        availability_ok = req.delivery_date is None or listing.availability_date <= req.delivery_date
        eligible=type_ok and quality_ok and quantity_ok and price_ok and app_ok and location_ok and availability_ok
        potential_apps = sorted({ev.application_name_snapshot for ev in batch.evaluations if ev.status == "Suitable for specified application"})
        output.append({"listing":listing,"batch":batch,"plant":plant,"supplier":supplier,"available":available,"eligible":eligible,"type_ok":type_ok,"quality_ok":quality_ok,"quality_explanation":explanation,"quality_failures":failures,"quantity_ok":quantity_ok,"shortfall":max(0,req.required_quantity-available),"price_ok":price_ok,"price_difference":None if req.max_delivered_cost is None else listing.price_per_tonne-req.max_delivered_cost,"application_ok":app_ok,"location_ok":location_ok,"availability_ok":availability_ok,"potential_applications":potential_apps,"warning":"Potential match only. Displayed price is the material offer; confirm delivered cost and terms. This is not an order or regulatory approval."})
    return output


def send_enquiry(session, *, buyer_id, listing_id, quantity, proposed_price=None, message=""):
    listing=session.get(MarketplaceListing, listing_id); buyer=session.get(MarketplaceUser,buyer_id)
    if not buyer or buyer.role!="Buyer" or not listing or listing.status!="Active": raise ValueError("Active listing and buyer account are required.")
    qty=_positive(quantity,"Requested quantity"); available=available_listing_quantity(session,listing_id)
    if qty < listing.minimum_order_tonnes: raise ValueError("Requested quantity is below the listing minimum order.")
    if qty>available: raise ValueError(f"Only {available:g} tonnes are currently available.")
    price=None if proposed_price is None else _positive(proposed_price,"Proposed price",zero=True)
    row=BuyerEnquiry(buyer_id=buyer_id,supplier_id=listing.supplier_id,listing_id=listing_id,requested_quantity=qty,proposed_price=price,message=str(message or "").strip()[:4000])
    try:
        session.add(row); session.flush(); session.add(MarketplaceNotification(user_id=listing.supplier_id,event_type="New buyer enquiry",message=f"New enquiry #{row.id} for {qty:g} tonnes.")); session.commit(); session.refresh(row); return row
    except Exception: session.rollback(); raise


def respond_to_enquiry(session, *, enquiry_id, supplier_id, available_quantity, quoted_price, delivery_conditions="", expected_dispatch_date=None, remarks=""):
    enquiry=session.get(BuyerEnquiry,enquiry_id)
    if not enquiry or enquiry.supplier_id!=supplier_id: raise ValueError("Enquiry is not assigned to this supplier.")
    if enquiry.status in {"Accepted","Rejected","Withdrawn"}: raise ValueError("This enquiry is closed.")
    qty=_positive(available_quantity,"Available quantity"); price=_positive(quoted_price,"Quoted price",zero=True)
    response=EnquiryResponse(enquiry_id=enquiry_id,supplier_id=supplier_id,available_quantity=qty,quoted_price=price,delivery_conditions=str(delivery_conditions or "").strip()[:4000],expected_dispatch_date=expected_dispatch_date,remarks=str(remarks or "").strip()[:4000])
    enquiry.status="Responded"
    try:
        session.add(response); session.add(MarketplaceNotification(user_id=enquiry.buyer_id,event_type="Supplier response",message=f"Supplier responded to enquiry #{enquiry.id}.")); session.commit(); session.refresh(response); return response
    except Exception: session.rollback(); raise


def set_enquiry_status(session, *, enquiry_id, user_id, status):
    if status not in ENQUIRY_STATUSES: raise ValueError("Invalid enquiry status.")
    row=session.get(BuyerEnquiry,enquiry_id); user=session.get(MarketplaceUser,user_id)
    if not row or not user or user_id not in {row.buyer_id,row.supplier_id}: raise ValueError("Enquiry is not accessible to this account.")
    if status=="Accepted" and user_id!=row.buyer_id: raise ValueError("Only the buyer may accept an enquiry.")
    transitions = {
        "New": {"Viewed", "Rejected", "Withdrawn", "Accepted"},
        "Viewed": {"Responded", "Negotiation", "Rejected", "Withdrawn", "Accepted"},
        "Responded": {"Negotiation", "Rejected", "Withdrawn", "Accepted"},
        "Negotiation": {"Responded", "Rejected", "Withdrawn", "Accepted"},
        "Accepted": set(), "Rejected": set(), "Withdrawn": set(),
    }
    if status not in transitions[row.status]:
        raise ValueError(f"Cannot change an enquiry from {row.status} to {status}.")
    row.status=status
    receiver=row.supplier_id if user_id==row.buyer_id else row.buyer_id
    session.add(MarketplaceNotification(user_id=receiver,event_type=f"Enquiry {status.lower()}",message=f"Enquiry #{row.id} was {status.lower()}.") )
    session.commit(); return row


def create_purchase_order(session, *, enquiry_id, buyer_id, delivery_location, expected_delivery_date=None):
    # BEGIN IMMEDIATE serializes competing conversions on SQLite and the unique
    # enquiry_id constraint makes conversion idempotent.
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    enquiry=session.get(BuyerEnquiry,enquiry_id)
    if not enquiry or enquiry.buyer_id!=buyer_id or enquiry.status!="Accepted": raise ValueError("Only the buyer can convert an accepted enquiry.")
    if session.scalar(select(PurchaseOrder.id).where(PurchaseOrder.enquiry_id==enquiry_id)): raise ValueError("This enquiry already has a purchase order.")
    listing=session.get(MarketplaceListing,enquiry.listing_id)
    latest=session.scalar(select(EnquiryResponse).where(EnquiryResponse.enquiry_id==enquiry_id).order_by(EnquiryResponse.created_at.desc(),EnquiryResponse.id.desc()))
    qty=min(enquiry.requested_quantity, latest.available_quantity if latest else enquiry.requested_quantity)
    if qty < listing.minimum_order_tonnes: raise ValueError("Agreed quantity is below the listing minimum.")
    reserved=session.scalar(select(func.coalesce(func.sum(PurchaseOrder.agreed_quantity),0)).where(PurchaseOrder.listing_id==listing.id,PurchaseOrder.status!="Cancelled")) or 0
    if qty+float(reserved)>listing.quantity_tonnes: raise ValueError("Insufficient unreserved listing quantity.")
    price=latest.quoted_price if latest else (enquiry.proposed_price if enquiry.proposed_price is not None else listing.price_per_tonne)
    order=PurchaseOrder(enquiry_id=enquiry.id,buyer_id=buyer_id,supplier_id=enquiry.supplier_id,listing_id=listing.id,batch_pk=listing.batch_pk,agreed_quantity=qty,agreed_price=price,total_material_cost=qty*price,delivery_location=_text(delivery_location,"Delivery location",250),expected_delivery_date=expected_delivery_date,status="Pending confirmation")
    try:
        session.add(order); session.flush(); session.add(MarketplaceNotification(user_id=enquiry.supplier_id,event_type="Purchase order created",message=f"Purchase order #{order.id} is pending confirmation.")); session.commit(); session.refresh(order); return order
    except Exception: session.rollback(); raise


def update_order_status(session, *, order_id, user_id, status):
    if status not in ORDER_STATUSES: raise ValueError("Invalid order status.")
    order=session.get(PurchaseOrder,order_id); user=session.get(MarketplaceUser,user_id)
    if not order or not user or user_id not in {order.buyer_id,order.supplier_id}: raise ValueError("Order is not accessible to this account.")
    transitions={"Pending confirmation":{"Confirmed","Cancelled"},"Confirmed":{"Processing","Cancelled"},"Processing":{"Dispatched","Cancelled"},"Dispatched":{"Delivered"},"Delivered":set(),"Cancelled":set()}
    if status not in transitions[order.status]: raise ValueError(f"Cannot change an order from {order.status} to {status}.")
    if status in {"Confirmed","Processing","Dispatched"} and user_id!=order.supplier_id: raise ValueError("Only the supplier may advance fulfilment status.")
    if status=="Delivered" and user_id!=order.buyer_id: raise ValueError("Only the buyer may confirm delivery.")
    if status=="Confirmed":
        listing=session.get(MarketplaceListing,order.listing_id)
        reserved=session.scalar(select(func.coalesce(func.sum(PurchaseOrder.agreed_quantity),0)).where(PurchaseOrder.listing_id==listing.id,PurchaseOrder.status!="Cancelled",PurchaseOrder.id!=order.id)) or 0
        if float(reserved)+order.agreed_quantity>listing.quantity_tonnes: raise ValueError("Insufficient inventory to confirm this order.")
    order.status=status
    if status in {"Dispatched", "Delivered"}:
        event_type = "Dispatch" if status == "Dispatched" else "Delivery confirmation"
        # This workflow records full-order fulfilment. Partial shipments are not
        # represented by the current purchase-order state machine.
        session.add(OrderFulfillmentEvent(
            purchase_order_id=order.id, event_type=event_type,
            quantity_tonnes=order.agreed_quantity, recorded_by_user_id=user_id,
        ))
        batch = session.get(AshBatch, order.batch_pk)
        session.add(BatchHistory(
            batch_pk=batch.id, event_type=event_type.lower().replace(" ", "_"),
            summary=f"Purchase order #{order.id}: {event_type.lower()} recorded for {order.agreed_quantity:g} tonnes.",
        ))
    session.add(MarketplaceNotification(user_id=order.buyer_id if user_id==order.supplier_id else order.supplier_id,event_type="Order status changed",message=f"Purchase order #{order.id} is now {status}."))
    if status == "Delivered":
        session.add(MarketplaceNotification(user_id=order.supplier_id,event_type="Delivery confirmed",message=f"Buyer confirmed delivery of {order.agreed_quantity:g} tonnes for purchase order #{order.id}."))
    session.commit(); return order


def marketplace_counts(session):
    active=session.scalars(select(MarketplaceListing).where(MarketplaceListing.status=="Active")).all()
    listed=sum(x.quantity_tonnes for x in active)
    orders=session.scalars(select(PurchaseOrder)).all()
    available=sum(available_listing_quantity(session, x.id) for x in active)
    requirements=session.scalars(select(BuyerRequirement).where(BuyerRequirement.status=="Active")).all()
    potential_matches=sum(1 for requirement in requirements for match in find_matches(session, requirement.id) if match["eligible"])
    return {"active_listings":len(active),"suppliers":session.scalar(select(func.count(MarketplaceUser.id)).where(MarketplaceUser.role=="Supplier")) or 0,"buyers":session.scalar(select(func.count(MarketplaceUser.id)).where(MarketplaceUser.role=="Buyer")) or 0,"listed_quantity":listed,"available_quantity":available,"enquired_quantity":sum(x.requested_quantity for x in session.scalars(select(BuyerEnquiry)).all() if x.status not in {"Withdrawn","Rejected"}),"ordered_quantity":sum(x.agreed_quantity for x in orders if x.status not in {"Cancelled","Delivered"}),"delivered_quantity":sum(x.agreed_quantity for x in orders if x.status=="Delivered"),"requirements":len(requirements),"potential_matches":potential_matches,"open_enquiries":session.scalar(select(func.count(BuyerEnquiry.id)).where(BuyerEnquiry.status.in_(["New","Viewed","Responded","Negotiation"]))) or 0,"confirmed_orders":session.scalar(select(func.count(PurchaseOrder.id)).where(PurchaseOrder.status.in_(["Confirmed","Processing","Dispatched","Delivered"]))) or 0}
