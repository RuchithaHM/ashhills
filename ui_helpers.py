"""Reusable Streamlit presentation helpers for quality workflows."""
import pandas as pd
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from database.connection import SessionLocal
from passport import current_passport_url, generate_qr_png, load_passport_data


def report_database_error(action: str, error: Exception) -> None:
    if isinstance(error, (ValueError, SQLAlchemyError)):
        st.error(f"{action}: {error}")
        return
    raise error


def render_qr_download(batch_id: str) -> None:
    passport_url = current_passport_url(batch_id, st.context.url)
    if passport_url is None:
        st.warning(
            "A passport URL is unavailable. Open this page from the running app, "
            "or configure ASHLOOP_PUBLIC_URL to the app's reachable base URL."
        )
        return

    qr_png = generate_qr_png(passport_url)
    left, right = st.columns([1, 2], vertical_alignment="center")
    with left:
        st.image(
            qr_png,
            caption="Scan to open this batch's quality passport",
            alt=f"QR code linking to the quality passport for batch {batch_id}",
            width=210,
        )
    with right:
        st.caption("Passport URL")
        st.code(passport_url, language=None)
        st.download_button(
            "Download QR code",
            data=qr_png,
            file_name=f"{batch_id}_quality_passport.png",
            mime="image/png",
            icon=":material/download:",
        )


def _render_batch_information(batch) -> None:
    st.subheader("Batch information")
    st.table(
        {
            "Batch ID": batch.batch_id,
            "Power plant": batch.power_plant,
            "Ash type": batch.ash_type,
            "Quantity": f"{batch.quantity_tonnes:,.3f} tonnes",
            "Production date": batch.production_date.isoformat(),
            "Registered": batch.registered_at.strftime("%Y-%m-%d %H:%M"),
            "Quality hold": "On hold" if batch.on_hold else "Not on hold",
        },
        alt=f"Batch details for {batch.batch_id}",
    )


def _render_samples(samples) -> None:
    st.subheader("Sampling information")
    if not samples:
        st.info("No samples have been collected for this batch.")
        return
    rows = [
        {
            "Sample ID": sample.sample_id,
            "Collection date": sample.collection_date.isoformat(),
            "Sampling method": sample.sampling_method,
            "Assigned laboratory": sample.laboratory,
        }
        for sample in samples
    ]
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        alt="Samples collected from this ash batch",
    )


def _render_results(results) -> None:
    st.subheader("Laboratory results")
    if not results:
        st.info("No laboratory results have been recorded for this batch.")
        return
    rows = [
        {
            "Sample ID": result.sample.sample_id,
            "Parameter": result.parameter_name,
            "Measured result": result.measured_value,
            "Unit": result.measurement_unit,
            "Test date": result.test_date.isoformat(),
            "Laboratory": result.laboratory,
            "Test method": result.test_method or "—",
            "Verification": result.verification_status,
        }
        for result in results
    ]
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        alt="Laboratory results and verification status for this ash batch",
    )


def _render_evaluation(evaluations) -> None:
    st.subheader("Quality evaluation")
    if not evaluations:
        st.info("This batch has not been evaluated against an application specification.")
        return

    evaluation = evaluations[0]
    st.markdown(
        f"**{evaluation.status}** · {evaluation.application_name_snapshot} · "
        f"{evaluation.specification_name_snapshot}"
    )
    if evaluation.buyer_name_snapshot:
        st.caption(f"Buyer-specific requirement: {evaluation.buyer_name_snapshot}")
    st.caption(f"Evaluated {evaluation.evaluated_at:%Y-%m-%d %H:%M}")
    st.write(evaluation.explanation)
    if evaluation.matching_score is not None:
        st.metric("Weighted prioritisation score", f"{evaluation.matching_score:.1f}%")
        st.caption(
            f"Verified weight coverage: {evaluation.score_coverage:.1f}%. "
            f"{evaluation.score_explanation}"
        )
    if evaluation.parameters:
        rows = [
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
                "Explanation": item.explanation,
            }
            for item in evaluation.parameters
        ]
        st.dataframe(
            pd.DataFrame(rows),
            hide_index=True,
            alt="Required quality parameters and evaluation outcomes",
        )


def _render_history(history) -> None:
    st.subheader("Traceability history")
    if not history:
        st.info("No traceability events have been recorded.")
        return
    rows = [
        {
            "Date and time": event.occurred_at.strftime("%Y-%m-%d %H:%M"),
            "Event": event.event_type.replace("_", " ").capitalize(),
            "Details": event.summary,
        }
        for event in history
    ]
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        alt="Registration, sampling, testing, evaluation, and processing history",
    )
    processing = [event for event in history if event.event_type == "processing"]
    if processing:
        st.subheader("Processing history")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Date and time": event.occurred_at.strftime("%Y-%m-%d %H:%M"),
                        "Details": event.summary,
                    }
                    for event in processing
                ]
            ),
            hide_index=True,
            alt="Recorded processing history for this ash batch",
        )


def render_quality_passport(batch_id: str) -> bool:
    normalized_id = (batch_id or "").strip().upper()
    if not normalized_id:
        st.info("Enter a batch ID to view its digital quality passport.")
        return False

    with SessionLocal() as session:
        passport = load_passport_data(session, normalized_id)

    if passport is None:
        st.warning(f"No ash batch was found for ID {normalized_id}.")
        return False

    batch = passport["batch"]
    _render_batch_information(batch)
    _render_samples(passport["samples"])
    _render_results(passport["results"])
    _render_evaluation(passport["evaluations"])
    _render_history(passport["history"])
    st.subheader("Batch QR code")
    render_qr_download(batch.batch_id)
    return True
