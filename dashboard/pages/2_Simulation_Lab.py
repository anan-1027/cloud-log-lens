"""Failure Simulation Lab - the core product feature.

Start a controlled failure experiment, watch detection happen in real time,
stop it and verify recovery through normal traffic.
"""
from __future__ import annotations

import time

import pandas as pd
import streamlit as st

from dashboard import config, theme
from dashboard.api_client import ApiClient, ApiError

st.set_page_config(
    page_title="CloudLog Lens | Failure Simulation Lab",
    page_icon="🧪",
    layout="wide",
    initial_sidebar_state="expanded",
)
theme.inject_theme()
client = ApiClient()

SEVERITY_HELP = {
    "CRITICAL": "Service-affecting failure expected.",
    "HIGH": "Significant degradation expected.",
    "MEDIUM": "Noticeable but limited impact.",
    "LOW": "Minor impact.",
}

theme.page_header(
    "Failure Simulation & Recovery Lab",
    "Simulate a controlled failure, watch the detection engine respond, then stop the "
    "experiment and let the platform verify recovery with normal traffic.",
    badge="SAFE • SYNTHETIC ONLY",
)
theme.note(
    "Experiments generate <b>synthetic log events only</b>. No process is terminated, "
    "no network interface is blocked and no real database is damaged."
)

try:
    scenarios = client.scenarios()
    simulations = client.simulations(limit=30)
except ApiError as exc:
    st.error(f"**Could not reach the backend:** {exc}")
    st.stop()

active = next((s for s in simulations if s["status"] in ("RUNNING", "STOPPING")), None)

# ---------------------------------------------------------------------------
# Live experiment panel
# ---------------------------------------------------------------------------
if active is not None:
    st.markdown("#### 🧪 Experiment in progress")
    try:
        detail = client.simulation(active["id"])
    except ApiError as exc:
        st.error(f"Could not load experiment #{active['id']}: {exc}")
        st.stop()

    status = detail["status"]
    badge = theme.STATUS_COLORS.get(status, theme.MUTED)
    st.markdown(
        f'<div class="cl-card">'
        f'<div class="cl-title">#{detail["id"]} — {detail["scenario_name"]} '
        f'<span class="cl-badge" style="color:{badge};border-color:{badge}">{status}</span>'
        f'<span class="cl-badge" style="color:{theme.STATUS_COLORS.get(detail["recovery_status"], theme.MUTED)}">'
        f'RECOVERY: {detail["recovery_status"]}</span></div>'
        f'<div class="cl-subtitle">Target: <b>{detail["target_service"]}</b> • '
        f'Started (UTC): <b>{detail["started_at"]}</b> • '
        f'Severity: <b>{detail["severity"]}</b></div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Generated events", f"{detail['generated_log_count']:,}")
    c2.metric("Linked incidents", len(detail.get("incidents", [])))
    c3.metric("Duration (s)", (detail.get("configuration_json") or {}).get("duration_seconds", "-"))
    c4.metric("Recovery", detail["recovery_status"])

    st.markdown("**Expected detection condition**")
    st.code(detail["expected_detection_condition"], language=None)

    # Detection progress
    linked = detail.get("incidents", [])
    expected_category = next(
        (s["category"] for s in scenarios if s["key"] == detail.get("scenario_key")), None
    )
    detected = [i for i in linked if expected_category and i["category"] == expected_category]
    if detected:
        st.success(
            f"✅ Detection confirmed: {len(detected)} matching incident(s) raised — "
            f"{detected[0]['title']}"
        )
    else:
        st.info(
            "⏳ Waiting for the detection engine to cross the threshold. "
            "The failure events start after a short healthy warm-up."
        )

    if status == "STOPPING":
        st.warning(
            "Experiment stopped — generating normal traffic and verifying that the "
            "failure condition has cleared ..."
        )

    # Related log events
    st.markdown("#### Live simulation activity")
    try:
        sim_logs = client.logs(simulation_id=detail["id"], page=1, page_size=25)
        if sim_logs["items"]:
            log_df = pd.DataFrame(
                [
                    {
                        "Time (UTC)": i["timestamp"],
                        "Service": i["service_name"],
                        "Level": i["log_level"],
                        "Latency (ms)": i["response_time_ms"],
                        "Message": i["message"],
                        "Trace ID": i["trace_id"],
                    }
                    for i in sim_logs["items"]
                ]
            )
            st.dataframe(log_df, width="stretch", hide_index=True, height=320)
            st.caption(f"{sim_logs['total']:,} log records attributed to this experiment.")
        else:
            theme.empty_state("No events generated yet - the warm-up period is still running.")
    except ApiError as exc:
        st.error(f"Could not load simulation activity: {exc}")

    # Related incidents
    if linked:
        st.markdown("#### Incidents raised by this experiment")
        inc_df = pd.DataFrame(
            [
                {
                    "ID": i["id"],
                    "Severity": i["severity"],
                    "Category": i["category"],
                    "Service": i["affected_service"],
                    "Status": i["status"],
                    "Detected (UTC)": i["detected_at"],
                    "Events": i["related_event_count"],
                }
                for i in linked
            ]
        )
        st.dataframe(inc_df, width="stretch", hide_index=True)

    # Controls
    st.divider()
    stop_col, hint_col = st.columns([1, 3])
    with stop_col:
        if st.button("⏹ Stop experiment", type="primary", width="stretch"):
            try:
                client.stop_simulation(detail["id"])
                st.success("Stop requested. Recovery verification has started.")
                time.sleep(2)
                st.rerun()
            except ApiError as exc:
                st.error(f"Could not stop the experiment: {exc}")
    with hint_col:
        st.caption(
            "Stopping does not claim recovery on its own: the platform keeps emitting "
            "normal traffic and only marks recovery as VERIFIED once the failure "
            "signature stays below its threshold."
        )

    st.caption("Status refreshes every 5 seconds ...")
    time.sleep(5)
    st.rerun()

# ---------------------------------------------------------------------------
# Start a new experiment
# ---------------------------------------------------------------------------
st.markdown("#### Start a new experiment")

if not scenarios:
    theme.empty_state("No scenarios are available.")
    st.stop()

names = [f"{s['name']}" for s in scenarios]
selected_name = st.selectbox("Scenario", names)
scenario = next(s for s in scenarios if s["name"] == selected_name)

info_left, info_right = st.columns([3, 2])
with info_left:
    st.markdown(f"**{scenario['name']}** — {scenario['description']}")
    st.markdown(
        f'<span class="cl-badge">Target: {scenario["target_service"]}</span>'
        f'<span class="cl-badge" style="color:{theme.SEVERITY_COLORS.get(scenario["severity"], theme.MUTED)}">'
        f'{scenario["severity"]}</span>'
        f'<span class="cl-badge">{scenario["category"]}</span>',
        unsafe_allow_html=True,
    )
    st.markdown("**Expected detection condition**")
    st.code(scenario["expected_detection_condition"], language=None)
    theme.note(
        "Expected incidents for this scenario: "
        f"<b>{scenario['expected_incident_count']}</b>. Detection rate is measured "
        "against this value."
    )

with info_right:
    duration = st.slider(
        "Duration (seconds)",
        min_value=15,
        max_value=300,
        value=int(scenario.get("default_duration_seconds", 90)),
        step=15,
        help="How long failure events are emitted before automatic recovery verification.",
    )
    environment = st.text_input("Environment label", value="simulation")
    target_service = None
    if scenario.get("configurable_target"):
        target_service = st.selectbox(
            "Target service",
            ["api-gateway", "auth-service", "payment-service"],
            index=0,
            help="This scenario lets you pick which service misbehaves.",
        )

    start_disabled = active is not None
    if st.button(
        "🚀 Start experiment",
        type="primary",
        disabled=start_disabled,
        width="stretch",
    ):
        try:
            created = client.start_simulation(
                scenario["key"],
                duration_seconds=duration,
                target_service=target_service,
                environment=environment or "simulation",
            )
            st.success(f"Experiment #{created['id']} started.")
            time.sleep(1)
            st.rerun()
        except ApiError as exc:
            st.error(f"Could not start the experiment: {exc}")

    if start_disabled:
        st.info("Stop the running experiment before starting another one.")

# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------
st.markdown("#### Experiment history")
finished = [s for s in simulations if s["status"] not in ("RUNNING", "STOPPING")]
if finished:
    hist_df = pd.DataFrame(
        [
            {
                "ID": s["id"],
                "Scenario": s["scenario_name"],
                "Target": s["target_service"],
                "Status": s["status"],
                "Recovery": s["recovery_status"],
                "Started (UTC)": s["started_at"],
                "Stopped (UTC)": s["stopped_at"],
                "Events": s["generated_log_count"],
            }
            for s in finished
        ]
    )
    st.dataframe(hist_df, width="stretch", hide_index=True, height=280)
    st.caption("Open the **Experiment Reports** page for MTTD / MTTR analysis.")
else:
    theme.empty_state(
        "No experiments have been run yet.",
        "Pick a scenario above and press **Start experiment** to see detection and recovery metrics.",
    )
