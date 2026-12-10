"""Application and buyer-specific quality specification configuration."""
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from database.connection import SessionLocal
from database.marketplace_models import MarketplaceUser
from database.operations import (
    add_specification_requirement,
    create_specification,
    get_requirements,
    get_specifications,
    set_specification_active,
)
from ui_helpers import report_database_error


st.title("Application specifications", icon=":material/tune:")
st.caption(
    "Configure requirements for a specific use or buyer. ASHLOOP does not supply or assume "
    "universal quality limits."
)
user_id = st.session_state.get("market_user_id")
with SessionLocal() as session:
    current_user = session.get(MarketplaceUser, user_id) if user_id else None
if not current_user or current_user.role != "Administrator":
    st.error("Administrator sign-in is required to create or change application specifications.")
    st.stop()

APPLICATION_CATALOG = [
    "Cement manufacturing", "Concrete production", "Fly ash bricks",
    "AAC block manufacturing", "Road construction", "Mine filling",
]

with st.form("create_application_specification", border=True):
    application_choice = st.selectbox("Application", APPLICATION_CATALOG + ["Other / custom"])
    application_name = (
        st.text_input("Custom application name", max_chars=200)
        if application_choice == "Other / custom" else application_choice
    )
    buyer_name = st.text_input("Buyer (optional)", max_chars=200)
    industry_type = st.text_input("Industry type", max_chars=150)
    specification_name = st.text_input(
        "Specification name or revision",
        max_chars=200,
        help="Use a traceable name, revision, or contract reference.",
    )
    reference = st.text_input(
        "Standard, contract, or verified specification reference",
        max_chars=500,
        help="Enter a traceable source and revision. ASHLOOP does not supply standard limits.",
    )
    description = st.text_area("Description", max_chars=2000)
    additional_conditions = st.text_area("Additional conditions", max_chars=4000)
    processing_recommended = st.checkbox(
        "Recommend processing when a verified required parameter fails"
    )
    create_submitted = st.form_submit_button(
        "Create specification",
        type="primary",
        icon=":material/save:",
    )

if create_submitted:
    try:
        with SessionLocal() as session:
            specification = create_specification(
                session,
                application_name=application_name,
                buyer_name=buyer_name,
                industry_type=industry_type,
                specification_name=specification_name,
                reference=reference,
                description=description,
                additional_conditions=additional_conditions,
                processing_recommended_on_failure=processing_recommended,
            )
        st.success(f"Created specification: {specification.specification_name}.")
    except (ValueError, SQLAlchemyError) as error:
        report_database_error("Specification could not be created", error)

with SessionLocal() as session:
    specifications = get_specifications(session)

st.subheader("Configured specifications")
if not specifications:
    st.info("No application specifications have been configured.")
else:
    selected_specification = st.selectbox(
        "Specification to configure",
        options=specifications,
        format_func=lambda spec: (
            f"{spec.application_name} — {spec.specification_name}"
            + (f" ({spec.buyer_name})" if spec.buyer_name else "")
            + ("" if spec.is_active else " [Inactive]")
        ),
        key="specification_to_configure",
    )

    left, right = st.columns(2, vertical_alignment="bottom")
    with left:
        st.write(
            f"**Status:** {'Active' if selected_specification.is_active else 'Inactive'}"
        )
    with right:
        with st.form("specification_activation", border=True):
            active_value = st.checkbox(
                "Active for quality evaluation",
                value=selected_specification.is_active,
            )
            activation_submitted = st.form_submit_button("Update specification status")
        if activation_submitted:
            try:
                with SessionLocal() as session:
                    set_specification_active(
                        session,
                        selected_specification.id,
                        active_value,
                    )
                st.success("Specification status updated.")
            except (ValueError, SQLAlchemyError) as error:
                report_database_error("Specification status could not be updated", error)

    st.write(f"**Industry:** {selected_specification.industry_type or 'Not specified'}")
    st.write(f"**Reference:** {selected_specification.reference or 'No verified reference recorded'}")
    st.write(selected_specification.description or "No description provided.")
    if selected_specification.additional_conditions:
        st.info(f"Additional conditions: {selected_specification.additional_conditions}")
    if selected_specification.processing_recommended_on_failure:
        st.caption("A verified failure can produce the explicit status: Requires processing.")

    st.markdown("#### Add a parameter requirement")
    operator_labels = {
        "Between (inclusive)": "between",
        "Maximum (less than or equal)": "max",
        "Minimum (greater than or equal)": "min",
        "Equal to": "equals",
    }
    operator_label = st.selectbox(
        "Comparison rule",
        options=list(operator_labels),
        key="specification_comparison_rule",
    )
    operator = operator_labels[operator_label]
    with st.form("add_specification_requirement", border=True):
        parameter_name = st.text_input("Required parameter", max_chars=200)
        measurement_unit = st.text_input("Required unit", max_chars=80)
        minimum_value = None
        maximum_value = None
        if operator == "between":
            minimum_value = st.number_input(
                "Minimum allowed value", value=None, format="%.6f", required=True
            )
            maximum_value = st.number_input(
                "Maximum allowed value", value=None, format="%.6f", required=True
            )
        elif operator == "max":
            maximum_value = st.number_input(
                "Maximum allowed value", value=None, format="%.6f", required=True
            )
        else:
            minimum_value = st.number_input(
                "Required value" if operator == "equals" else "Minimum allowed value",
                value=None,
                format="%.6f",
                required=True,
            )
        is_required = st.checkbox("Required for suitability", value=True)
        weight = st.number_input(
            "Relative scoring weight", min_value=0.01, value=1.0, step=0.25,
            help="Used only for prioritisation. Mandatory failures still determine suitability.",
        )
        st.caption("Verified laboratory results are mandatory for every quality requirement.")
        requirement_submitted = st.form_submit_button(
            "Add requirement",
            type="primary",
            icon=":material/add:",
        )

    if requirement_submitted:
        try:
            with SessionLocal() as session:
                add_specification_requirement(
                    session,
                    specification_id=selected_specification.id,
                    parameter_name=parameter_name,
                    measurement_unit=measurement_unit,
                    comparison_operator=operator,
                    minimum_value=minimum_value,
                    maximum_value=maximum_value,
                    is_required=is_required,
                    weight=weight,
                )
            st.success(f"Added {parameter_name.strip()} to this specification.")
        except (ValueError, SQLAlchemyError) as error:
            report_database_error("Requirement could not be added", error)

    with SessionLocal() as session:
        requirements = get_requirements(session, selected_specification.id)
    st.markdown("#### Current requirements")
    if requirements:
        rows = []
        for requirement in requirements:
            if requirement.comparison_operator == "between":
                limit = f"{requirement.minimum_value:g} to {requirement.maximum_value:g}"
            elif requirement.comparison_operator == "max":
                limit = f"≤ {requirement.maximum_value:g}"
            elif requirement.comparison_operator == "min":
                limit = f"≥ {requirement.minimum_value:g}"
            else:
                limit = f"= {requirement.minimum_value:g}"
            rows.append(
                {
                    "Parameter": requirement.parameter_name,
                    "Limit": f"{limit} {requirement.measurement_unit}",
                    "Required": "Yes" if requirement.is_required else "No",
                    "Weight": requirement.weight,
                    "Required verification": requirement.required_verification_status,
                }
            )
        st.dataframe(
            rows,
            hide_index=True,
            alt="Configured parameter limits for the selected application specification",
        )
    else:
        st.info("No parameter requirements are configured. This specification cannot approve suitability.")
