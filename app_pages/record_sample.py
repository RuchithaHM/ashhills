"""Sample collection registration form."""
from datetime import date

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from database.connection import SessionLocal
from database.operations import get_all_batches, get_all_samples, register_sample
from ui_helpers import report_database_error


st.title("Record sample", icon=":material/science:")
st.caption("A batch can have multiple samples, each with its own collection and laboratory record.")

with SessionLocal() as session:
    batches = get_all_batches(session)
    samples = get_all_samples(session)

if not batches:
    st.info("Register an ash batch before collecting a sample.")
else:
    batch_by_id = {batch.batch_id: batch for batch in batches}
    with st.form("record_ash_sample", border=True):
        batch_id = st.selectbox("Associated ash batch", list(batch_by_id))
        collection_date = st.date_input("Sample collection date", value=date.today())
        sampling_method = st.text_input("Sampling method", max_chars=200)
        collector = st.text_input("Sample collector", max_chars=200)
        laboratory = st.text_input("Laboratory assigned", max_chars=200)
        remarks = st.text_area("Sample remarks", max_chars=2000)
        submitted = st.form_submit_button(
            "Record sample",
            type="primary",
            icon=":material/save:",
        )

    if submitted:
        try:
            with SessionLocal() as session:
                sample = register_sample(
                    session,
                    batch_id=batch_id,
                    collection_date=collection_date,
                    sampling_method=sampling_method,
                    collector=collector,
                    laboratory=laboratory,
                    remarks=remarks,
                )
                samples = get_all_samples(session)
            st.success(f"Sample {sample.sample_id} was recorded for batch {batch_id}.")
        except (ValueError, SQLAlchemyError) as error:
            report_database_error("Sample registration failed", error)

if samples:
    st.subheader("Recorded samples")
    st.dataframe(
        [
            {
                "Sample ID": sample.sample_id,
                "Batch ID": sample.batch.batch_id,
                "Collection date": sample.collection_date.isoformat(),
                "Sampling method": sample.sampling_method,
                "Collector": sample.collector,
                "Laboratory": sample.laboratory,
                "Remarks": sample.remarks or "—",
            }
            for sample in samples
        ],
        hide_index=True,
        alt="Recorded batch samples and their internal collection details",
    )
