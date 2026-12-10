"""Status distribution for saved application matching evaluations."""
import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from database.connection import SessionLocal
from database.models import QualityEvaluation


st.title("Matching results dashboard", icon=":material/monitoring:")
st.caption("Counts use the latest saved evaluation for each batch and specification. Scores prioritize review; the specification outcome controls suitability.")

with SessionLocal() as session:
    evaluations = session.scalars(select(QualityEvaluation).options(
        joinedload(QualityEvaluation.specification),
        joinedload(QualityEvaluation.batch),
    ).order_by(QualityEvaluation.evaluated_at.desc(), QualityEvaluation.id.desc())).unique().all()

latest = {}
for evaluation in evaluations:
    latest.setdefault((evaluation.batch_pk, evaluation.specification_id), evaluation)
rows = list(latest.values())
if not rows:
    st.info("No matching evaluations have been saved yet. Use Application recommendations or Evaluate ash batch.")
else:
    statuses = [row.status for row in rows]
    suitable = sum(status == "Suitable for specified application" for status in statuses)
    processing = sum(status == "Requires processing" for status in statuses)
    further = sum(status in {"Pending testing", "Testing incomplete", "Further testing required"} for status in statuses)
    unsuitable = sum(status == "Does not meet specified requirements" for status in statuses)
    on_hold = sum(status == "On hold" for status in statuses)
    unique_batches = len({row.batch_pk for row in rows})
    with st.grid(3, gap="small"):
        st.metric("Total batches evaluated", unique_batches, border=True)
        st.metric("Batch/specification evaluations", len(rows), border=True)
        st.metric("Potentially suitable", suitable, border=True)
        st.metric("Further testing required", further, border=True)
        st.metric("Processing assessment required", processing, border=True)
        st.metric("Not suitable under current specification", unsuitable, border=True)
        st.metric("On quality hold", on_hold, border=True)
    st.caption("Outcome and application counts use the latest evaluation for each batch/specification pair.")

    distribution = pd.DataFrame([
        {"Application": row.application_name_snapshot, "Outcome": row.status, "Batch count": 1}
        for row in rows
    ]).groupby(["Application", "Outcome"], as_index=False)["Batch count"].sum()
    figure = px.bar(
        distribution,
        x="Application",
        y="Batch count",
        color="Outcome",
        barmode="group",
        title="Latest evaluation outcomes by application",
        labels={"Batch count": "Batch/specification evaluations"},
    )
    st.plotly_chart(
        figure,
        width="stretch",
        config={"displaylogo": False},
        alt="Latest quality evaluation outcomes grouped by application",
    )
    st.caption("An evaluation is specific to its configured application or buyer specification. A pass is not regulatory certification.")

    table = pd.DataFrame([{
        "Batch ID": row.batch.batch_id,
        "Ash type": row.batch.ash_type,
        "Application": row.application_name_snapshot,
        "Buyer": row.buyer_name_snapshot or "—",
        "Outcome": row.status,
        "Weighted score": f"{row.matching_score:.1f}%" if row.matching_score is not None else "Not calculable",
        "Verified coverage": f"{row.score_coverage:.1f}%" if row.score_coverage is not None else "0%",
        "Evaluated": row.evaluated_at.strftime("%Y-%m-%d %H:%M"),
    } for row in rows])
    st.subheader("Latest batch results")
    st.dataframe(table, hide_index=True, alt="Latest quality outcomes by batch and configured specification")
