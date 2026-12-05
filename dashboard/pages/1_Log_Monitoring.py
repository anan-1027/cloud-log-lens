"""Log Monitoring - filtered, paginated log explorer."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard import config, theme
from dashboard.api_client import ApiClient, ApiError
from dashboard.sample_data import build_sample_logs

st.set_page_config(
    page_title="CloudLog Lens | Log Monitoring",
    page_icon="📜",
    layout="wide",
    initial_sidebar_state="expanded",
)
theme.inject_theme()
client = ApiClient()

TIME_RANGES = {
    "Last 15 minutes": 15,
    "Last hour": 60,
    "Last 6 hours": 360,
    "Last 24 hours": 1440,
    "Last 7 days": 10080,
    "All time": 0,
}
PAGE_SIZES = [25, 50, 100, 200]

theme.page_header(
    "Log Monitoring",
    "Search and filter the ingested log stream. Pagination is handled by the backend, "
    "so large datasets are never loaded at once.",
)

# ---------------------------------------------------------------------------
# Filters (widget state persists across refreshes)
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### Filters")
    services = ["All services"]
    try:
        services += [svc["service_name"] for svc in client.services()]
    except ApiError:
        st.warning("Could not load the service list.")

    service = st.selectbox("Service", services)
    level = st.selectbox("Severity", ["All levels", "INFO", "WARN", "ERROR"])
    time_label = st.selectbox("Time range", list(TIME_RANGES.keys()), index=1)
    search = st.text_input("Search message", placeholder="e.g. timeout")
    request_id = st.text_input("Request ID", placeholder="req-...")
    trace_id = st.text_input("Trace ID", placeholder="trc-...")
    page_size = st.selectbox("Rows per page", PAGE_SIZES, index=1)
    auto = st.checkbox("Auto refresh (10s)", value=False)
    st.divider()
    if st.button("↻ Refresh now", width="stretch"):
        st.rerun()

if service == "All services":
    service = None
if level == "All levels":
    level = None

minutes = TIME_RANGES[time_label]
start_iso = None
if minutes:
    from datetime import datetime, timedelta, timezone

    start_iso = (
        (datetime.now(timezone.utc) - timedelta(minutes=minutes))
        .isoformat()
        .replace("+00:00", "Z")
    )

if "log_page" not in st.session_state:
    st.session_state.log_page = 1

# Keep pagination inside bounds when filters change.
page = st.session_state.log_page

col_nav1, col_nav2, col_nav3, col_nav4 = st.columns([1, 1, 1, 3])
with col_nav1:
    if st.button("◀ Prev", disabled=page <= 1):
        st.session_state.log_page = max(1, page - 1)
        st.rerun()
with col_nav2:
    st.markdown(f"<div style='text-align:center;padding-top:6px'>Page <b>{page}</b></div>", unsafe_allow_html=True)
with col_nav3:
    if st.button("Next ▶"):
        st.session_state.log_page = page + 1
        st.rerun()

# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------
try:
    result = client.logs(
        service=service,
        log_level=level,
        start=start_iso,
        search=search or None,
        request_id=request_id or None,
        trace_id=trace_id or None,
        page=page,
        page_size=page_size,
    )
except ApiError as exc:
    st.error(f"**Could not load logs:** {exc}")
    st.stop()

total = result.get("total", 0)
items = result.get("items", [])
total_pages = max(1, -(-total // page_size))

# Clamp the page if filters shrank the result set.
if page > total_pages:
    st.session_state.log_page = total_pages
    st.rerun()

st.caption(f"**{total:,}** matching record(s) • showing page {page} of {total_pages}")

if not items:
    if total == 0:
        theme.empty_state(
            "No logs match the current filters.",
            "Widen the time range, clear the search box, or generate sample traffic.",
        )
        if st.button("⚡ Generate sample traffic", type="primary"):
            try:
                client.send_logs(build_sample_logs(30))
                st.success("Sample traffic sent.")
                st.rerun()
            except ApiError as exc:
                st.error(f"Could not send sample traffic: {exc}")
        st.stop()

# ---------------------------------------------------------------------------
# Table
# ---------------------------------------------------------------------------
rows = []
for item in items:
    rows.append(
        {
            "ID": item["id"],
            "Timestamp (UTC)": item["timestamp"],
            "Service": item["service_name"],
            "Level": item["log_level"],
            "Message": item["message"],
            "Latency (ms)": item["response_time_ms"],
            "Request ID": item["request_id"],
            "Trace ID": item["trace_id"],
            "Sim ID": item["simulation_id"],
        }
    )
df = pd.DataFrame(rows)

selection = st.dataframe(
    df,
    width="stretch",
    height=430,
    hide_index=True,
    on_select="rerun",
    selection_mode="single-row",
)

selected_rows = selection.selection.rows if selection else []
if selected_rows:
    chosen = items[selected_rows[0]]
    with st.expander(f"Details for log #{chosen['id']}", expanded=True):
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"**Timestamp:** `{chosen['timestamp']}`")
            st.markdown(f"**Service:** `{chosen['service_name']}`")
            st.markdown(f"**Level:** `{chosen['log_level']}`")
            st.markdown(f"**Latency:** `{chosen['response_time_ms']}` ms")
        with c2:
            st.markdown(f"**Request ID:** `{chosen['request_id']}`")
            st.markdown(f"**Trace ID:** `{chosen['trace_id']}`")
            st.markdown(f"**Environment:** `{chosen['environment']}`")
            st.markdown(f"**Simulation ID:** `{chosen['simulation_id']}`")
        st.markdown(f"**Message:** {chosen['message']}")
        if chosen.get("metadata_json"):
            st.json(chosen["metadata_json"])
        if chosen.get("simulation_id"):
            st.caption(
                f"This record belongs to experiment #{chosen['simulation_id']} - "
                "see the Failure Simulation Lab."
            )
else:
    st.caption("Select a row above to inspect the full record.")

# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
csv = df.to_csv(index=False).encode("utf-8")
st.download_button(
    label="⬇ Export this page as CSV",
    data=csv,
    file_name=f"cloudlog_logs_page{page}.csv",
    mime="text/csv",
)

if auto:
    import time

    time.sleep(10)
    st.rerun()
