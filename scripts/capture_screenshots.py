"""Capture the README screenshots (section 22) from a running stack.

Requires the stack to be up (`docker compose up -d`) and Playwright:

    pip install playwright
    playwright install chromium
    python scripts/capture_screenshots.py

Every capture asserts a text string that exists only on that page, so a
mismatched image can never be committed silently.
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"

# (output filename, url, unique text that must be visible on that page)
PAGES = [
    ("01-overview.png", "http://localhost:8501/", "Executive Overview"),
    (
        "02-log-monitoring.png",
        "http://localhost:8501/Log_Monitoring",
        "Search and filter the ingested log stream",
    ),
    (
        "03-simulation-lab.png",
        "http://localhost:8501/Simulation_Lab",
        "Start a new experiment",
    ),
    (
        "04-incident-explorer.png",
        "http://localhost:8501/Incident_Explorer",
        "Incident filters",
    ),
    (
        "05-experiment-reports.png",
        "http://localhost:8501/Experiment_Reports",
        "Aggregated results by scenario",
    ),
    ("06-swagger.png", "http://localhost:8000/docs", "CloudLog Lens"),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for filename, url, marker in PAGES:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                locator = page.get_by_text(marker, exact=False).first
                locator.wait_for(state="visible", timeout=90_000)
                page.wait_for_timeout(8_000)  # let charts render
                target = OUT / filename
                page.screenshot(path=str(target), full_page=True)
                print(f"OK {filename} ({target.stat().st_size} bytes)")
            finally:
                page.close()
        browser.close()
    print("ALL PAGES CAPTURED AND VERIFIED")


if __name__ == "__main__":
    main()
