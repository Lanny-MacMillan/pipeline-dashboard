"""Open the deployed Streamlit app and wake it up if it has gone to sleep.

python scripts/keep_awake.py https://your-app.streamlit.app
"""

import sys

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

WAKE_BUTTON = "Yes, get this app back up!"


def main(url: str) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        try:
            page.get_by_role("button", name=WAKE_BUTTON).click(timeout=15_000)
            print("App was asleep; clicked the wake button.")
            page.wait_for_timeout(90_000)  # give it time to boot
        except PlaywrightTimeout:
            print("App is awake.")
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1])
