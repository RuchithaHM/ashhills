"""Digital quality passport lookup."""
import streamlit as st

from ui_helpers import render_quality_passport


st.title("View quality passport", icon=":material/assignment:")
st.caption("Batch-specific information and traceability. The QR code contains only a passport URL and batch ID.")

query_batch_id = st.query_params.get("batch_id", "")
with st.form("passport_batch_lookup", border=True):
    entered_batch_id = st.text_input(
        "Batch ID",
        value=query_batch_id,
        max_chars=40,
    )
    lookup_submitted = st.form_submit_button(
        "Open passport",
        icon=":material/search:",
    )

batch_id = entered_batch_id if lookup_submitted else query_batch_id
if lookup_submitted and batch_id.strip():
    st.query_params["batch_id"] = batch_id.strip().upper()
if batch_id:
    render_quality_passport(batch_id)
else:
    st.info("Open this page with a batch ID, or enter one above.")
