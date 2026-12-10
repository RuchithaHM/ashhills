"""Live quality testing dashboard."""
from importlib.metadata import PackageNotFoundError, version

import pandas as pd
import streamlit as st

from database.connection import DB_PATH, SessionLocal
from database.operations import (
    count_batches_meeting_specification,
    count_batches_requiring_testing,
    get_all_batches,
    get_dashboard_counts,
    get_specifications,
)


st.title("Quality testing dashboard", icon=":material/dashboard:")
st.caption("Operational overview of registered ash, laboratory testing, and configured applications.")

with SessionLocal() as session:
    counts = get_dashboard_counts(session)
    batches = get_all_batches(session)
    specifications = get_specifications(session, active_only=True)
    if specifications:
        selected_specification = st.selectbox(
            "Application specification",
            options=specifications,
            format_func=lambda spec: (
                f"{spec.application_name} — {spec.specification_name}"
                + (f" ({spec.buyer_name})" if spec.buyer_name else "")
            ),
            key="dashboard_specification",
        )
        suitable_count = count_batches_meeting_specification(
            session, selected_specification.id
        )
        further_testing_count = count_batches_requiring_testing(
            session, selected_specification.id
        )
    else:
        selected_specification = None
        suitable_count = None
        further_testing_count = None

with st.grid(3, gap="medium"):
    st.metric("Batches registered", counts["batches"], border=True)
    st.metric("Samples collected", counts["samples"], border=True)
    st.metric(
        "Tests completed",
        counts["tests"],
        help="Laboratory results entered, regardless of their separate verification state.",
        border=True,
    )
    st.metric("Tests pending verification", counts["pending_tests"], border=True)
    st.metric("Batches awaiting verification", counts["awaiting_verification"], border=True)
    st.metric(
        "Meeting selected requirements",
        suitable_count if suitable_count is not None else "Configure a specification",
        border=True,
    )
    st.metric(
        "Requiring further testing",
        further_testing_count if further_testing_count is not None else "Configure a specification",
        border=True,
    )

if not specifications:
    st.info("Create an application specification to enable application-specific dashboard metrics.")

if batches:
    batch_frame = pd.DataFrame(
        [
            {
                "Ash type": batch.ash_type,
                "Quantity (tonnes)": batch.quantity_tonnes,
            }
            for batch in batches
        ]
    )
    ash_type_counts = (
        batch_frame.groupby("Ash type", as_index=False)
        .size()
        .rename(columns={"size": "Registered batches"})
    )
    st.subheader("Registered batches by ash type")
    st.echarts_chart(
        {
            "dataset": {"source": ash_type_counts},
            "tooltip": {"trigger": "axis"},
            "xAxis": {"type": "category"},
            "yAxis": {"type": "value"},
            "series": [{"type": "bar", "encode": {"x": "Ash type", "y": "Registered batches"}}],
        },
        alt="Registered ash batch counts by ash type",
    )

    st.subheader("Recent batches")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Batch ID": batch.batch_id,
                    "Power plant": batch.power_plant,
                    "Ash type": batch.ash_type,
                    "Quantity (tonnes)": batch.quantity_tonnes,
                    "Production date": batch.production_date.isoformat(),
                    "Quality hold": "On hold" if batch.on_hold else "No",
                }
                for batch in batches[:20]
            ]
        ),
        hide_index=True,
        alt="Most recently registered ash batches",
    )
else:
    st.info("No batches are registered yet. Use Register ash batch to start a traceable workflow.")

with st.expander("Environment and database setup"):
    st.caption(f"Database file: {DB_PATH}")
    package_names = ["streamlit", "pandas", "plotly", "sqlalchemy", "qrcode"]
    package_rows = []
    for package_name in package_names:
        try:
            installed_version = version(package_name)
        except PackageNotFoundError:
            installed_version = "Not installed"
        package_rows.append(
            {"Package": package_name, "Installed version": installed_version}
        )
    st.dataframe(
        pd.DataFrame(package_rows),
        hide_index=True,
        alt="Installed application dependencies",
    )
