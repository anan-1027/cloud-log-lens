"""Incident Explorer - browse, inspect and manage detected incidents."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from dashboard import config, theme
from dashboard.api_client import ApiClient, ApiError

st.set_page_config(
    page_title="CloudLog Lens | Incident Explorer",
    page_icon="🔎",
    layout="wide",
    initial_sidebar_state="expanded",
)
theme.inject_theme()
client = ApiClient()

theme.page_header(
    "Incident Explorer",
    "Investigate detections with their supporting log evidence, timeline and "
    "probable cause. Correlation is labelled as such - the engine never claims "
    "root-cause certainty.",
)

# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### Incident filters")
    severity = st.selectbox("Severity", ["All", "CRITICAL", "HIGH", "MEDIUM", "LOW"])
    status = st.selectbox("Status", ["All", "OPEN", "ACKNOWLEDGED", "RESOLVED"])
    service_filter = st.selectbox("Service", ["All", "auth-service", "payment-service", "api-gateway"])
    window = st.selectbox(
        "Detected within",
        ["Last hour", "Last 6 hours", "Last 24 hours", "Last 7 days", "All time"],
        index=2,
    )
    if st.button("↻ Refresh now", width="stretch"):
        st.rerun()

WINDOW_MINUTES = {
    "Last hour": 60,
    "Last 6 hours": 360,
    "Last 24 hours": 1440,
    "Last 7 days": 10080,
    "All time": 0,
}
minutes = WINDOW_MINUTES[window]
start_iso = None
if minutes:
    start_iso = (
        (datetime.now(timezone.utc) - timedelta(minutes=minutes))
        .isoformat()
        .replace("+00:00", "Z")
    )

try:
    page_result = client.incidents(
        severity=None if severity == "All" else severity,
        status=None if status == "All" else status,
        service=None if service_filter == "All" else service_filter,
        start=start_iso,
        page=1,
        page_size=100,
    )
except ApiError as exc:
    st.error(f"**Could not load incidents:** {exc}")
    st.stop()

items = page_result.get("items", [])
total = page_result.get("total", 0)

st.caption(f"**{total:,}** incident(s) match the current filters.")

if not items:
    theme.empty_state(
        "No incidents match the current filters.",
        "Run a failure experiment from the Failure Simulation Lab, or generate normal "
        "traffic and let the detection engine work.",
    )
    st.stop()

# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------
list_df = pd.DataFrame(
    [
        {
            "ID": i["id"],
            "Severity": i["severity"],
            "Status": i["status"],
            "Service": i["affected_service"],
            "Category": i["category"],
            "First seen (UTC)": i["first_seen_at"],
            "Detected (UTC)": i["detected_at"],
            "Events": i["related_event_count"],
            "Title": i["title"],
        }
        for i in items
    ]
)
st.dataframe(list_df, width="stretch", hide_index=True, height=320)

# ---------------------------------------------------------------------------
# Detail
# ---------------------------------------------------------------------------
st.markdown("#### Investigate an incident")
options = [f"#{i['id']} — {i['title']}" for i in items]
choice = st.selectbox("Incident", options)
incident_id = int(choice.split(" ")[0].lstrip("#"))

try:
    detail = client.incident(incident_id)
    timeline = client.incident_timeline(incident_id)
except ApiError as exc:
    st.error(f"Could not load incident #{incident_id}: {exc}")
    st.stop()

# --- header ---------------------------------------------------------------
sev_color = theme.SEVERITY_COLORS.get(detail["severity"], theme.MUTED)
status_color = theme.STATUS_COLORS.get(detail["status"], theme.MUTED)
st.markdown(
    f'<div class="cl-card">'
    f'<div class="cl-title">#{detail["id"]} — {detail["title"]} '
    f'<span class="cl-badge" style="color:{sev_color};border-color:{sev_color}">{detail["severity"]}</span>'
    f'<span class="cl-badge" style="color:{status_color};border-color:{status_color}">{detail["status"]}</span>'
    f'</div>'
    f'<div class="cl-subtitle">{detail["description"]}</div></div>',
    unsafe_allow_html=True,
)

# --- actions --------------------------------------------------------------
act1, act2, act3 = st.columns(3)
with act1:
    if st.button("✅ Acknowledge", disabled=detail["status"] != "OPEN", width="stretch"):
        try:
            client.update_incident(incident_id, "ACKNOWLEDGED")
            st.success("Incident acknowledged.")
            st.rerun()
        except ApiError as exc:
            st.error(exc)
with act2:
    if st.button(
        "🏁 Resolve",
        disabled=detail["status"] == "RESOLVED",
        width="stretch",
    ):
        try:
            client.update_incident(incident_id, "RESOLVED")
            st.success("Incident resolved.")
            st.rerun()
        except ApiError as exc:
            st.error(exc)
with act3:
    if st.button("↩ Re-open", disabled=detail["status"] != "RESOLVED", width="stretch"):
        try:
            client.update_incident(incident_id, "OPEN")
            st.success("Incident re-opened.")
            st.rerun()
        except ApiError as exc:
            st.error(exc)

# --- facts ----------------------------------------------------------------
left, middle, right = st.columns([1.2, 1.2, 1.6])

with left:
    st.markdown("#### Facts")
    st.markdown(f"**Affected service:** `{detail['affected_service']}`")
    st.markdown(f"**Category:** `{detail['category']}`")
    st.markdown(f"**Detection method:** `{detail['detection_method']}`")
    st.markdown(f"**Related events:** {detail['related_event_count']}")
    st.markdown(f"**Simulation ID:** `{detail['simulation_id'] or '—'}`")

with middle:
    st.markdown("#### Timestamps (UTC)")
    st.markdown(f"**First seen:** {detail['first_seen_at']}")
    st.markdown(f"**Detected:** {detail['detected_at']}")
    st.markdown(f"**Acknowledged:** {detail['acknowledged_at'] or '—'}")
    st.markdown(f"**Resolved:** {detail['resolved_at'] or '—'}")

with right:
    st.markdown("#### Probable cause")
    st.caption(detail.get("probable_cause") or "Not recorded.")
    st.markdown("#### Suggested investigation actions")
    for action in detail.get("suggested_actions", []):
        st.markdown(f"- {action}")

# --- notification status ---------------------------------------------------
st.markdown("#### Discord notification status")
alerts = detail.get("alerts", [])
if alerts:
    alert_df = pd.DataFrame(
        [
            {
                "ID": a["id"],
                "Channel": a["notification_channel"],
                "Status": a["notification_status"],
                "Sent (UTC)": a["sent_at"] or "—",
                "Error": a["error_message"] or "—",
            }
            for a in alerts
        ]
    )
    st.dataframe(alert_df, width="stretch", hide_index=True)
    if all(a["notification_status"] == "DISABLED" for a in alerts):
        theme.note(
            "Discord is <b>disabled</b> because <code>DISCORD_WEBHOOK_URL</code> is not "
            "configured. The platform keeps working and still records the alert attempt."
        )
else:
    theme.empty_state("No notification attempts recorded for this incident.")

# --- evidence --------------------------------------------------------------
tabs = st.tabs(["Supporting logs", "Timeline", "Related traces"])

with tabs[0]:
    logs = detail.get("supporting_logs", [])
    if logs:
        log_df = pd.DataFrame(
            [
                {
                    "ID": l["id"],
                    "Time (UTC)": l["timestamp"],
                    "Service": l["service_name"],
                    "Level": l["log_level"],
                    "Latency (ms)": l["response_time_ms"],
                    "Trace ID": l["trace_id"],
                    "Message": l["message"],
                }
                for l in logs
            ]
        )
        st.dataframe(log_df, width="stretch", hide_index=True, height=360)
        st.caption(
            "Evidence is capped; the engine stores only the records that triggered detection."
        )
    else:
        theme.empty_state("No evidence logs linked.")

with tabs[1]:
    events = timeline.get("events", [])
    if events:
        tl_df = pd.DataFrame(
            [
                {
                    "Time (UTC)": e["timestamp"],
                    "Event": e["event_type"],
                    "Description": e["description"],
                    "Log ID": e["log_id"] or "",
                }
                for e in events
            ]
        )
        st.dataframe(tl_df, width="stretch", hide_index=True, height=420)
    else:
        theme.empty_state("No timeline events recorded.")

with tabs[2]:
    traces = detail.get("related_trace_ids", [])
    if traces:
        st.markdown(
            "Traces shared by the evidence logs - open one in your tracing tool to "
            "follow the request path:"
        )
        for trace in traces:
            st.code(trace, language=None)
    else:
        theme.empty_state("No trace IDs attached to this incident.")
