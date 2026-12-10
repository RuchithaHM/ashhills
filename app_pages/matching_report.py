"""Detailed, downloadable report for a saved batch/specification evaluation."""
import pandas as pd
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from database.connection import SessionLocal
from database.models import EvaluationParameter, QualityEvaluation
from passport import load_passport_data


st.title("Detailed matching report", icon=":material/description:")
st.caption("Saved application decisions, their verified laboratory evidence, and the batch passport summary.")

with SessionLocal() as session:
    evaluations = session.scalars(
        select(QualityEvaluation).options(
            joinedload(QualityEvaluation.batch),
            joinedload(QualityEvaluation.specification),
            joinedload(QualityEvaluation.parameters).joinedload(EvaluationParameter.result),
        ).order_by(QualityEvaluation.evaluated_at.desc(), QualityEvaluation.id.desc())
    ).unique().all()

if not evaluations:
    st.info("No saved evaluations yet. Evaluate a batch or run Application recommendations first.")
else:
    evaluation = st.selectbox(
        "Saved evaluation",
        evaluations,
        format_func=lambda row: f"{row.batch.batch_id} · {row.application_name_snapshot} · {row.status} · {row.evaluated_at:%Y-%m-%d %H:%M}",
        key="matching_report_evaluation",
    )
    with SessionLocal() as session:
        passport = load_passport_data(session, evaluation.batch.batch_id)

    st.subheader(f"{evaluation.batch.batch_id} · {evaluation.application_name_snapshot}")
    st.write(f"**Outcome:** {evaluation.status} · **Specification:** {evaluation.specification_name_snapshot}")
    st.write(f"**Industry:** {evaluation.specification.industry_type or 'Not specified'} · **Buyer:** {evaluation.buyer_name_snapshot or 'General application specification'}")
    st.write(f"**Reference:** {evaluation.specification.reference or 'No verified reference recorded'}")
    if evaluation.specification.additional_conditions:
        st.write(f"**Additional conditions:** {evaluation.specification.additional_conditions}")
    st.write(f"**Batch:** {evaluation.batch.ash_type} · {evaluation.batch.quantity_tonnes:,.3f} tonnes · {evaluation.batch.power_plant} · Produced {evaluation.batch.production_date.isoformat()}")
    st.write(f"**Passport:** {len(passport['samples'])} samples · {len(passport['results'])} laboratory results · Quality hold: {'Yes' if evaluation.batch.on_hold else 'No'}")
    if passport["results"]:
        st.subheader("Quality passport results")
        st.dataframe(pd.DataFrame([{
            "Sample ID": result.sample.sample_id,
            "Parameter": result.parameter_name,
            "Result": result.measured_value,
            "Unit": result.measurement_unit,
            "Verification": result.verification_status,
            "Test date": result.test_date.isoformat(),
            "Laboratory": result.laboratory,
        } for result in passport["results"]]), hide_index=True, alt=f"Laboratory passport results for batch {evaluation.batch.batch_id}")
    if len(passport["evaluations"]) > 1:
        st.subheader("Other application evaluations for this batch")
        st.dataframe(pd.DataFrame([{
            "Application": item.application_name_snapshot,
            "Buyer": item.buyer_name_snapshot or "General",
            "Specification": item.specification_name_snapshot,
            "Outcome": item.status,
            "Weighted score": f"{item.matching_score:.1f}%" if item.matching_score is not None else "Not calculable",
            "Evaluated": item.evaluated_at.strftime("%Y-%m-%d %H:%M"),
        } for item in passport["evaluations"]]), hide_index=True, alt=f"Saved application evaluations for batch {evaluation.batch.batch_id}")
    st.write(evaluation.explanation)
    if evaluation.matching_score is not None:
        c1, c2 = st.columns(2)
        c1.metric("Weighted prioritisation score", f"{evaluation.matching_score:.1f}%")
        c2.metric("Verified weight coverage", f"{evaluation.score_coverage:.1f}%")
        st.caption(evaluation.score_explanation)
    st.warning("A score is for prioritisation only. It does not override a failed/missing mandatory requirement and is not regulatory certification.")
    if evaluation.status == "On hold":
        st.info("Suggested next action: follow the site's hold-release procedure before a fresh evaluation.")
    elif evaluation.status in {"Pending testing", "Testing incomplete", "Further testing required"}:
        st.info("Suggested next action: collect missing results, correct unit mismatches, or complete independent verification, then evaluate again.")
    elif evaluation.status == "Requires processing":
        st.info("Suggested next action: assess processing under the buyer's approved procedure and retest before reevaluation.")
    elif evaluation.status == "Does not meet specified requirements":
        st.info("Suggested next action: review the failed limits with the buyer and consider another configured application or authorized processing assessment.")
    else:
        st.info("Suggested next action: confirm buyer, delivery, and regulatory requirements separately before any commercial use.")
    st.subheader("Requirement-level evidence")
    detail_rows = []
    for item in evaluation.parameters:
        verified = item.result.verification_status if item.result else item.status
        detail_rows.append({
            "Parameter": item.parameter_name,
            "Required limit": item.required_limit,
            "Measured result": item.measured_value,
            "Unit": item.measurement_unit,
            "Verification": verified,
            "Outcome": item.status,
            "Weight": item.weight,
            "Required": "Yes" if item.is_required else "No",
            "Explanation": item.explanation,
        })
    if detail_rows:
        frame = pd.DataFrame(detail_rows)
        st.dataframe(frame, hide_index=True, alt=f"Requirement evidence for {evaluation.batch.batch_id}")
    else:
        frame = pd.DataFrame(columns=["Parameter", "Required limit", "Measured result", "Unit", "Verification", "Outcome", "Weight", "Required", "Explanation"])

    summary_rows = [
        {"Record type": "Batch", "Batch ID": evaluation.batch.batch_id, "Field": "Ash type", "Value": evaluation.batch.ash_type, "Parameter": "", "Limit": "", "Result": "", "Unit": "", "Verification": "", "Outcome": "", "Weight": "", "Explanation": ""},
        {"Record type": "Batch", "Batch ID": evaluation.batch.batch_id, "Field": "Power plant", "Value": evaluation.batch.power_plant, "Parameter": "", "Limit": "", "Result": "", "Unit": "", "Verification": "", "Outcome": "", "Weight": "", "Explanation": ""},
        {"Record type": "Evaluation", "Batch ID": evaluation.batch.batch_id, "Field": "Application", "Value": evaluation.application_name_snapshot, "Parameter": "", "Limit": "", "Result": "", "Unit": "", "Verification": "", "Outcome": evaluation.status, "Weight": "", "Explanation": evaluation.explanation},
        {"Record type": "Evaluation", "Batch ID": evaluation.batch.batch_id, "Field": "Weighted score", "Value": evaluation.matching_score, "Parameter": "", "Limit": "", "Result": "", "Unit": "", "Verification": "", "Outcome": "Prioritisation only", "Weight": "", "Explanation": evaluation.score_explanation},
        {"Record type": "Specification", "Batch ID": evaluation.batch.batch_id, "Field": "Reference", "Value": evaluation.specification.reference, "Parameter": "", "Limit": "", "Result": "", "Unit": "", "Verification": "", "Outcome": "", "Weight": "", "Explanation": evaluation.specification.additional_conditions},
    ]
    for item in evaluation.parameters:
        summary_rows.append({"Record type": "Requirement", "Batch ID": evaluation.batch.batch_id, "Field": "", "Value": "", "Parameter": item.parameter_name, "Limit": item.required_limit, "Result": item.measured_value, "Unit": item.measurement_unit, "Verification": item.result.verification_status if item.result else item.status, "Outcome": item.status, "Weight": item.weight, "Explanation": item.explanation})
    for result in passport["results"]:
        summary_rows.append({"Record type": "Passport laboratory result", "Batch ID": evaluation.batch.batch_id, "Field": f"Sample {result.sample.sample_id}", "Value": result.test_date.isoformat(), "Parameter": result.parameter_name, "Limit": "", "Result": result.measured_value, "Unit": result.measurement_unit, "Verification": result.verification_status, "Outcome": "Recorded result", "Weight": "", "Explanation": f"Laboratory: {result.laboratory}; method: {result.test_method}; report: {result.report_reference}"})
    csv_data = pd.DataFrame(summary_rows).to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "Download report as CSV",
        data=csv_data,
        file_name=f"{evaluation.batch.batch_id}_matching_report.csv",
        mime="text/csv",
        icon=":material/download:",
    )
