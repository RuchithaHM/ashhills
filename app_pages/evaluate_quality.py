"""Application-specific quality evaluation page."""
import pandas as pd
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from database.connection import SessionLocal
from database.operations import (
    get_all_batches,
    get_specifications,
    set_batch_hold,
)
from quality_evaluation import evaluate_batch
from ui_helpers import report_database_error


st.title("Evaluate ash batch", icon=":material/fact_check:")
st.caption(
    "Only verified results in the specification's units are compared. Limits come from the selected "
    "application or buyer specification, never from a universal default."
)

with SessionLocal() as session:
    batches = get_all_batches(session)
    specifications = get_specifications(session, active_only=True)

if not batches:
    st.info("Register a batch before evaluating its quality.")
elif not specifications:
    st.info("Create and activate an application specification before evaluating batch quality.")
else:
    batch_by_id = {batch.batch_id: batch for batch in batches}
    specification_by_label = {
        (
            f"{spec.application_name} — {spec.specification_name}"
            + (f" ({spec.buyer_name})" if spec.buyer_name else "")
        ): spec
        for spec in specifications
    }
    with st.form("evaluate_batch", border=True):
        selected_batch_id = st.selectbox("Ash batch", list(batch_by_id))
        selected_specification_label = st.selectbox(
            "Application specification",
            list(specification_by_label),
        )
        evaluate_submitted = st.form_submit_button(
            "Evaluate against specification",
            type="primary",
            icon=":material/fact_check:",
        )

    selected_batch = batch_by_id[selected_batch_id]
    with st.form("quality_hold", border=True):
        hold_status = st.checkbox(
            "Place this batch on quality hold",
            value=selected_batch.on_hold,
        )
        hold_submitted = st.form_submit_button("Update hold status")

    if hold_submitted:
        try:
            with SessionLocal() as session:
                batch = set_batch_hold(session, selected_batch_id, hold_status)
            st.success(
                f"Batch {batch.batch_id} "
                f"{'is on hold' if batch.on_hold else 'is not on hold'}."
            )
            selected_batch.on_hold = batch.on_hold
        except (ValueError, SQLAlchemyError) as error:
            report_database_error("Batch hold status could not be updated", error)

    if evaluate_submitted:
        try:
            with SessionLocal() as session:
                batch = batch_by_id[selected_batch_id]
                specification = specification_by_label[selected_specification_label]
                evaluation = evaluate_batch(
                    session,
                    batch=batch,
                    specification=specification,
                )
            outcome_color = "green" if evaluation.status == "Suitable for specified application" else "red" if "not suitable" in evaluation.status.lower() else "orange"
            st.badge(evaluation.status, icon=":material/fact_check:" if outcome_color == "green" else ":material/warning:", color=outcome_color)
            st.subheader(f"{evaluation.application_name_snapshot} · {evaluation.specification_name_snapshot}")
            st.write(evaluation.explanation)
            if evaluation.matching_score is not None:
                score_col, coverage_col = st.columns(2)
                score_col.metric("Weighted prioritisation score", f"{evaluation.matching_score:.1f}%")
                coverage_col.metric("Verified weight coverage", f"{evaluation.score_coverage:.1f}%")
                st.caption(evaluation.score_explanation)
                st.warning("The numerical score is for prioritisation only. It is not certification and cannot override failed or missing mandatory requirements.")
            else:
                st.info(evaluation.score_explanation)
            st.caption(f"Evaluation recorded at {evaluation.evaluated_at:%Y-%m-%d %H:%M}")
            if evaluation.parameters:
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Parameter": item.parameter_name,
                                "Required specification": item.required_limit,
                                "Result": (
                                    f"{item.measured_value:g} {item.measurement_unit}"
                                    if item.measured_value is not None
                                    else "—"
                                ),
                                "Outcome": item.status,
                                "Weight": item.weight,
                                "Required": "Yes" if item.is_required else "No",
                                "Explanation": item.explanation,
                            }
                            for item in evaluation.parameters
                        ]
                    ),
                    hide_index=True,
                    alt="Required quality parameters and their evaluation outcomes",
                )
        except (ValueError, SQLAlchemyError) as error:
            report_database_error("Quality evaluation failed", error)

    st.subheader("Evaluation safeguards")
    st.caption(
        "Suitability is never declared when a required result is missing, unverified, rejected, "
        "or in a different unit. Results do not certify compliance with an external standard unless "
        "that standard's requirements and verification process have been configured here."
    )
