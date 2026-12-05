"""Experiment Reports - detection and recovery performance analysis."""
from __future__ import annotations

import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import config, theme
from dashboard.api_client import ApiClient, ApiError

st.set_page_config(
    page_title="CloudLog Lens | Experiment Reports",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)
theme.inject_theme()
client = ApiClient()

theme.page_header(
    "Experiment Reports",
    "Detection and recovery performance derived from real recorded timestamps.",
)

st.markdown(
    """
<div class="cl-card">
<div class="cl-section">Metric definitions</div>
<div class="cl-subtitle">
<b>MTTD</b> = incident <code>detected_at</code> − simulation <code>started_at</code>.<br/>
<b>MTTR</b> (experiment-specific) = <code>verified_recovery_at</code> − simulation
<code>started_at</code>. Stopping alone never counts as recovery: the platform keeps
emitting normal traffic and only records recovery once the failure signature is back
below its threshold.<br/>
<b>Detection rate</b> = detected expected incidents ÷ expected incidents × 100.<br/>
<b>False positives</b> = incidents raised by baseline traffic (not linked to the
injected failure) while the experiment was running.
</div>
</div>
""",
    unsafe_allow_html=True,
)

try:
    summary = client.experiments()
    simulations = client.simulations(limit=50)
except ApiError as exc:
    st.error(f"**Could not load experiment data:** {exc}")
    st.stop()

# ---------------------------------------------------------------------------
# Aggregate KPI row
# ---------------------------------------------------------------------------
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Experiments", summary.get("total_experiments", 0))
c2.metric(
    "Avg MTTD",
    f"{summary['avg_mttd_seconds']:.1f} s" if summary.get("avg_mttd_seconds") is not None else "—",
    help="Mean time to detect, measured from simulation start to incident detection.",
)
c3.metric(
    "Avg MTTR",
    f"{summary['avg_mttr_seconds']:.1f} s" if summary.get("avg_mttr_seconds") is not None else "—",
    help="Mean time to verified recovery, measured from simulation start.",
)
c4.metric(
    "Avg detection rate",
    f"{summary['avg_detection_rate']:.1f} %" if summary.get("avg_detection_rate") is not None else "—",
)
c5.metric("False positives", summary.get("total_false_positives", 0))

st.caption(
    f"Recovery verified in **{summary.get('recovery_verified_count', 0)}** of "
    f"**{summary.get('total_experiments', 0)}** experiments."
)

if not summary.get("total_experiments"):
    theme.empty_state(
        "No finished experiments yet.",
        "Run a scenario from the Failure Simulation Lab, stop it, and return here "
        "once recovery verification completes.",
    )
    st.stop()

# ---------------------------------------------------------------------------
# Per-experiment history (with derived results)
# ---------------------------------------------------------------------------
history_rows = []
for sim in simulations:
    if sim["status"] in ("RUNNING", "STOPPING"):
        history_rows.append(
            {
                "ID": sim["id"],
                "Scenario": sim["scenario_name"],
                "Target": sim["target_service"],
                "Status": sim["status"],
                "Recovery": sim["recovery_status"],
                "Started (UTC)": sim["started_at"],
                "Stopped (UTC)": sim["stopped_at"] or "—",
                "Events": sim["generated_log_count"],
                "MTTD (s)": "—",
                "MTTR (s)": "—",
                "Detection %": "—",
                "Expected": "—",
                "Detected": "—",
                "False positives": "—",
                "Experiment status": "IN PROGRESS",
            }
        )
        continue
    try:
        result = client.simulation_results(sim["id"])
    except ApiError:
        continue
    history_rows.append(
        {
            "ID": sim["id"],
            "Scenario": sim["scenario_name"],
            "Target": sim["target_service"],
            "Status": sim["status"],
            "Recovery": sim["recovery_status"],
            "Started (UTC)": sim["started_at"],
            "Stopped (UTC)": sim["stopped_at"] or "—",
            "Events": sim["generated_log_count"],
            "MTTD (s)": result.get("detection_time_seconds"),
            "MTTR (s)": result.get("recovery_time_seconds"),
            "Detection %": result.get("detection_rate"),
            "Expected": result.get("expected_incident_count"),
            "Detected": result.get("detected_incident_count"),
            "False positives": result.get("false_positive_count"),
            "Experiment status": result.get("experiment_status"),
        }
    )

history_df = pd.DataFrame(history_rows)

st.markdown("#### Experiment history")
st.dataframe(history_df, width="stretch", hide_index=True, height=340)

csv_bytes = history_df.to_csv(index=False).encode("utf-8")
st.download_button(
    "⬇ Download experiment history (CSV)",
    data=csv_bytes,
    file_name="cloudlog_experiments.csv",
    mime="text/csv",
)

# ---------------------------------------------------------------------------
# Scenario comparison
# ---------------------------------------------------------------------------
st.markdown("#### Scenario-wise comparison")
by_scenario = summary.get("by_scenario", [])

left, right = st.columns(2)

with left:
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="MTTD (s)",
            x=[r["scenario_name"] for r in by_scenario],
            y=[r["avg_detection_time_seconds"] or 0 for r in by_scenario],
            marker_color=theme.BLUE,
        )
    )
    fig.add_trace(
        go.Bar(
            name="MTTR (s)",
            x=[r["scenario_name"] for r in by_scenario],
            y=[r["avg_recovery_time_seconds"] or 0 for r in by_scenario],
            marker_color=theme.ACCENT,
        )
    )
    layout = theme.chart_layout(360)
    layout["title"] = {"text": "Average detection & recovery time (seconds)", "font": {"color": theme.TEXT, "size": 14}}
    layout["barmode"] = "group"
    layout["xaxis"]["tickangle"] = -20
    fig.update_layout(**layout)
    st.plotly_chart(fig, width="stretch")

with right:
    fig2 = go.Figure()
    fig2.add_trace(
        go.Bar(
            name="Detection rate (%)",
            x=[r["scenario_name"] for r in by_scenario],
            y=[r["avg_detection_rate"] or 0 for r in by_scenario],
            marker_color=theme.GREEN,
        )
    )
    fig2.add_trace(
        go.Bar(
            name="False positives",
            x=[r["scenario_name"] for r in by_scenario],
            y=[r["total_false_positives"] for r in by_scenario],
            marker_color=theme.RED,
        )
    )
    layout2 = theme.chart_layout(360)
    layout2["title"] = {"text": "Detection rate vs false positives", "font": {"color": theme.TEXT, "size": 14}}
    layout2["barmode"] = "group"
    layout2["xaxis"]["tickangle"] = -20
    fig2.update_layout(**layout2)
    st.plotly_chart(fig2, width="stretch")

# ---------------------------------------------------------------------------
# Scenario table + downloadable summary
# ---------------------------------------------------------------------------
st.markdown("#### Aggregated results by scenario")
scenario_df = pd.DataFrame(
    [
        {
            "Scenario": r["scenario_name"],
            "Runs": r["experiment_count"],
            "Avg MTTD (s)": r["avg_detection_time_seconds"],
            "Avg MTTR (s)": r["avg_recovery_time_seconds"],
            "Avg detection %": r["avg_detection_rate"],
            "False positives": r["total_false_positives"],
            "Recovery verified": f"{r['recovery_verified_count']}/{r['experiment_count']}",
        }
        for r in by_scenario
    ]
)
st.dataframe(scenario_df, width="stretch", hide_index=True)

summary_payload = {
    "project": "CloudLog Lens",
    "generated_from": config.API_URL,
    "definitions": {
        "MTTD": "incident.detected_at - simulation.started_at",
        "MTTR": "simulation.verified_recovery_at - simulation.started_at (experiment-specific)",
        "detection_rate": "detected expected incidents / expected incidents * 100",
        "false_positives": "baseline incidents raised during the experiment window "
        "and not linked to the injected failure",
    },
    "aggregates": summary,
    "experiments": history_df.to_dict(orient="records"),
}
st.download_button(
    "⬇ Download experiment summary (JSON)",
    data=json.dumps(summary_payload, indent=2, default=str),
    file_name="cloudlog_experiment_summary.json",
    mime="application/json",
)

theme.note(
    "All values are computed from timestamps recorded in the database. Nothing on this "
    "page is hardcoded or simulated for display."
)
