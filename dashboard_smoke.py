"""Headless verification that every Streamlit page renders without exceptions.

Run the backend first, then::

    python dashboard_smoke.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("API_URL", "http://localhost:8000")

from streamlit.testing.v1 import AppTest  # noqa: E402

PAGES = [
    "dashboard/app.py",
    "dashboard/pages/1_Log_Monitoring.py",
    "dashboard/pages/2_Simulation_Lab.py",
    "dashboard/pages/3_Incident_Explorer.py",
    "dashboard/pages/4_Experiment_Reports.py",
]


def main() -> int:
    failures = 0
    for relative in PAGES:
        path = ROOT / relative
        app = AppTest.from_file(str(path), default_timeout=60)
        app.run()
        errors = [str(exc.value) for exc in app.exception]
        if errors:
            failures += 1
            print(f"FAIL {relative}")
            for error in errors:
                print(f"     {error.splitlines()[-1]}")
        else:
            titles = [str(m.value) for m in app.main if hasattr(m, "value")][:1]
            print(f"OK   {relative}")
    print("\nRESULT:", "ALL PAGES RENDERED" if failures == 0 else f"{failures} page(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
