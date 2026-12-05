"""Discord webhook notification handling.

The integration is fully optional. When ``DISCORD_WEBHOOK_URL`` is empty the
service records a ``DISABLED`` alert row and returns without contacting the
network, so the platform keeps working without any external dependency.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Optional

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models
from backend.config import settings
from backend.database import utcnow

logger = logging.getLogger(__name__)

_SEVERITY_COLORS = {
    "LOW": 0x9CA3AF,
    "MEDIUM": 0xF59E0B,
    "HIGH": 0xF97316,
    "CRITICAL": 0xEF4444,
}


def _scrub(text: str) -> str:
    """Remove the webhook URL from any text before persisting or logging it."""
    url = settings.discord_webhook_url
    if url:
        text = text.replace(url, "[redacted-webhook]")
    return text


def _build_payload(incident: models.Incident) -> dict:
    """Build the Discord embed payload for an incident."""
    detected = incident.detected_at.isoformat(timespec="seconds") + "Z"
    fields = [
        {"name": "Incident ID", "value": str(incident.id), "inline": True},
        {"name": "Severity", "value": incident.severity, "inline": True},
        {"name": "Affected service", "value": incident.affected_service, "inline": True},
        {"name": "Detection time (UTC)", "value": detected, "inline": True},
        {"name": "Detection method", "value": incident.detection_method, "inline": True},
        {"name": "Related events", "value": str(incident.related_event_count), "inline": True},
    ]
    return {
        "username": "CloudLog Lens",
        "embeds": [
            {
                "title": f"[{incident.severity}] {incident.title}",
                "description": (incident.description or "No description provided.")[:3500],
                "color": _SEVERITY_COLORS.get(incident.severity, 0x64748B),
                "fields": fields,
                "timestamp": detected,
                "footer": {"text": "CloudLog Lens - educational monitoring MVP"},
            }
        ],
    }


def has_recent_alert(db: Session, incident_id: int) -> bool:
    """Return True when this incident must not be notified again.

    * ``DISABLED`` alerts (no webhook configured) always suppress repeats.
    * ``SENT`` alerts suppress repeats inside the configured cooldown window.
    * ``FAILED`` alerts may be retried.
    """
    rows = list(
        db.execute(select(models.Alert).where(models.Alert.incident_id == incident_id)).scalars()
    )
    if not rows:
        return False

    cutoff = utcnow() - timedelta(seconds=settings.alert_cooldown_seconds)
    for row in rows:
        if row.notification_status == "DISABLED":
            return True
        if row.notification_status == "SENT" and row.sent_at and row.sent_at >= cutoff:
            return True
    return False


def notify_incident(db: Session, incident: models.Incident) -> Optional[models.Alert]:
    """Send (or record) a notification for a newly created incident.

    Never raises: Discord outages must not break log ingestion.
    """
    if has_recent_alert(db, incident.id):
        logger.info("Alert cooldown active for incident %s - skipping notification", incident.id)
        return None

    message = (
        f"Incident #{incident.id}: {incident.title}\n"
        f"Severity: {incident.severity} | Service: {incident.affected_service}\n"
        f"{incident.description}"
    )

    alert = models.Alert(
        incident_id=incident.id,
        notification_channel="discord",
        notification_status="PENDING",
        message=message[:4000],
    )

    webhook = settings.discord_webhook_url
    if not webhook:
        alert.notification_status = "DISABLED"
        alert.error_message = None
        db.add(alert)
        db.commit()
        db.refresh(alert)
        logger.info("Discord webhook not configured - recorded DISABLED alert for incident %s", incident.id)
        return alert

    try:
        response = requests.post(webhook, json=_build_payload(incident), timeout=settings.discord_timeout_seconds)
        if 200 <= response.status_code < 300:
            alert.notification_status = "SENT"
            alert.sent_at = utcnow()
        else:
            alert.notification_status = "FAILED"
            alert.error_message = _scrub(f"HTTP {response.status_code}: {response.text[:300]}")
    except Exception as exc:  # network / DNS / timeout / unexpected failures
        # A notification problem must never break log ingestion.
        alert.notification_status = "FAILED"
        alert.error_message = _scrub(f"{type(exc).__name__}: {str(exc)[:300]}")
        logger.warning("Discord notification failed for incident %s: %s", incident.id, alert.error_message)

    db.add(alert)
    db.commit()
    db.refresh(alert)
    return alert
