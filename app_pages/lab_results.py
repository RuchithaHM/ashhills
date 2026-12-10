"""Laboratory result entry and verification workflow."""
from datetime import date

import pandas as pd
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from database.connection import SessionLocal
from database.operations import (
    get_all_results,
    get_all_samples,
    record_laboratory_result,
    update_result_verification,
)
from ui_helpers import report_database_error


st.title("Enter laboratory results", icon=":material/lab_profile:")
st.caption(
    "Record one parameter at a time; add as many results as needed. New results always start unverified."
)

with SessionLocal() as session:
    samples = get_all_samples(session)
    results = get_all_results(session)

if not samples:
    st.info("Record a sample before entering laboratory results.")
else:
    sample_labels = {
        f"{sample.sample_id} · {sample.batch.batch_id}": sample for sample in samples
    }
    with st.form("enter_laboratory_result", border=True):
        selected_sample_label = st.selectbox("Sample and associated batch", list(sample_labels))
        selected_sample = sample_labels[selected_sample_label]
        parameter_name = st.text_input(
            "Test parameter",
            max_chars=200,
            help="Examples: Fineness, Loss on Ignition, Moisture content, or a chemical parameter.",
        )
        measured_value = st.number_input(
            "Measured value",
            value=None,
            step=0.1,
            format="%.6f",
            required=True,
        )
        measurement_unit = st.text_input("Measurement unit", max_chars=80)
        test_date = st.date_input("Test date", value=date.today())
        laboratory = st.text_input(
            "Testing laboratory",
            value=selected_sample.laboratory,
            max_chars=200,
            key=f"result_laboratory_{selected_sample.id}",
        )
        test_method = st.text_input("Test method or reference", max_chars=250)
        report_reference = st.text_input("Report reference", max_chars=250)
        submitted = st.form_submit_button(
            "Save laboratory result",
            type="primary",
            icon=":material/save:",
        )

    if submitted:
        try:
            with SessionLocal() as session:
                result = record_laboratory_result(
                    session,
                    sample_id=selected_sample.sample_id,
                    parameter_name=parameter_name,
                    measured_value=measured_value,
                    measurement_unit=measurement_unit,
                    test_date=test_date,
                    laboratory=laboratory,
                    test_method=test_method,
                    report_reference=report_reference,
                )
                results = get_all_results(session)
                pending_results = [
                    result for result in results if result.verification_status == "Pending"
                ]
            st.success(
                f"{result.parameter_name} was recorded for sample {selected_sample.sample_id}; "
                "verification is pending."
            )
        except (ValueError, SQLAlchemyError) as error:
            report_database_error("Laboratory result could not be saved", error)

st.subheader("Review and verify laboratory results")
st.caption("A result is eligible for quality evaluation only after a reviewer verifies it.")
pending_results = [result for result in results if result.verification_status == "Pending"]

if not results:
    st.info("No laboratory results have been entered yet.")
elif pending_results:
    result_labels = {
        (
            f"{result.sample.batch.batch_id} · {result.sample.sample_id} · "
            f"{result.parameter_name}: {result.measured_value:g} {result.measurement_unit}"
        ): result
        for result in pending_results
    }
    with st.form("verify_laboratory_result", border=True):
        selected_label = st.selectbox("Result to review", list(result_labels))
        selected_result = result_labels[selected_label]
        verification_status = st.selectbox(
            "Verification decision",
            options=["Verified", "Rejected"],
        )
        reviewer = st.text_input("Reviewer name", max_chars=200)
        review_submitted = st.form_submit_button(
            "Save verification decision",
            type="primary",
            icon=":material/fact_check:",
        )
    if review_submitted:
        try:
            with SessionLocal() as session:
                reviewed_result = update_result_verification(
                    session,
                    result_id=selected_result.id,
                    verification_status=verification_status,
                    reviewer=reviewer,
                )
                results = get_all_results(session)
            st.success(
                f"Result {reviewed_result.id} is now {verification_status.lower()}."
            )
        except (ValueError, SQLAlchemyError) as error:
            report_database_error("Verification decision could not be saved", error)
else:
    st.success("All entered results have a verification decision.")

if results:
    st.subheader("Recorded results")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Batch ID": result.sample.batch.batch_id,
                    "Sample ID": result.sample.sample_id,
                    "Parameter": result.parameter_name,
                    "Result": result.measured_value,
                    "Unit": result.measurement_unit,
                    "Test date": result.test_date.isoformat(),
                    "Laboratory": result.laboratory,
                    "Test method": result.test_method or "—",
                    "Report reference": result.report_reference or "—",
                    "Verification": result.verification_status,
                }
                for result in results
            ]
        ),
        hide_index=True,
        alt="Laboratory results and their verification state",
    )
