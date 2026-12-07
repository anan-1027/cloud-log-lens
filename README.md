# CloudLog Lens

### Cloud Application Monitoring and Failure Simulation & Recovery Platform

**Tagline:** _Simulate. Detect. Investigate. Recover._

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Streamlit](https://img.shields.io/badge/Streamlit-Dashboard-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

> **Educational MVP notice.** CloudLog Lens is an academic monitoring and
> simulation project built for an MCA final-year portfolio. It is **not** a
> replacement for enterprise observability platforms (Datadog, Grafana Loki,
> Elasticsearch, Splunk, etc.) and is **not** production-grade software. See
> [Limitations](#20-limitations).

---

## Table of contents

1. [Project introduction](#1-project-introduction)
2. [Problem statement](#2-problem-statement)
3. [Objectives](#3-objectives)
4. [Key features](#4-key-features)
5. [Technology stack](#5-technology-stack)
6. [System architecture](#6-system-architecture)
7. [Architecture diagram](#7-architecture-diagram)
8. [Database design](#8-database-design)
9. [API endpoint documentation](#9-api-endpoint-documentation)
10. [Installation prerequisites](#10-installation-prerequisites)
11. [Local installation steps](#11-local-installation-steps)
12. [Docker setup](#12-docker-setup)
13. [Environment configuration](#13-environment-configuration)
14. [Simulator instructions](#14-simulator-instructions)
15. [Failure simulation instructions](#15-failure-simulation-instructions)
16. [Discord setup](#16-discord-setup)
17. [Free Render deployment guide](#17-free-render-deployment-guide)
18. [Supabase setup](#18-supabase-setup)
19. [Testing instructions](#19-testing-instructions)
20. [Limitations](#20-limitations)
21. [Future improvements](#21-future-improvements)
22. [Screenshots](#22-screenshots)
23. [Demonstration guide](#23-demonstration-guide)

---

## 1. Project introduction

**CloudLog Lens** is a lightweight, Python-based cloud application monitoring
platform that collects application logs, monitors service health, detects
failures, notifies operators and — most importantly — lets developers
**deliberately simulate failures in a safe, controlled lab** to measure how
quickly the monitoring stack detects and recovers from them.

The differentiating module is the **Failure Simulation & Recovery Lab**: a
developer picks one of five synthetic failure scenarios, starts an experiment,
watches the detection engine respond in real time, stops the experiment, and
then the platform verifies that the system actually recovered by replaying
healthy traffic before reporting any recovery metric.

Everything runs on free infrastructure: SQLite locally, PostgreSQL on Supabase
Free Tier, and two free Render web services.

---

## 2. Problem statement

Modern cloud applications emit large volumes of logs across many services.
Engineering teams face three recurring difficulties:

1. **Signal to noise.** Raw logs are hard to interpret; errors must be
   grouped, deduplicated and turned into actionable incidents rather than one
   alert per line.
2. **Unproven monitoring.** Teams rarely know *how fast* their monitoring
   actually detects a real failure, or whether it detects it at all.
3. **Risky testing.** Deliberately breaking a system to test alerting is
   usually dangerous — it can damage real data or infrastructure.

CloudLog Lens addresses all three: a rule-based detection engine with
configurable thresholds, an experiment lab that measures **MTTD**, **MTTR**,
**detection rate** and **false positives** from real recorded timestamps, and a
simulation layer that injects *synthetic log events only* so it is safe to run
on a laptop or a free cloud host.

---

## 3. Objectives

- Collect application logs from multiple simulated services over a REST API.
- Detect errors, abnormal latency, authentication abuse, database failures and
  correlated trace failures using configurable rules.
- Group related events into deduplicated incidents with attached evidence.
- Send optional Discord notifications with cooldown protection.
- Provide a polished, professional dashboard for exploration and reporting.
- Allow controlled failure injection with start/stop semantics.
- Measure detection and recovery performance from **real** timestamps.
- Run locally with one command and deploy to free cloud services.
- Keep the whole system inside the approved, lightweight technology stack.

---

## 4. Key features

| Area | Feature |
|---|---|
| Ingestion | Single and batch log ingestion, validation, batch-size limits, optional API key |
| Search | Filter by service, level, time range, request ID, trace ID, text; server-side pagination |
| Detection | 5 configurable rules: error spike, high latency, auth anomaly, database failure, trace correlation |
| Grouping | Incidents deduplicated by service + category + time window + simulation ID |
| Evidence | Triggering logs attached to each incident, plus probable cause and suggested actions |
| Alerting | Optional Discord webhooks, cooldown, per-incident alert records, graceful failure handling |
| Simulation | 5 scenarios, safe synthetic event generation, start/stop via API, no external daemon needed |
| Recovery | Post-stop healthy traffic + threshold observation window before recovery is claimed |
| Metrics | Overview, timeline, service health, experiment aggregates (MTTD / MTTR / detection rate / FPs) |
| Dashboard | 5 pages, custom dark navy theme, Plotly charts, CSV/JSON export, auto refresh |
| Ops | Docker Compose stack, health checks, persistent SQLite volume, Render blueprint |

---

## 5. Technology stack

| Component | Technology |
|---|---|
| Language | Python 3.11+ |
| Backend API | FastAPI + Uvicorn |
| ORM | SQLAlchemy 2.x |
| Databases | SQLite (local), PostgreSQL (Supabase cloud) via one `DATABASE_URL` |
| Dashboard | Streamlit (multipage) |
| Data processing | Pandas, NumPy |
| Visualisation | Plotly |
| Notifications | Discord Webhooks (optional) |
| HTTP client | Requests |
| Containers | Docker + Docker Compose |
| Tests | pytest + FastAPI `TestClient` |
| Cloud | Render (backend + dashboard), Supabase Free Tier (PostgreSQL) |

**Explicitly not used** (per project constraints): Kubernetes, Kafka,
Elasticsearch, Redis, paid APIs, paid AI APIs, React/Next.js, AWS/GCP billing.

---

## 6. System architecture

The platform has four parts:

1. **Simulator** – generates realistic healthy traffic (and can drive
   experiments) by POSTing batches to the API.
2. **Backend API** – FastAPI service that persists logs, runs the detection
   engine, manages incidents, hosts the simulation engine and serves metrics.
3. **Dashboard** – Streamlit app that only talks to the backend through a
   reusable API client; it contains no business logic.
4. **Database** – a single SQLAlchemy connection string (`DATABASE_URL`)
   resolves to SQLite locally and PostgreSQL in the cloud. There is **no**
   separate database implementation.

**Key design decisions**

- Detection runs inline right after ingestion, so the API behaves like a
  streaming pipeline without needing Kafka or a worker queue.
- Simulations run on one bounded background thread that walks a
  **pre-computed event schedule** — there is no uncontrolled generation loop.
- Experiment results are derived only from stored timestamps; nothing is
  hardcoded for display.

---

## 7. Architecture diagram

```mermaid
flowchart TB
    subgraph Clients
        SIM[Simulator<br/>generate_logs.py]
        UI[Streamlit Dashboard<br/>:8501]
    end

    subgraph Backend["FastAPI Backend :8000"]
        API[REST Routers<br/>logs / incidents / simulations / metrics]
        LP[Log Processor]
        DET[Incident Detector<br/>5 configurable rules]
        ALERT[Alert Manager<br/>Discord webhook optional]
        SM[Simulation Manager<br/>bounded worker thread]
        MET[Metrics Calculator]
    end

    subgraph Data["Database (SQLAlchemy)"]
        DB[("SQLite local<br/>or PostgreSQL on Supabase")]
    end

    subgraph External
        DISCORD[(Discord Webhook<br/>optional)]
    end

    SIM -->|POST /api/logs/batch| API
    UI -->|HTTP via ApiClient| API
    API --> LP
    LP --> DB
    LP --> DET
    DET --> DB
    DET -->|new incident| ALERT
    ALERT -->|only if configured| DISCORD
    ALERT --> DB
    SM -->|synthetic events| LP
    SM --> DB
    MET --> DB
    API --> MET
```

```mermaid
sequenceDiagram
    participant S as Simulator / Lab
    participant A as FastAPI
    participant D as Detector
    participant DB as Database
    participant N as Discord (optional)

    S->>A: POST /api/logs/batch
    A->>DB: persist logs
    A->>D: evaluate 5 rules
    D->>DB: group or create incident + evidence
    D-->>A: new incidents
    A-->>S: 201 {inserted, incidents_detected}
    D->>N: notify (once per incident, cooldown)
    N-->>D: success / failure
    D->>DB: record alert row
```

---

## 8. Database design

Single `Base.metadata.create_all()` call on startup creates every table — no
manual migration step is required for this MVP. For schema changes, drop and
recreate the development database (documented strategy; Alembic is listed as a
future improvement).

### `logs`

| Column | Type | Notes |
|---|---|---|
| id | PK int | |
| timestamp | datetime | UTC, indexed |
| service_name | string | indexed |
| log_level | string | INFO / WARN / ERROR, indexed |
| message | text | |
| request_id | string | indexed |
| trace_id | string | indexed |
| response_time_ms | float | |
| environment | string | |
| simulation_id | FK → simulations | nullable, indexed |
| metadata_json | JSON | nullable, small payloads only |

Composite indexes: `(service_name, timestamp)`, `(log_level, timestamp)`,
`(simulation_id, timestamp)`, `(service_name, log_level, timestamp)`.

### `incidents`

`id, title, description, severity, category, affected_service, status,
first_seen_at, detected_at, acknowledged_at, resolved_at, last_seen_at,
simulation_id (FK), detection_method, related_event_count, probable_cause`

Statuses: `OPEN → ACKNOWLEDGED → RESOLVED` (re-opening is allowed).

### `incident_logs` (association)

`incident_id (PK, FK), log_id (PK, FK), linked_at` — stores the evidence log
records that triggered each detection.

### `simulations`

`id, scenario_key, scenario_name, target_service, description, severity,
status, started_at, stopped_at, expected_detection_condition, recovery_status,
configuration_json, generated_log_count, verified_recovery_at`

Statuses: `RUNNING → STOPPING → STOPPED` (or `FAILED`).
Recovery: `PENDING → VERIFIED | FAILED`.

### `alerts`

`id, incident_id (FK), notification_channel, notification_status, message,
sent_at, error_message`

Statuses: `PENDING`, `SENT`, `FAILED`, `DISABLED`.

### `experiment_results`

`id, simulation_id (FK, unique), incident_id (FK), detection_time_seconds,
recovery_time_seconds, expected_incident_count, detected_incident_count,
false_positive_count, detection_rate, recovery_verified, experiment_status,
created_at`

---

## 9. API endpoint documentation

Interactive Swagger documentation: **`http://localhost:8000/docs`**
(also `/redoc`).

### Health

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Status, database connectivity, version, environment |
| GET | `/` | Service metadata and doc links |

### Logs

| Method | Path | Description |
|---|---|---|
| POST | `/api/logs` | Ingest one log record (201) |
| POST | `/api/logs/batch` | Ingest up to `MAX_BATCH_SIZE` records (201) |
| GET | `/api/logs` | Search with filters + pagination |
| GET | `/api/logs/{log_id}` | Fetch one record (404 if missing) |

`GET /api/logs` query parameters:
`service`, `log_level`, `start`, `end`, `request_id`, `trace_id`,
`simulation_id`, `search`, `page`, `page_size` (max 500).

### Incidents

| Method | Path | Description |
|---|---|---|
| GET | `/api/incidents` | List with `severity`, `status`, `service`, `start`, `end`, `simulation_id`, pagination |
| GET | `/api/incidents/{id}` | Full detail: evidence logs, trace IDs, probable cause, suggested actions, alerts |
| PATCH | `/api/incidents/{id}` | Set status to `OPEN` / `ACKNOWLEDGED` / `RESOLVED` |
| GET | `/api/incidents/{id}/timeline` | Ordered event sequence |

### Simulations

| Method | Path | Description |
|---|---|---|
| GET | `/api/simulations/scenarios` | The five supported scenarios |
| POST | `/api/simulations/start` | Start an experiment (409 if one is already running) |
| POST | `/api/simulations/{id}/stop` | Stop and begin recovery verification |
| GET | `/api/simulations` | Experiment history |
| GET | `/api/simulations/{id}` | Detail incl. incidents and result row |
| GET | `/api/simulations/{id}/results` | Derived metrics (409 while still running) |

### Metrics

| Method | Path | Description |
|---|---|---|
| GET | `/api/metrics/overview` | Totals, level counts, incident counters, service health |
| GET | `/api/metrics/timeline` | Bucketed log/error time series (auto granularity) |
| GET | `/api/metrics/services` | Per-service statistics |
| GET | `/api/metrics/experiments` | Aggregated experiment performance per scenario |

**Errors** are standard FastAPI JSON: `400/404/409/413/422/500` with a
human-readable `detail` field.

---

## 10. Installation prerequisites

| Tool | Version | Required for |
|---|---|---|
| Python | 3.11+ (3.12/3.13 also work) | Local run & tests |
| pip | bundled | Dependency install |
| Docker + Docker Compose | any recent | Containerised stack |
| Git | any | Version control |
| Discord account | optional | Webhook notifications |
| Render account | optional | Free cloud hosting |
| Supabase account | optional | Free cloud PostgreSQL |

No credit card is required for any step. A paid plan is **never** mandatory.

---

## 11. Local installation steps

```bash
# 1. Clone and enter the project
git clone <your-repo-url> cloud-log-monitor
cd cloud-log-monitor

# 2. Create a virtual environment
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements-dev.txt

# 4. (Optional) configure the environment
copy .env.example .env      # Windows
cp .env.example .env        # macOS / Linux

# 5. Start the backend (creates the SQLite database automatically)
uvicorn backend.main:app --reload --port 8000
```

In a **second terminal**:

```bash
source .venv/bin/activate    # or .venv\Scripts\activate
streamlit run dashboard/app.py --server.port 8501
```

In a **third terminal** (optional traffic generator):

```bash
python simulator/generate_logs.py --api-url http://localhost:8000 --rate 1
```

| URL | Purpose |
|---|---|
| http://localhost:8501 | Streamlit dashboard |
| http://localhost:8000/docs | Swagger documentation |
| http://localhost:8000/health | Health endpoint |

> The backend needs `PYTHONPATH` to include the project root. Running
> `uvicorn backend.main:app` from the repository root does this automatically.

---

## 12. Docker setup

```bash
# Foreground (logs stream to the terminal)
docker compose up --build

# Background (detached)
docker compose up --build -d
```

Then open:

| URL | Service |
|---|---|
| http://localhost:8501 | Dashboard |
| http://localhost:8000/docs | API documentation |
| http://localhost:8000/health | Health check |

Useful commands:

```bash
docker compose ps                          # status + health
docker compose logs -f backend             # follow backend logs
docker compose logs -f simulator           # follow traffic generator
docker compose restart backend             # restart one service
docker compose down                        # stop and remove containers
docker compose down -v                     # ALSO delete the database volume
```

**What the stack contains**

| Service | Image | Port | Notes |
|---|---|---|---|
| `backend` | `Dockerfile.backend` | 8000 | Health-checked, owns the SQLite volume |
| `dashboard` | `Dockerfile.dashboard` | 8501 | Waits for a healthy backend |
| `simulator` | reuses backend image | — | Waits for a healthy backend, streams healthy traffic |

**Persistence:** the named volume `cloudlog-lens-data` is mounted at
`/app/data`, and `DATABASE_URL=sqlite:////app/data/cloudlog.db`, so records
survive `docker compose down` / container restarts. Only `down -v` erases them.

**Graceful shutdown:** `stop_grace_period` is set on every service and the
simulator traps `SIGINT`/`SIGTERM` to flush its final batch.

---

## 13. Environment configuration

Copy `.env.example` → `.env`. Compose reads it automatically (`${VAR:-}`
substitution). All values have safe defaults.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./cloudlog.db` | Single SQLAlchemy connection string. Empty → SQLite. `postgres://…` is auto-rewritten to `postgresql://…` |
| `API_URL` | `http://localhost:8000` | Backend URL used by the dashboard |
| `DISCORD_WEBHOOK_URL` | *(empty)* | Enables Discord notifications; empty disables them without failing |
| `INGEST_API_KEY` | *(empty)* | If set, `X-API-Key` is required on ingestion and simulation control |
| `ENVIRONMENT` | `development` | Environment label |
| `CORS_ORIGINS` | `*` | Comma-separated allowed origins |
| `MAX_BATCH_SIZE` | `500` | Hard cap on batch ingestion |
| `ERROR_SPIKE_THRESHOLD` | `10` | Errors required in the window |
| `ERROR_SPIKE_WINDOW_SECONDS` | `60` | Error spike window |
| `HIGH_LATENCY_THRESHOLD_MS` | `1000` | Latency breach threshold |
| `LATENCY_BREACH_THRESHOLD` | `3` | Breaches required inside the window |
| `AUTH_FAILURE_THRESHOLD` | `5` | Auth failures required (strictly greater) |
| `AUTH_FAILURE_WINDOW_SECONDS` | `30` | Auth window |
| `DB_FAILURE_THRESHOLD` | `3` | Database failure messages required |
| `TRACE_ERROR_THRESHOLD` | `2` | Errors sharing one trace ID |
| `INCIDENT_GROUPING_WINDOW_SECONDS` | `300` | Incident deduplication window |
| `ALERT_COOLDOWN_SECONDS` | `600` | Notification cooldown |
| `RECOVERY_OBSERVATION_SECONDS` | `15` | Post-stop healthy traffic window |
| `RECOVERY_ERROR_LIMIT` | `2` | Failures tolerated during verification |
| `SIMULATION_MAX_CONCURRENT` | `1` | Concurrent experiments allowed |

**Security practices:** secrets live only in environment variables; no webhook
URL or key is ever written to logs or returned by the API; SQLAlchemy is used
for all queries (no string-built SQL); incoming payloads are validated by
Pydantic; batch sizes are capped; CORS is configurable.

---

## 14. Simulator instructions

```bash
python simulator/generate_logs.py --help
```

| Option | Default | Meaning |
|---|---|---|
| `--api-url` | `$API_URL` or `http://localhost:8000` | Backend base URL |
| `--mode` | `normal` | `normal` = healthy traffic, `scenario` = tracked experiment |
| `--scenario` | `database_failure…` | Scenario key for `--mode scenario` |
| `--rate` | `1.0` | Logs per second (clamped 0.05–50) |
| `--duration` | `0` | Seconds to run; `0` = until interrupted |
| `--batch-size` | `10` | Records per request (clamped 1–500) |
| `--environment` | `development` | Environment label |
| `--api-key` | `$INGEST_API_KEY` | Value for the `X-API-Key` header |
| `--seed` | none | Random seed for reproducible output |

Examples:

```bash
# Healthy traffic, 1 log/second, until Ctrl+C
python simulator/generate_logs.py --rate 1

# 60 seconds of denser traffic
python simulator/generate_logs.py --duration 60 --rate 3 --batch-size 25

# Drive a tracked failure experiment from the CLI
python simulator/generate_logs.py --mode scenario --scenario api_latency_spike --duration 60
```

**Behaviour:** it waits for `/health` before starting, batches requests,
retries with exponential backoff (1s → 30s), caps its own backlog at 5000
records, prints a status line every 10 seconds and shuts down gracefully on
`Ctrl+C` / `SIGTERM`.

**Three services** are simulated: `auth-service`, `payment-service`,
`api-gateway`. Levels: `INFO`, `WARN`, `ERROR`. Normal traffic is ~84% INFO /
13% WARN / 3% ERROR with response times kept below the latency threshold, so
healthy traffic never trips a rule by itself.

---

## 15. Failure simulation instructions

### Via the dashboard (recommended)

1. Open **Failure Simulation Lab** (`http://localhost:8501`).
2. Pick a scenario — the description, target service, severity and expected
   detection condition are shown.
3. Adjust the duration (15–300 s) and, for *Service Error Spike*, the target
   service.
4. Press **Start experiment**. A live panel shows generated events, linked
   incidents, detection progress and recovery status.
5. Press **Stop experiment** when you are ready.
6. The platform keeps emitting **healthy** traffic and only marks recovery as
   `VERIFIED` once the failure signature is back below its threshold.
7. Open **Experiment Reports** for MTTD / MTTR / detection rate.

### Via the API

```bash
# list scenarios
curl http://localhost:8000/api/simulations/scenarios

# start
curl -X POST http://localhost:8000/api/simulations/start \
  -H "Content-Type: application/json" \
  -d '{"scenario_key":"database_connection_failure","duration_seconds":90}'

# stop (id = returned above)
curl -X POST http://localhost:8000/api/simulations/1/stop

# results
curl http://localhost:8000/api/simulations/1/results
```

### The five scenarios

| # | Key | Target | Expected detection condition |
|---|---|---|---|
| 1 | `database_connection_failure` | `payment-service` | ≥ 3 database failure messages in 60 s |
| 2 | `api_latency_spike` | `api-gateway` | ≥ 3 requests above 1000 ms in 60 s |
| 3 | `authentication_failure` | `auth-service` | > 5 authentication failures in 30 s |
| 4 | `service_error_spike` | configurable (default `api-gateway`) | > 10 ERROR logs in 60 s |
| 5 | `service_communication_failure` | `api-gateway` ↔ downstream | ≥ 2 ERROR logs sharing one trace ID |

### Safety

The lab generates **synthetic log events only**. It does not terminate OS
processes, corrupt databases, block network interfaces, or otherwise modify the
host. It is safe to run locally and on free cloud hosting. Scenario 3 uses
**synthetic identities only** — no real credentials or passwords are ever
generated, transmitted or stored.

### How the engine works

1. At start, the scenario's whole event schedule is pre-computed from the
   duration and a seeded RNG (offsets + log payloads).
2. One daemon thread walks that schedule in real time, batching due events
   into the normal ingestion pipeline (so simulation logs go through exactly
   the same validation and detection path as real traffic).
3. On stop — or when the schedule ends — the engine switches to healthy
   traffic for `RECOVERY_OBSERVATION_SECONDS`.
4. It then checks the failure signature against the threshold **since the stop
   time**. Only if it clears is `recovery_status = VERIFIED` recorded and the
   linked incidents resolved.
5. Finally it writes the `experiment_results` row.

### Metric definitions

| Metric | Definition |
|---|---|
| **MTTD** | `incident.detected_at − simulation.started_at` |
| **MTTR** | `simulation.verified_recovery_at − simulation.started_at` — **experiment-specific**: it measures start → *verified* recovery, not mean repair time across a production incident history. Stopping alone never counts as recovery. |
| **Detection rate** | `detected expected incidents ÷ expected incidents × 100` (zero denominators return `0`) |
| **False positives** | Incidents raised by baseline traffic during the experiment window that are **not** linked to the injected failure |
| **Recovery verified** | Failure signature stayed ≤ `RECOVERY_ERROR_LIMIT` during the post-stop observation window |

---

## 16. Discord setup

1. Open Discord → **Server Settings → Integrations → Webhooks → New Webhook**.
2. Choose the channel that should receive alerts and copy the **webhook URL**.
3. Provide it to the app:
   - Local: put `DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/…` in `.env`
     (Docker Compose forwards it automatically), or export it in your shell.
   - Cloud: set it in the Render service environment.
4. Restart the backend. New incidents now post an embed with the incident ID,
   severity, affected service, detection time, detection method and event count.

**Behaviour without Discord:** if the variable is empty the app records an
alert row with status `DISABLED` and continues normally — nothing fails.
If the webhook is unreachable, the failure is recorded as `FAILED` with a
scrubbed error message (the URL is redacted) and ingestion keeps working.

**No secrets are ever hardcoded**, and repeated notifications for the same
incident are suppressed by the cooldown.

---

## 17. Free Render deployment guide

> Render's free web services **sleep after ~15 minutes of inactivity** and are
> re-woken on the next request (cold start of 30–60 s). This is a free-tier
> limitation, not a bug — see [Limitations](#20-limitations).

### Step 1 — push to GitHub

```bash
git init
git add .
git commit -m "CloudLog Lens MVP"
git remote add origin https://github.com/<you>/cloud-log-monitor.git
git push -u origin main
```

### Step 2 — create the API service

1. Render → **New → Blueprint** (or **New → Web Service**).
2. Connect the repository; Render detects `render.yaml`.
3. Confirm two services are proposed: `cloudlog-lens-api` and
   `cloudlog-lens-dashboard`.
4. Add the environment variables that are `sync: false` (see the table below).
5. Apply the blueprint.

### Step 3 — environment variables

| Service | Variable | Where to get it |
|---|---|---|
| API | `DATABASE_URL` | Supabase (section 18) — use the **PostgreSQL (external connection)** URL |
| API | `DISCORD_WEBHOOK_URL` | Optional; leave blank to disable |
| API | `INGEST_API_KEY` | Render can auto-generate it |
| Dashboard | `API_URL` | `https://cloudlog-lens-api.onrender.com` (already in `render.yaml`) |
| Dashboard | `INGEST_API_KEY` | Must **match** the API value, otherwise ingestion from the dashboard is rejected |

> The Streamlit dashboard does not ingest logs itself; it only reads metrics.
> `INGEST_API_KEY` only needs to match if you use the dashboard's
> "generate sample traffic" button.

### Step 4 — verify

- `https://cloudlog-lens-api.onrender.com/health` → `"status": "ok"`
- `https://cloudlog-lens-api.onrender.com/docs` → Swagger UI
- `https://cloudlog-lens-dashboard.onrender.com` → dashboard

### Free-tier realities (read this)

- **Sleep:** free services suspend after inactivity; the first request after
  an idle period takes 30–60 s. The dashboard's first load may be slow.
- **No persistent disk:** the filesystem is ephemeral. Anything stored on
  Render's disk is lost on redeploy/restart — which is exactly why
  `DATABASE_URL` must point at Supabase for persistence.
- **SQLite on Render will lose data.** Use PostgreSQL in the cloud.
- **Quotas:** free plans have limited bandwidth, build minutes and a single
  free instance per service. Concurrent simulations are limited to 1 by
  `SIMULATION_MAX_CONCURRENT`.
- **Single worker:** keep `--workers 1`. The simulation registry is
  in-process; multiple workers would break start/stop coordination.
- **No uptime claim:** this project makes **no production uptime guarantees**.
- **No credit card required** for the steps above. If a service ever demands
  billing details, fall back to the fully working local Docker deployment,
  which is the guaranteed path.

---

## 18. Supabase setup

1. Create a free account at <https://supabase.com> and start a new project.
2. In **Project Settings → Database**, copy the connection string and switch
   the scheme from `postgres://` to `postgresql://` (the backend does this
   rewrite automatically, but the Render UI prefers the correct scheme).
3. Recommended: use the **Session pooler** URL if you are on IPv6-affected
   networks; the simple URL works for most Render deployments.
4. Set it as `DATABASE_URL` on the Render API service.
5. Tables are created automatically by the backend on first start
   (`Base.metadata.create_all`).

**Free-tier realities**

- Supabase free projects **pause after 7 days of inactivity**. Visit the
  project dashboard periodically to keep it awake, or accept a manual resume.
- The free tier includes a limited database size and bandwidth; a few hundred
  thousand log rows are fine for a demo, not for production volumes.
- Paused projects return connection errors → the backend reports
  `database: disconnected` on `/health` and the dashboard shows an error state
  instead of silent blank numbers.

**Local fallback (always available):** leave `DATABASE_URL` empty and the app
runs entirely on SQLite with zero external dependencies.

---

## 19. Testing instructions

```bash
pip install -r requirements-dev.txt
pytest -q
```

Every test uses its own temporary SQLite file. **No Discord webhook, no
PostgreSQL and no network access are required.**

```bash
# run one file
pytest tests/test_incident_detection.py -q

# run with verbose names
pytest tests -v

# show print/log output
pytest tests -s
```

### Dashboard smoke test (optional)

With the backend running on `http://localhost:8000`, verify that every
Streamlit page renders without exceptions:

```bash
python dashboard_smoke.py
# RESULT: ALL PAGES RENDERED
```

It uses `streamlit.testing.v1.AppTest`, so no browser is required.

### Coverage (48 tests)

| File | Covers |
|---|---|
| `tests/test_api.py` | Health, docs, metrics endpoints, scenario listing, status validation, 404s |
| `tests/test_log_ingestion.py` | Single ingest, batch ingest, invalid payload (422), batch limit (413), all filters, pagination, database persistence, API-key enforcement |
| `tests/test_incident_detection.py` | Error spike, high latency, auth anomaly, database failure, trace correlation, incident grouping/dedup, duplicate-alert prevention, Discord disabled + failure modes, "healthy traffic creates nothing", evidence attachment |
| `tests/test_simulations.py` | Start/stop, double-stop 409, concurrent-run 409, all five scenarios start and finish, log tagging, recovery verification (pass & fail), full end-to-end detection + recovery |
| `tests/test_metrics.py` | Overview counters, timeline buckets, service stats, **MTTD**, **MTTR**, detection rate, missed detection, false positives, aggregation, zero-denominator safety, empty database |

All tests must pass before the MVP is considered complete.

---

## 20. Limitations

- **Educational MVP.** Not a replacement for enterprise observability systems.
- **Rule-based only.** No machine learning, no anomaly baselines, no
  root-cause analysis — the engine labels conclusions as *probable cause* and
  always attaches evidence instead of claiming certainty.
- **Detection runs inline** with ingestion rather than in a separate stream
  processor. This is deliberate (no Kafka/Redis) and is fine at demo scale,
  but it adds latency under very high ingest rates.
- **Single API worker.** The simulation registry is in-process; running
  multiple Uvicorn/Gunicorn workers would break experiment coordination.
- **Correlation ≠ causation.** Incident grouping and trace correlation are
  heuristic. Grouping uses service + category + time window + simulation ID.
- **Log volume.** Evidence per incident is capped (200 logs) and timeline
  queries are capped (200k rows) to keep the API responsive.
- **Free-tier hosting sleeps.** Render free services suspend when idle;
  Supabase pauses after inactivity. Expect cold starts.
- **Ephemeral cloud disk.** Persistence in the cloud requires Supabase;
  SQLite on Render will lose data on redeploy.
- **No auth on read endpoints.** Only ingestion and simulation control can be
  protected with `INGEST_API_KEY`; dashboard/read APIs are open by design for
  the demo. Put a reverse proxy in front for anything real.
- **Discord is best-effort.** Failures are recorded but never retried
  automatically beyond the cooldown window.
- **No Alembic migrations yet.** Schema strategy for the MVP is
  create-on-startup; see future improvements.

---

## 21. Future improvements

- Alembic migration pipeline and a documented upgrade path.
- WebSocket / Server-Sent Events for true push-based live logs.
- Multi-worker support with an external job queue (only if the stack
  constraints are ever relaxed).
- Additional detection rules: rate-of-change anomalies, dependency health
  checks, deploy-correlation.
- Persistent alert acknowledgement history and on-call rotation.
- Role-based dashboard authentication.
- Long-term log retention policy + archival to object storage.
- Prometheus metrics export for the platform itself.
- Distributed tracing integration (OpenTelemetry) instead of synthetic trace IDs.

---

## 22. Screenshots

Captured from the live Docker stack against real data produced by the
simulator. Regenerate them any time with:

```bash
pip install playwright && playwright install chromium
python scripts/capture_screenshots.py
```

### Executive Overview

![Executive Overview](docs/screenshots/01-overview.png)

### Log Monitoring

![Log Monitoring](docs/screenshots/02-log-monitoring.png)

### Failure Simulation & Recovery Lab

![Simulation Lab](docs/screenshots/03-simulation-lab.png)

### Incident Explorer

![Incident Explorer](docs/screenshots/04-incident-explorer.png)

### Experiment Reports (MTTD / MTTR / detection rate)

![Experiment Reports](docs/screenshots/05-experiment-reports.png)

### Swagger / OpenAPI documentation

![Swagger UI](docs/screenshots/06-swagger.png)

---

## 23. Demonstration guide

A step-by-step script for the MCA viva/presentation lives in
**[DEMO_GUIDE.md](DEMO_GUIDE.md)** — 10 minutes, from `docker compose up` to
a downloaded experiment report.

---

## Project structure

```
cloud-log-monitor/
├── backend/
│   ├── main.py               # FastAPI app, lifespan, /health, CORS
│   ├── database.py           # single configurable SQLAlchemy engine
│   ├── models.py             # logs, incidents, simulations, alerts, results
│   ├── schemas.py            # Pydantic request/response models
│   ├── config.py             # env-driven settings & thresholds
│   ├── security.py           # optional X-API-Key dependency
│   ├── routers/              # logs, incidents, simulations, metrics
│   ├── services/             # log_processor, incident_detector,
│   │                         # alert_manager, metrics_calculator,
│   │                         # simulation_manager
│   └── requirements.txt
├── dashboard/
│   ├── app.py                # Executive Overview
│   ├── api_client.py         # single reusable HTTP client
│   ├── config.py             # API_URL / timeout from env
│   ├── theme.py              # custom dark navy CSS + chart layout
│   ├── sample_data.py        # explicit "generate sample traffic" helper
│   ├── pages/                # 4 multipage pages
│   └── requirements.txt
├── simulator/
│   ├── generate_logs.py      # standalone CLI traffic generator
│   ├── simulation_engine.py  # bounded, schedule-based event generator
│   └── scenarios.py          # the five scenario definitions
├── tests/                    # 48 pytest tests, isolated SQLite each
├── dashboard_smoke.py        # optional AppTest check for all 5 pages
├── Dockerfile.backend
├── Dockerfile.dashboard
├── docker-compose.yml
├── render.yaml
├── .env.example
└── README.md
```

---

## License

MIT — see [LICENSE](LICENSE).
