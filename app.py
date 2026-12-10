"""ASHLOOP 2.0 — smart ash quality testing and digital passports."""
from pathlib import Path

import streamlit as st

from database.connection import initialize_database, test_connection


st.set_page_config(
    page_icon=":material/recycling:",
    layout="wide",
)

initialize_database()
app_dir = Path(__file__).resolve().parent

page = st.navigation(
    {
        "Overview": [
            st.Page(
                str(app_dir / "app_pages" / "marketplace.py"),
                title="Marketplace home",
                url_path="marketplace",
                icon=":material/storefront:",
            ),
            st.Page(
                str(app_dir / "app_pages" / "system_dashboard.py"),
                title="Executive overview",
                url_path="system-overview",
                icon=":material/monitoring:",
                help="Live operational metrics, recorded sustainability quantities, and batch traceability.",
            ),
            st.Page(
                str(app_dir / "app_pages" / "dashboard.py"),
                title="Quality testing dashboard",
                url_path="dashboard",
                icon=":material/dashboard:",
                help="Review batch, sampling, testing, verification, and application evaluation metrics.",
            ),
        ],
        "Quality & traceability": [
            st.Page(
                str(app_dir / "app_pages" / "register_batch.py"),
                title="Register ash batch",
                url_path="register-batch",
                icon=":material/add_circle:",
                help="Register a produced ash batch with its plant, type, quantity, and production date.",
            ),
            st.Page(
                str(app_dir / "app_pages" / "record_sample.py"),
                title="Record sample",
                url_path="record-sample",
                icon=":material/science:",
                help="Collect and assign one or more samples to a registered ash batch.",
            ),
            st.Page(
                str(app_dir / "app_pages" / "lab_results.py"),
                title="Enter laboratory results",
                url_path="laboratory-results",
                icon=":material/lab_profile:",
                help="Record parameter results and route laboratory reports through verification.",
            ),
            st.Page(
                str(app_dir / "app_pages" / "evaluate_quality.py"),
                title="Evaluate ash batch",
                url_path="evaluate-quality",
                icon=":material/fact_check:",
                help="Compare verified batch results with an explicitly configured application specification.",
            ),
            st.Page(
                str(app_dir / "app_pages" / "recommendations.py"),
                title="Application recommendations",
                url_path="application-recommendations",
                icon=":material/recommend:",
            ),
            st.Page(
                str(app_dir / "app_pages" / "buyer_matching.py"),
                title="Buyer-specific matching",
                url_path="buyer-specific-matching",
                icon=":material/compare_arrows:",
            ),
            st.Page(
                str(app_dir / "app_pages" / "matching_dashboard.py"),
                title="Matching results dashboard",
                url_path="matching-results",
                icon=":material/monitoring:",
            ),
            st.Page(
                str(app_dir / "app_pages" / "matching_report.py"),
                title="Detailed matching report",
                url_path="matching-report",
                icon=":material/description:",
            ),
            st.Page(
                str(app_dir / "app_pages" / "quality_passport.py"),
                title="View quality passport",
                url_path="quality-passport",
                icon=":material/assignment:",
                help="View batch details, samples, laboratory results, evaluation, traceability, and its QR code.",
            ),
            st.Page(
                str(app_dir / "app_pages" / "scan_batch.py"),
                title="Scan or search batch",
                url_path="scan-batch",
                icon=":material/search:",
                help="Find a batch by its ID or open a quality passport from a QR-code link.",
            ),
        ],
        "Specifications & configuration": [
            st.Page(
                str(app_dir / "app_pages" / "specifications.py"),
                title="Application specifications",
                url_path="application-specifications",
                icon=":material/tune:",
                help="Configure buyer- or application-specific limits; no universal quality limits are assumed.",
            ),
        ],
        "Marketplace & orders": [
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Supplier dashboard", url_path="supplier-dashboard", icon=":material/factory:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Create ash listing", url_path="create-listing", icon=":material/add_business:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Buyer dashboard", url_path="buyer-dashboard", icon=":material/business_center:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Submit buyer requirement", url_path="submit-requirement", icon=":material/request_quote:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Browse ash listings", url_path="browse-listings", icon=":material/search:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Smart matching results", url_path="smart-matching", icon=":material/compare_arrows:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Enquiries and negotiation", url_path="enquiries", icon=":material/forum:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Purchase orders", url_path="purchase-orders", icon=":material/receipt_long:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Notifications", url_path="notifications", icon=":material/notifications:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Administrator dashboard", url_path="admin-marketplace", icon=":material/admin_panel_settings:"),
            st.Page(str(app_dir / "app_pages" / "marketplace.py"), title="Transporter portal", url_path="transporter-portal", icon=":material/local_shipping:"),
        ],
        "Transport & economics": [
            st.Page(str(app_dir / "app_pages" / "shipment_tracking.py"), title="Shipment map & tracking", url_path="shipment-tracking", icon=":material/route:", help="Explore order-linked shipment status, regional route anchors, transporter quotes, and delivery history."),
            st.Page(str(app_dir / "app_pages" / "cost_optimization.py"), title="Transporter management", url_path="transporter-management", icon=":material/local_shipping:"),
            st.Page(str(app_dir / "app_pages" / "cost_optimization.py"), title="Add transport quotation", url_path="transport-quotations", icon=":material/request_quote:"),
            st.Page(str(app_dir / "app_pages" / "cost_optimization.py"), title="Cost calculator", url_path="cost-calculator", icon=":material/calculate:"),
            st.Page(str(app_dir / "app_pages" / "cost_optimization.py"), title="Transport comparison", url_path="transport-comparison", icon=":material/compare_arrows:"),
            st.Page(str(app_dir / "app_pages" / "cost_optimization.py"), title="Processing cost analysis", url_path="processing-cost-analysis", icon=":material/factory:"),
            st.Page(str(app_dir / "app_pages" / "cost_optimization.py"), title="Economic viability dashboard", url_path="economic-viability", icon=":material/monitoring:"),
            st.Page(str(app_dir / "app_pages" / "cost_optimization.py"), title="Detailed cost report", url_path="cost-report", icon=":material/description:"),
        ],
        "Pond & environment": [
            st.Page(str(app_dir / "app_pages" / "pond_management.py"), title="Ash Pond Registration", url_path="ash-pond-registration", icon=":material/water_damage:", help="Register pond capacity, starting inventory, site details, and its optional marketplace plant link."),
            st.Page(str(app_dir / "app_pages" / "pond_management.py"), title="Pond Inventory Management", url_path="pond-inventory", icon=":material/inventory_2:", help="Enter daily inflow, outflow, and recovered ash movements and review calculated inventory."),
            st.Page(str(app_dir / "app_pages" / "pond_management.py"), title="Capacity Monitoring Dashboard", url_path="pond-capacity", icon=":material/monitoring:", help="Review inventory-based capacity status, configured alerts, and the recorded inventory trend."),
            st.Page(str(app_dir / "app_pages" / "pond_management.py"), title="Legacy Ash Recovery Assessment", url_path="legacy-ash-recovery", icon=":material/recycling:", help="Estimate recovery economics, compare a Step 6 cost estimate, and route readiness through explicit approval gates."),
            st.Page(str(app_dir / "app_pages" / "pond_management.py"), title="Environmental Inspection Records", url_path="environmental-inspections", icon=":material/fact_check:", help="Record site observations and follow-up actions without treating visual inspection as proof of safety or contamination."),
            st.Page(str(app_dir / "app_pages" / "pond_management.py"), title="Environmental Measurements", url_path="environmental-measurements", icon=":material/science:", help="Record measured environmental values and verify laboratory status against administrator-configured site limits."),
            st.Page(str(app_dir / "app_pages" / "pond_management.py"), title="Alerts and Follow-up Actions", url_path="pond-alerts", icon=":material/notification_important:", help="Review capacity, inspection, measurement, and inventory alerts and document their resolution."),
            st.Page(str(app_dir / "app_pages" / "pond_management.py"), title="Historical Analytics", url_path="pond-analytics", icon=":material/insert_chart:", help="Explore recorded inventory movements, capacity utilisation, recovery economics, inspection history, and open actions."),
        ],
    },
    position="sidebar",
)

with st.sidebar:
    st.title("ASHLOOP", anchor=False)
    st.caption("CIRCULAR MATERIALS INTELLIGENCE")
    st.space("small")
    st.subheader("Platform status")
    connected, status_message = test_connection()
    if connected:
        st.badge("Database online", icon=":material/check_circle:", color="green")
    else:
        st.badge("Database offline", icon=":material/error:", color="red")
        st.caption(status_message)

st.session_state["ashloop_active_page_title"] = page.title
st.caption(":material/recycling: ASHLOOP  /  INDUSTRIAL CIRCULARITY")

# Keep account creation and sign-in as the only public application route.
# All other pages are checked centrally so legacy pages cannot be opened directly.
if page.title != "Marketplace home":
    from database.connection import SessionLocal
    from database.marketplace_models import MarketplaceUser

    with SessionLocal() as auth_session:
        active_user_id = st.session_state.get("market_user_id")
        active_user = auth_session.get(MarketplaceUser, active_user_id) if active_user_id else None
    if active_user is None:
        st.warning("Sign in or create an account to access ASHLOOP modules.")
        st.page_link(str(app_dir / "app_pages" / "marketplace.py"), label="Go to sign in", icon=":material/login:")
        st.stop()

page.run()
