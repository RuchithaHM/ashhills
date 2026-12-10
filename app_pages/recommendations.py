"""Evaluate one tested batch against every active application specification."""
import pandas as pd
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from database.connection import SessionLocal
from database.operations import get_all_batches, get_batch_evaluations, get_specifications
from quality_evaluation import evaluate_batch
from ui_helpers import report_database_error


st.title("Application recommendations", icon=":material/recommend:")
st.caption("Run the Step 4 evaluator across configured applications. Recommendations remain specification-specific and are not regulatory certification.")

with SessionLocal() as session:
    batches = get_all_batches(session)
    specifications = get_specifications(session, active_only=True)

if not batches:
    st.info("Register an ash batch before requesting application recommendations.")
elif not specifications:
    st.info("Configure and activate application specifications first. No industrial limits are prefilled.")
else:
    batch = st.selectbox("Ash batch", batches, format_func=lambda x: f"{x.batch_id} · {x.ash_type} · {x.quantity_tonnes:g} tonnes", key="recommendation_batch")
    st.write(f"**Plant:** {batch.power_plant} · **Production date:** {batch.production_date.isoformat()} · **Quality hold:** {'Yes' if batch.on_hold else 'No'}")
    if st.button("Evaluate against all active specifications", type="primary", icon=":material/auto_awesome:"):
        try:
            with SessionLocal() as session:
                current_batch = session.get(type(batch), batch.id)
                current_specs = get_specifications(session, active_only=True)
                saved = [evaluate_batch(session, batch=current_batch, specification=spec) for spec in current_specs]
            st.success(f"Saved {len(saved)} application evaluations for {batch.batch_id}.")
        except (ValueError, SQLAlchemyError) as error:
            report_database_error("Application recommendations could not be evaluated", error)

    with SessionLocal() as session:
        specifications = get_specifications(session, active_only=True)
        saved_evaluations = get_batch_evaluations(session, batch.id)
        current_rows = []
        for specification in specifications:
            evaluations = sorted(
                [item for item in saved_evaluations if item.specification_id == specification.id],
                key=lambda item: (item.evaluated_at, item.id), reverse=True,
            )
            if evaluations:
                current_rows.append((specification, evaluations[0]))

    if current_rows:
        st.subheader("Latest saved results")
        display = []
        for spec, evaluation in current_rows:
            display.append({
                "Application": spec.application_name,
                "Buyer": spec.buyer_name or "General specification",
                "Specification": spec.specification_name,
                "Outcome": evaluation.status,
                "Weighted score": f"{evaluation.matching_score:.1f}%" if evaluation.matching_score is not None else "Not calculable",
                "Verified weight coverage": f"{evaluation.score_coverage:.1f}%" if evaluation.score_coverage is not None else "0%",
                "Evaluated": evaluation.evaluated_at.strftime("%Y-%m-%d %H:%M"),
                "Explanation": evaluation.explanation,
            })
        st.dataframe(pd.DataFrame(display), hide_index=True, alt=f"Latest application recommendations for batch {batch.batch_id}")
        for spec, evaluation in current_rows:
            with st.expander(f"{spec.application_name} · {evaluation.status}"):
                st.write(evaluation.explanation)
                st.caption(evaluation.score_explanation)
                if evaluation.parameters:
                    st.dataframe(pd.DataFrame([{
                        "Parameter": item.parameter_name,
                        "Required limit": item.required_limit,
                        "Result": f"{item.measured_value:g} {item.measurement_unit}" if item.measured_value is not None else "Missing",
                        "Verification-aware outcome": item.status,
                        "Weight": item.weight,
                        "Explanation": item.explanation,
                    } for item in evaluation.parameters]), hide_index=True, alt=f"Requirement checks for {spec.application_name}")
    else:
        st.info("No saved evaluations for this batch yet. Run the evaluator above.")
