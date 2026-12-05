"""CloudLog Lens - Executive Overview (home page).

High level counters, service health, error trends and recent incidents.
Every value is fetched live from the backend API; nothing is hardcoded.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dashboard import config, theme
from dashboard.api_client import ApiClient, ApiError
from dashboard.sample_data import build_sample_logs

st.set_page_config(
    page_title="CloudLog Lens | Executive Overview",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

theme.inject_theme()
client = ApiClient()


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _metric(label: str, value, delta: str = "", help_text: str = "") -> None:
    st.metric(label=label, value=value, delta=delta or None, help=help_text or None)


def _render_health_bar(health: dict) -> None:
    """Small API/database status strip under the header."""
    db = health.get("database", "unknown")
    status = health.get("status", "unknown")
    color = theme.GREEN if status == "ok" else theme.RED
    st.markdown(
        f'<div class="cl-badge" style="border-color:{color};color:{color}">'
        f'API {status.upper()}</div>'
        f'<div class="cl-badge">DB {db.upper()}</div>'
        f'<div class="cl-badge">v{health.get("version", "-")}</div>'
        f'<div class="cl-badge">{health.get("environment", "-")}</div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Sidebar controls
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown(f"### {config.APP_NAME}")
    st.caption(config.TAGLINE)
    st.divider()

    refresh_label = st.selectbox("Auto refresh", list(config.REFRESH_INTERVALS.keys()), index=0)
    refresh_seconds = config.REFRESH_INTERVALS[refresh_label]

    if st.button("↻ Refresh now", width="stretch"):
        st.rerun()

    st.divider()
    st.caption(f"Backend: `{config.API_URL}`")
    auto_refresh_note = (
        "Auto refresh is ON - the page reloads every "
        f"{refresh_label.lower()}."
        if refresh_seconds
        else "Auto refresh is off. Use **Refresh now** or the sidebar button."
    )
    st.caption(auto_refresh_note)

# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------
theme.page_header(
    "Executive Overview",
    "Live health of the monitored services, incidents and running experiments.",
)

try:
    health = client.health()
except ApiError as exc:
    st.error(f"**Backend unavailable:** {exc}")
    st.info(
        "Start the stack with `docker compose up --build`, then open "
        f"`{config.API_URL}/docs` to confirm the API is running."
    )
    st.stop()

_render_health_bar(health)

try:
    overview = client.overview()
except ApiError as exc:
    st.error(f"**Could not load metrics:** {exc}")
    st.stop()

total_logs = overview.get("total_logs", 0)

if total_logs == 0:
    theme.empty_state(
        "No log data yet.",
        "Start the Docker simulator, run `python simulator/generate_logs.py`, "
        "or use the button below to send a small batch of sample traffic.",
    )
    if st.button("⚡ Generate sample traffic", type="primary"):
        try:
            client.send_logs(build_sample_logs(30))
            st.success("Sample traffic sent. Refresh to see it.")
            time.sleep(1)
            st.rerun()
        except ApiError as exc:
            st.error(f"Could not send sample traffic: {exc}")
    st.stop()

# ---------------------------------------------------------------------------
# KPI row
# ---------------------------------------------------------------------------
col1, col2, col3, col4, col5 = st.columns(5)
with col1:
    _metric("Total log events", f"{overview['total_logs']:,}")
with col2:
    _metric(
        "Current ERROR count",
        f"{overview['error_count']:,}",
        help_text="All ERROR level records currently stored.",
    )
with col3:
    _metric("Open incidents", f"{overview['open_incidents']:,}")
with col4:
    _metric("Resolved incidents", f"{overview['resolved_incidents']:,}")
with col5:
    _metric("Active simulations", f"{overview['active_simulations']:,}")

st.write("")

# ---------------------------------------------------------------------------
# Service health
# ---------------------------------------------------------------------------
left, right = st.columns([3, 2])

with left:
    st.markdown("#### Service health")
    services = overview.get("services", [])
    if services:
        rows = []
        for svc in services:
            rows.append(
                {
                    "Service": svc["service_name"],
                    "Health": svc["status"],
                    "Logs": svc["total_logs"],
                    "INFO": svc["info_count"],
                    "WARN": svc["warn_count"],
                    "ERROR": svc["error_count"],
                    "Error rate": f"{svc['error_rate'] * 100:.1f}%",
                    "Avg latency (ms)": svc["avg_response_time_ms"] or "-",
                    "Max latency (ms)": svc["max_response_time_ms"] or "-",
                    "Open incidents": svc["open_incidents"],
                }
            )
        df = pd.DataFrame(rows)
        st.dataframe(df, width="stretch", hide_index=True, height=264)
    else:
        theme.empty_state("No services have reported yet.")

    st.markdown("#### Error trend over time")
    try:
        timeline = client.timeline()
        points = timeline.get("points", [])
        if points:
            trend = pd.DataFrame(points)
            trend["bucket"] = pd.to_datetime(trend["bucket"])
            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=trend["bucket"],
                    y=trend["total_logs"],
                    name="All logs",
                    mode="lines",
                    line=dict(color=theme.BLUE, width=2),
                    fill="tozeroy",
                    fillcolor="rgba(56,189,248,0.10)",
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=trend["bucket"],
                    y=trend["error_logs"],
                    name="Errors",
                    mode="lines",
                    line=dict(color=theme.RED, width=2),
                    fill="tozeroy",
                    fillcolor="rgba(248,113,113,0.12)",
                )
            )
            layout = theme.chart_layout(320)
            layout["title"] = {"text": f"Log volume ({timeline.get('granularity', '')} buckets)", "font": {"color": theme.TEXT, "size": 14}}
            layout["hovermode"] = "x unified"
            fig.update_layout(**layout)
            st.plotly_chart(fig, width="stretch")
        else:
            theme.empty_state("No log activity in the selected window.")
    except ApiError as exc:
        st.error(f"Could not load the error trend: {exc}")

with right:
    st.markdown("#### Log distribution by severity")
    severity_fig = px.pie(
        names=["INFO", "WARN", "ERROR"],
        values=[overview["info_count"], overview["warn_count"], overview["error_count"]],
        color=["INFO", "WARN", "ERROR"],
        color_discrete_map=theme.LEVEL_COLORS,
        hole=0.62,
    )
    severity_fig.update_traces(textposition="inside", textinfo="percent+label")
    severity_fig.update_layout(**theme.chart_layout(300))
    st.plotly_chart(severity_fig, width="stretch")

    st.markdown("#### Service-wise error comparison")
    if services:
        err_df = pd.DataFrame(
            [
                {"Service": svc["service_name"], "ERROR": svc["error_count"], "WARN": svc["warn_count"]}
                for svc in services
            ]
        )
        bar_fig = go.Figure()
        bar_fig.add_trace(
            go.Bar(x=err_df["Service"], y=err_df["ERROR"], name="ERROR", marker_color=theme.RED)
        )
        bar_fig.add_trace(
            go.Bar(x=err_df["Service"], y=err_df["WARN"], name="WARN", marker_color=theme.ACCENT)
        )
        bar_fig.update_layout(**theme.chart_layout(300), barmode="group")
        st.plotly_chart(bar_fig, width="stretch")
    else:
        theme.empty_state("No service data yet.")

# ---------------------------------------------------------------------------
# Recent incidents
# ---------------------------------------------------------------------------
st.markdown("#### Recent incidents")
try:
    recent = client.incidents(page=1, page_size=8)
    items = recent.get("items", [])
    if items:
        inc_df = pd.DataFrame(
            [
                {
                    "ID": i["id"],
                    "Severity": i["severity"],
                    "Service": i["affected_service"],
                    "Category": i["category"],
                    "Status": i["status"],
                    "Detected (UTC)": i["detected_at"],
                    "Events": i["related_event_count"],
                    "Title": i["title"],
                }
                for i in items
            ]
        )
        st.dataframe(inc_df, width="stretch", hide_index=True, height=300)
        st.caption("Open the **Incident Explorer** page for full evidence and timelines.")
    else:
        theme.empty_state("No incidents detected yet.", "The detection engine is running and watching every ingested log.")
except ApiError as exc:
    st.error(f"Could not load recent incidents: {exc}")

# ---------------------------------------------------------------------------
# Auto refresh
# ---------------------------------------------------------------------------
if refresh_seconds:
    st.write("")
    st.caption(f"⏱ Next automatic refresh in {refresh_seconds}s ...")
    time.sleep(refresh_seconds)
    st.rerun()
