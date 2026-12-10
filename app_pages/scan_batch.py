"""Batch search and passport access."""
import streamlit as st

from ui_helpers import render_quality_passport


st.title("Scan or search batch", icon=":material/search:")
st.caption("Enter the ID printed on a batch record or scan its ASHLOOP quality-passport QR code.")

query_batch_id = st.query_params.get("batch_id", "")
with st.form("search_batch", border=True):
    entered_batch_id = st.text_input(
        "Batch ID",
        value=query_batch_id,
        max_chars=40,
    )
    search_submitted = st.form_submit_button(
        "Search batch",
        type="primary",
        icon=":material/search:",
    )

batch_id = entered_batch_id if search_submitted else query_batch_id
if search_submitted and batch_id.strip():
    st.query_params["batch_id"] = batch_id.strip().upper()
if batch_id:
    render_quality_passport(batch_id)
else:
    st.info("Search using a batch ID to view its passport and download its unique QR code.")
