#!/usr/bin/env python3
"""CloudLog Lens standalone simulator.

Sends synthetic traffic to the CloudLog Lens API so the dashboard has live
data to explore.

Examples
--------
Normal traffic (default), 1 log/second, forever::

    python simulator/generate_logs.py --api-url http://localhost:8000 --rate 1

Run for 60 seconds in batches of 20::

    python simulator/generate_logs.py --duration 60 --rate 2 --batch-size 20

Drive a tracked failure experiment through the API::

    python simulator/generate_logs.py --mode scenario --scenario api_latency_spike

The script never generates uncontrolled log floods: the emission rate is
bounded, batches are capped and connection problems trigger exponential
backoff instead of tight retry loops.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):  # allow "python simulator/generate_logs.py"
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests  # noqa: E402

from simulator import simulation_engine as engine  # noqa: E402
from simulator.scenarios import SERVICES, all_scenarios  # noqa: E402

DEFAULT_API_URL = os.getenv("API_URL", "http://localhost:8000")
REQUEST_TIMEOUT = 10.0


class GracefulShutdown:
    """Track Ctrl+C / SIGTERM so the loop can exit cleanly."""

    def __init__(self) -> None:
        self.requested = False
        signal.signal(signal.SIGINT, self._handle)
        signal.signal(signal.SIGTERM, self._handle)

    def _handle(self, _signum, _frame) -> None:  # pragma: no cover - signal path
        if self.requested:
            print("\nForced shutdown.", flush=True)
            sys.exit(1)
        self.requested = True
        print("\nShutdown requested - finishing current batch ...", flush=True)


def _serialise(logs: list[dict]) -> list[dict]:
    """Return JSON-safe copies of the log payloads (timestamps -> ISO strings)."""
    payload: list[dict] = []
    for log in logs:
        item = dict(log)
        timestamp = item.get("timestamp")
        if isinstance(timestamp, datetime):
            item["timestamp"] = timestamp.isoformat()
        payload.append(item)
    return payload


def post_batch(api_url: str, logs: list[dict], api_key: str | None) -> tuple[bool, str]:
    """POST a batch of logs, returning (success, reason)."""
    if not logs:
        return True, "empty"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
    try:
        response = requests.post(
            f"{api_url.rstrip('/')}/api/logs/batch",
            data=json.dumps({"logs": _serialise(logs)}),
            headers=headers,
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        return False, f"{type(exc).__name__}: {exc}"
    except Exception as exc:  # pragma: no cover - defensive safety net
        # Never let an unexpected client-side error kill the generator.
        return False, f"{type(exc).__name__}: {exc}"
    if response.status_code >= 400:
        return False, f"HTTP {response.status_code}: {response.text[:200]}"
    return True, response.text[:200]


def wait_for_backend(api_url: str, timeout: float = 60.0) -> bool:
    """Block until the backend health endpoint answers."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = requests.get(f"{api_url.rstrip('/')}/health", timeout=5)
            if response.status_code == 200:
                return True
        except requests.RequestException:
            pass
        time.sleep(1.0)
    return False


def run_normal_traffic(args: argparse.Namespace, shutdown: GracefulShutdown) -> int:
    """Continuously emit healthy traffic at a bounded rate."""
    print(
        f"[simulator] target={args.api_url} rate={args.rate}/s "
        f"batch={args.batch_size} duration={args.duration or 'infinite'}s",
        flush=True,
    )
    if not wait_for_backend(args.api_url):
        print("[simulator] ERROR: backend is not reachable - aborting.", flush=True)
        return 1

    rng = random.Random(args.seed) if args.seed is not None else random.Random()
    interval = 1.0 / max(args.rate, 0.05)
    started = time.monotonic()
    last_report = started
    last_flush = started
    sent = 0
    failures = 0
    backoff = 1.0
    pending: list[dict] = []
    max_pending = 5000

    while not shutdown.requested:
        if args.duration and time.monotonic() - started >= args.duration:
            print("[simulator] duration reached - stopping.", flush=True)
            break

        pending.append(
            engine.generate_normal_event(
                rng.choice(list(SERVICES)), rng, environment=args.environment
            )
        )
        if len(pending) > max_pending:
            dropped = len(pending) - max_pending
            del pending[:dropped]
            print(f"[simulator] backlog limit reached - dropped {dropped} log(s)", flush=True)

        due = len(pending) >= args.batch_size or (
            pending and time.monotonic() - last_flush >= 5.0
        )
        if due:
            chunk = pending[: args.batch_size]
            del pending[: args.batch_size]
            ok, reason = post_batch(args.api_url, chunk, args.api_key)
            last_flush = time.monotonic()
            if ok:
                sent += len(chunk)
                backoff = 1.0
            else:
                failures += 1
                print(f"[simulator] batch failed ({reason}); retrying in {backoff:.0f}s", flush=True)
                time.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
                pending[:0] = chunk  # put the batch back for a retry

        if time.monotonic() - last_report >= 10:
            elapsed = int(time.monotonic() - started)
            print(
                f"[simulator] t={elapsed:5d}s sent={sent} failures={failures} queued={len(pending)}",
                flush=True,
            )
            last_report = time.monotonic()

        time.sleep(interval)

    # Flush anything still buffered.
    if pending:
        ok, reason = post_batch(args.api_url, pending, args.api_key)
        if ok:
            sent += len(pending)
        else:
            print(f"[simulator] final batch failed ({reason})", flush=True)

    print(f"[simulator] stopped. total_sent={sent} failures={failures}", flush=True)
    return 0


def run_scenario(args: argparse.Namespace, shutdown: GracefulShutdown) -> int:
    """Start a tracked experiment through the API and monitor it."""
    available = {s.key for s in all_scenarios()}
    if args.scenario not in available:
        print(
            f"[simulator] unknown scenario '{args.scenario}'. "
            f"Choose one of: {', '.join(sorted(available))}",
            flush=True,
        )
        return 2

    if not wait_for_backend(args.api_url):
        print("[simulator] ERROR: backend is not reachable - aborting.", flush=True)
        return 1

    headers = {"Content-Type": "application/json"}
    if args.api_key:
        headers["X-API-Key"] = args.api_key

    payload = {
        "scenario_key": args.scenario,
        "duration_seconds": args.duration or None,
        "environment": args.environment,
    }
    try:
        response = requests.post(
            f"{args.api_url.rstrip('/')}/api/simulations/start",
            json=payload,
            headers=headers,
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        print(f"[simulator] could not start experiment: {exc}", flush=True)
        return 1
    if response.status_code >= 400:
        print(f"[simulator] start failed: HTTP {response.status_code} {response.text}", flush=True)
        return 1

    simulation = response.json()
    sim_id = simulation["id"]
    print(
        f"[simulator] experiment #{sim_id} started: {simulation['scenario_name']} "
        f"-> {simulation['target_service']}",
        flush=True,
    )

    finished = False
    try:
        while not shutdown.requested and not finished:
            time.sleep(2)
            detail_response = requests.get(
                f"{args.api_url.rstrip('/')}/api/simulations/{sim_id}", timeout=REQUEST_TIMEOUT
            )
            if detail_response.status_code >= 400:
                print("[simulator] lost track of the experiment.", flush=True)
                break
            detail = detail_response.json()
            print(
                f"[simulator] status={detail['status']} recovery={detail['recovery_status']} "
                f"logs={detail['generated_log_count']} incidents={len(detail['incidents'])}",
                flush=True,
            )
            if detail["status"] in ("STOPPED", "FAILED"):
                finished = True
    finally:
        if not finished:
            try:
                requests.post(
                    f"{args.api_url.rstrip('/')}/api/simulations/{sim_id}/stop",
                    headers=headers,
                    timeout=REQUEST_TIMEOUT,
                )
                print(f"[simulator] experiment #{sim_id} stop requested.", flush=True)
            except requests.RequestException as exc:
                print(f"[simulator] stop request failed: {exc}", flush=True)

    print(f"[simulator] experiment #{sim_id} complete.", flush=True)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Command line interface definition."""
    parser = argparse.ArgumentParser(
        prog="generate_logs.py",
        description="CloudLog Lens synthetic traffic generator.",
    )
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="Backend base URL")
    parser.add_argument(
        "--mode",
        choices=["normal", "scenario"],
        default="normal",
        help="normal = healthy traffic, scenario = tracked failure experiment",
    )
    parser.add_argument(
        "--scenario",
        default="database_connection_failure",
        help="Scenario key used when --mode scenario",
    )
    parser.add_argument("--rate", type=float, default=1.0, help="Logs per second (normal mode)")
    parser.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="Seconds to run; 0 = until interrupted",
    )
    parser.add_argument("--batch-size", type=int, default=10, help="Logs per API request")
    parser.add_argument("--environment", default="development", help="Environment label")
    parser.add_argument("--api-key", default=os.getenv("INGEST_API_KEY", ""), help="X-API-Key value")
    parser.add_argument("--seed", type=int, default=None, help="Random seed for reproducibility")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    args = build_parser().parse_args(argv)
    args.batch_size = max(1, min(args.batch_size, 500))
    args.rate = max(0.05, min(args.rate, 50.0))
    shutdown = GracefulShutdown()

    if args.mode == "scenario":
        return run_scenario(args, shutdown)
    return run_normal_traffic(args, shutdown)


if __name__ == "__main__":
    raise SystemExit(main())
