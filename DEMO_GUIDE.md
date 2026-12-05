# CloudLog Lens — MCA Demonstration Guide

**Duration:** ~10 minutes
**Goal:** show, live, that the platform ingests logs, detects a deliberately
injected failure, notifies, recovers, and reports honest metrics.

---

## Before the presentation (do this once, 15 minutes)

1. **Start the stack**

   ```bash
   docker compose up --build -d
   ```

2. **Confirm health**

   ```bash
   curl http://localhost:8000/health
   # {"status":"ok","database":"connected","version":"1.0.0",...}
   ```

3. **Let the simulator warm up for ~2 minutes** so the dashboard is not empty.

4. **Optional — Discord:** set `DISCORD_WEBHOOK_URL` in `.env` and re-run
   `docker compose up -d`. Skip it if you prefer; the demo works without it.

5. **Open two browser tabs**
   - Tab A: `http://localhost:8501` (dashboard)
   - Tab B: `http://localhost:8000/docs` (Swagger)

6. **Optional:** take screenshots now for the report's screenshot section.

---

## Act 1 — The problem (45 seconds)

> "Modern cloud apps produce thousands of log lines across services. Teams
> struggle with signal-to-noise, and they rarely know *how fast* their
> monitoring actually detects a real failure — or whether it detects it at
> all. Deliberately breaking a system to test that is usually too risky.
>
> CloudLog Lens solves this with a **safe, synthetic failure lab**: simulate a
> controlled failure, watch the detector respond, then measure detection and
> recovery from real timestamps."

**Show:** Tab B → `/docs` → point at the four tag words: *Simulate. Detect.
Investigate. Recover.*

---

## Act 2 — Architecture (60 seconds)

**Show:** README → *Architecture diagram* (Mermaid), or your report.

Three sentences:

1. "A **simulator** streams healthy traffic into a **FastAPI** backend."
2. "The backend persists logs through **SQLAlchemy** — one `DATABASE_URL`
   gives SQLite locally and PostgreSQL on Supabase in the cloud — then a
   **rule engine with five configurable rules** turns raw logs into grouped,
   deduplicated **incidents** with attached evidence."
3. "A **Streamlit dashboard** reads everything back through a single API
   client. Optional **Discord webhooks** notify on new incidents."

Name the five rules from the table on the spot — it shows depth:
error spike, high latency, authentication anomaly, database failure,
correlated trace.

---

## Act 3 — Live log monitoring (90 seconds)

**Show:** Tab A → **Log Monitoring**.

1. Point at the **service / severity / time-range / request-id / trace-id /
   search** filters in the sidebar.
2. Filter `Service = payment-service`, `Severity = ERROR`.
3. Click a row → show the expandable detail (trace ID, request ID, latency,
   metadata).
4. Mention: *"Pagination happens on the backend — we never pull the whole
   log table into the browser."*
5. Click **⬇ Export this page as CSV** to prove reporting works.

**One-liner:** *"Every one of these rows came from the API — no mock data."*

---

## Act 4 — The Failure Simulation Lab (3 minutes) ⭐ centrepiece

**Show:** Tab A → **Failure Simulation Lab**.

1. **Explain the safety claim first** (examiners like this):
   > "This injects *synthetic log events only*. No process is killed, no
   > socket is blocked, no database is damaged. It is safe on a laptop and on
   > free cloud hosting."

2. Pick **Database Connection Failure** (target `payment-service`).
   Read out the **expected detection condition**:
   ≥ 3 database failure messages within 60 seconds.

3. Press **🚀 Start experiment**.

4. **Talk over the live panel** while it runs (≈ 20–30 s):
   - "Generated events are climbing."
   - "The condition hasn't tripped yet — we're still in the healthy warm-up."
   - Then: **"Detection confirmed"** appears → point at the linked incident.
   - Explain that the incident groups the repeated errors instead of
     creating one incident per log line.

5. Press **⏹ Stop experiment**.

6. Explain the recovery logic:
   > "Stopping does **not** count as recovery. The engine keeps emitting
   > healthy traffic for an observation window and only marks recovery as
   > VERIFIED when the failure signature is back below the threshold — then it
   > resolves the linked incident."

7. Watch `Recovery` flip from `PENDING` → `VERIFIED`.

**Fast alternative** if time is tight: scenario
`service_communication_failure` detects within ~6 seconds.

---

## Act 5 — Investigation (75 seconds)

**Show:** Tab A → **Incident Explorer**.

1. Open the incident just created.
2. Walk the detail panel in this order:
   - **Severity / status badges** and the affected service.
   - **Probable cause** — say it explicitly:
     > "The engine says *probable cause* and shows evidence. It never claims
     > root-cause certainty from correlation alone."
   - **Supporting logs** tab — these are the exact records that triggered it.
   - **Timeline** tab — first seen → detected → alert → resolved.
   - **Related traces** tab — the trace IDs that tie the failures together.
   - **Discord notification status** — `DISABLED` if no webhook is configured;
     explain that the platform still works without Discord.
3. Press **✅ Acknowledge**, then **🏁 Resolve**, and show the status badge
   change.

---

## Act 6 — Experiment Reports (90 seconds)

**Show:** Tab A → **Experiment Reports**.

1. Point at the **metric definitions** box and read the MTTR caveat:
   > "MTTR here is experiment-specific: start → *verified* recovery. We do not
   > claim production mean-time-to-repair."
2. Show the KPI cards: **MTTD**, **MTTR**, **detection rate**, **false
   positives**.
3. Show the scenario comparison charts.
4. Click **⬇ Download experiment history (CSV)** and
   **⬇ Download experiment summary (JSON)**.
5. Stress the honesty point:
   > "Every number is derived from timestamps stored in the database. Nothing
   > on this page is hardcoded."

---

## Act 7 — Backend & tests (60 seconds)

**Show:** Tab B.

1. Trigger a log live from Swagger:
   `POST /api/logs` → **Try it out** → paste:

   ```json
   {
     "timestamp": "2026-12-06T10:00:00Z",
     "service_name": "auth-service",
     "log_level": "ERROR",
     "message": "Authentication failed for synthetic user: invalid credentials",
     "response_time_ms": 180,
     "environment": "demo"
   }
   ```

   Send it 6 times → switch back to **Incident Explorer** and show a new
   `AUTH_FAILURE` incident appearing. *(This proves the rules work on demand.)*

2. Show the test suite:

   ```bash
   pytest -q
   ```

   > "48 tests, each on its own temporary SQLite database. No Discord, no
   > cloud, no network required — everything critical is covered."

---

## Closing line (20 seconds)

> "CloudLog Lens runs end-to-end on free infrastructure — SQLite locally,
> Supabase PostgreSQL and two Render free services in the cloud — with no paid
> APIs and no Kubernetes or message brokers. It is an educational monitoring
> MVP, not a replacement for enterprise observability, and its limitations are
> documented in the README."

---

## Q&A cheat sheet

| Likely question | Answer |
|---|---|
| Why not Elasticsearch/Kafka? | Out of the approved stack and unnecessary at this scale. Detection runs inline after ingestion. |
| How do you avoid duplicate alerts? | Grouping key = service + failure category + simulation ID + 300 s window; plus an alert cooldown and a single notification per incident. |
| Is the failure simulation dangerous? | No. It only writes synthetic log rows. No processes, sockets or real data are touched. |
| How do you know recovery happened? | Post-stop healthy traffic + observation window; the failure signature must stay ≤ `RECOVERY_ERROR_LIMIT` before `VERIFIED` is recorded. |
| Why is MTTR start→recovery? | This is a controlled experiment with one injected fault, so measuring from injection to verified recovery is the honest, reproducible definition. It is documented as experiment-specific. |
| What about false positives? | Counted as baseline incidents raised during the experiment window that are not linked to the injected failure. |
| Does it work without Discord? | Yes — alerts are recorded as `DISABLED` and nothing fails. |
| What happens if the cloud DB sleeps? | `/health` reports `database: disconnected` and the dashboard shows an explicit error state instead of blank numbers. |
| Can I run it without Docker? | Yes — `uvicorn backend.main:app` + `streamlit run dashboard/app.py`. |
| How is data persisted? | Local: named Docker volume with SQLite. Cloud: Supabase PostgreSQL. |

---

## Troubleshooting before you present

| Symptom | Fix |
|---|---|
| `docker: error during connect` | Start Docker Desktop, wait for the engine, retry |
| Dashboard says backend unreachable | `docker compose ps` — check `backend` is `healthy`; then `docker compose logs backend` |
| Empty dashboard | Wait ~60 s for the simulator, or click **⚡ Generate sample traffic** |
| `409 Another simulation is already running` | Stop the current experiment first (by design, one at a time) |
| Port already in use | `docker compose down`, then free ports 8000/8501 |
| Want a clean demo database | `docker compose down -v` then `docker compose up --build -d` |
