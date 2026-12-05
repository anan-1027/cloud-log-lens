"""Shared visual theme for the CloudLog Lens dashboard.

A restrained dark navy / slate palette with a single amber accent keeps the
interface professional without heavy decoration.
"""
from __future__ import annotations

from typing import Any

# Palette ------------------------------------------------------------------
BG = "#0B1220"          # deep navy page background
PANEL = "#111C33"       # card background
PANEL_ALT = "#0E1729"   # table row alt
BORDER = "#1E2C4A"      # hairline borders
TEXT = "#E2E8F0"        # primary text
MUTED = "#94A3B8"       # secondary text
ACCENT = "#F59E0B"      # amber accent
BLUE = "#38BDF8"        # info / links
GREEN = "#34D399"       # healthy
ORANGE = "#FB923C"      # warning
RED = "#F87171"         # critical

SEVERITY_COLORS = {
    "LOW": MUTED,
    "MEDIUM": ACCENT,
    "HIGH": ORANGE,
    "CRITICAL": RED,
}

STATUS_COLORS = {
    "OPEN": RED,
    "ACKNOWLEDGED": ACCENT,
    "RESOLVED": GREEN,
    "RUNNING": BLUE,
    "STOPPING": ACCENT,
    "STOPPED": MUTED,
    "FAILED": RED,
    "PENDING": MUTED,
    "VERIFIED": GREEN,
}

HEALTH_COLORS = {
    "HEALTHY": GREEN,
    "DEGRADED": ACCENT,
    "UNHEALTHY": RED,
    "IDLE": MUTED,
}

LEVEL_COLORS = {
    "INFO": BLUE,
    "WARN": ACCENT,
    "ERROR": RED,
}

PAGE_CSS = f"""
<style>
    .stApp {{
        background-color: {BG};
        color: {TEXT};
    }}
    section[data-testid="stSidebar"] {{
        background-color: #0A1020;
        border-right: 1px solid {BORDER};
    }}
    html, body, [class*="css"] {{
        font-family: "Segoe UI", "Inter", system-ui, -apple-system, sans-serif;
    }}
    h1, h2, h3, h4 {{
        color: {TEXT};
        letter-spacing: -0.01em;
        font-weight: 600;
    }}
    p, li, label, .stMarkdown {{
        color: {TEXT};
    }}
    [data-testid="stMetric"] {{
        background: linear-gradient(180deg, {PANEL} 0%, {PANEL_ALT} 100%);
        border: 1px solid {BORDER};
        border-radius: 12px;
        padding: 16px 18px;
    }}
    [data-testid="stMetricLabel"] {{ color: {MUTED} !important; font-size: 0.82rem !important; }}
    [data-testid="stMetricValue"] {{ color: {TEXT} !important; font-weight: 600 !important; }}
    [data-testid="stMetricDelta"] {{ color: {BLUE} !important; }}
    div[data-testid="stExpander"] {{
        background-color: {PANEL};
        border: 1px solid {BORDER};
        border-radius: 10px;
    }}
    [data-testid="stDataFrame"] {{
        border: 1px solid {BORDER};
        border-radius: 10px;
    }}
    .cl-card {{
        background-color: {PANEL};
        border: 1px solid {BORDER};
        border-radius: 12px;
        padding: 18px 20px;
        margin-bottom: 8px;
    }}
    .cl-title {{ font-size: 1.45rem; font-weight: 650; color: {TEXT}; margin-bottom: 2px; }}
    .cl-subtitle {{ font-size: 0.9rem; color: {MUTED}; }}
    .cl-badge {{
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 600;
        letter-spacing: 0.04em;
        border: 1px solid {BORDER};
        background-color: {PANEL_ALT};
        color: {TEXT};
        margin-right: 6px;
    }}
    .cl-note {{
        font-size: 0.8rem;
        color: {MUTED};
        border-left: 3px solid {ACCENT};
        padding-left: 10px;
        margin-top: 6px;
    }}
    .cl-empty {{
        background-color: {PANEL_ALT};
        border: 1px dashed {BORDER};
        border-radius: 10px;
        padding: 26px;
        text-align: center;
        color: {MUTED};
    }}
    .cl-section {{
        font-size: 0.78rem;
        text-transform: uppercase;
        letter-spacing: 0.12em;
        color: {MUTED};
        margin-top: 8px;
        margin-bottom: 4px;
    }}
    .stButton > button {{
        border-radius: 8px;
        border: 1px solid {BORDER};
        background-color: {PANEL};
        color: {TEXT};
        font-weight: 600;
    }}
    .stButton > button:hover {{
        border-color: {ACCENT};
        color: {ACCENT};
    }}
    [data-testid="stTab"] {{
        background-color: {PANEL_ALT};
        border-radius: 8px;
    }}
    hr {{ border-color: {BORDER}; }}
</style>
"""


def inject_theme() -> None:
    """Apply the shared CSS. Safe to call on every page run."""
    import streamlit as st

    st.markdown(PAGE_CSS, unsafe_allow_html=True)


def page_header(title: str, subtitle: str = "", badge: str = "") -> None:
    """Render the standard page heading with an optional status badge."""
    import streamlit as st

    badge_html = f'<span class="cl-badge">{badge}</span>' if badge else ""
    st.markdown(
        f'<div class="cl-card"><div class="cl-title">{title} {badge_html}</div>'
        f'<div class="cl-subtitle">{subtitle}</div></div>',
        unsafe_allow_html=True,
    )


def empty_state(message: str, hint: str = "") -> None:
    """Render a friendly empty state instead of a blank chart."""
    import streamlit as st

    body = f"<div class='cl-empty'><b>{message}</b>"
    if hint:
        body += f"<br/><small>{hint}</small>"
    body += "</div>"
    st.markdown(body, unsafe_allow_html=True)


def note(text: str) -> None:
    """Render a small explanatory footnote."""
    import streamlit as st

    st.markdown(f'<div class="cl-note">{text}</div>', unsafe_allow_html=True)


def chart_layout(height: int = 340) -> dict[str, Any]:
    """Base Plotly layout matching the dashboard theme."""
    return {
        "height": height,
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"color": MUTED, "size": 12},
        "margin": {"l": 40, "r": 20, "t": 40, "b": 40},
        "legend": {"orientation": "h", "y": 1.12, "x": 0},
        "xaxis": {"gridcolor": BORDER, "zerolinecolor": BORDER},
        "yaxis": {"gridcolor": BORDER, "zerolinecolor": BORDER},
        "hoverlabel": {"bgcolor": PANEL, "bordercolor": BORDER, "font": {"color": TEXT}},
    }


def badge_color(kind: str, value: str) -> str:
    """Return a hex colour for a status/severity/level label."""
    table = {"severity": SEVERITY_COLORS, "status": STATUS_COLORS, "level": LEVEL_COLORS, "health": HEALTH_COLORS}
    return table.get(kind, {}).get(value.upper() if isinstance(value, str) else value, MUTED)
