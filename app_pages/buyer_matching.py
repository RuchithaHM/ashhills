"""Buyer-specific matching view using the Step 4 evaluator and Step 5 listings."""
import streamlit as st
from sqlalchemy import select

from database.connection import SessionLocal
from database.marketplace_models import BuyerRequirement, MarketplaceUser
from marketplace import find_matches


st.title("Buyer-specific matching", icon=":material/compare_arrows:")
st.caption("Matches are checked against the buyer's own active requirement, verified quality limits, quantity, price, availability, and delivery location.")

user_id = st.session_state.get("market_user_id")
with SessionLocal() as session:
    buyer = session.get(MarketplaceUser, user_id) if user_id else None
if not buyer or buyer.role != "Buyer":
    st.info("Sign in with a Buyer account from Marketplace home to view your own matches.")
    st.stop()

with SessionLocal() as session:
    requirements = session.scalars(select(BuyerRequirement).where(
        BuyerRequirement.buyer_id == buyer.id,
        BuyerRequirement.status == "Active",
    ).order_by(BuyerRequirement.created_at.desc())).all()

if not requirements:
    st.info("You have no active buyer requirements. Create one from the Buyer dashboard.")
else:
    requirement = st.selectbox(
        "Your active requirement",
        requirements,
        format_func=lambda item: f"#{item.id} · {item.ash_type} for {item.application} · {item.required_quantity:g} tonnes",
        key="buyer_matching_requirement",
    )
    with SessionLocal() as session:
        results = find_matches(session, requirement.id)
    potential = [row for row in results if row["eligible"]]
    st.metric("Potential matches", len(potential), border=True)
    st.caption("A potential match is not a confirmed order or regulatory approval. Confirm the delivered price and transport terms with the supplier.")

    if not results:
        st.info("No active supplier listings are available to compare.")
    for row in results:
        listing = row["listing"]
        batch = row["batch"]
        with st.container(border=True):
            st.badge("Potential match" if row["eligible"] else "Needs review", icon=":material/check_circle:" if row["eligible"] else ":material/pending:", color="green" if row["eligible"] else "orange")
            st.subheader(batch.batch_id)
            st.write(f"Supplier: {row['supplier'].company_name} · Plant: {row['plant'].name} · {batch.ash_type}")
            st.write(f"Quality decision: {row['quality_explanation']}")
            st.write(
                f"Type: {'pass' if row['type_ok'] else 'fail'} · "
                f"Application: {'pass' if row['application_ok'] else 'fail'} · "
                f"Location: {'match' if row['location_ok'] else 'not confirmed'} · "
                f"Availability: {'pass' if row['availability_ok'] else 'late'} · "
                f"Offered price: {'within budget' if row['price_ok'] else 'over budget'}"
            )
            st.write(
                f"Quantity available: {row['available']:g} tonnes · "
                f"Required: {requirement.required_quantity:g} tonnes · "
                f"Shortfall: {row['shortfall']:g} tonnes"
            )
            if requirement.max_delivered_cost is not None:
                st.write(
                    f"Offer: {listing.price_per_tonne:g}/tonne · "
                    f"Budget: {requirement.max_delivered_cost:g}/tonne · "
                    f"Difference: {row['price_difference']:g}/tonne"
                )
            if row["quality_failures"]:
                st.warning("Quality requirements needing action: " + "; ".join(row["quality_failures"]))
            missing = []
            if not row["location_ok"]: missing.append("delivery location not confirmed in supplier terms")
            if not row["availability_ok"]: missing.append("listing available after requested delivery date")
            if not requirement.specification_id and not requirement.quality_parameters_json.strip(" {}\n\t"):
                missing.append("buyer has not configured required quality limits")
            if missing:
                st.info("Missing information: " + "; ".join(missing))
