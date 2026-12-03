"""Smoke test: every dashboard page renders against the published data without errors."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).parents[1] / "app.py")
DATA = Path(__file__).parents[1] / "data"


@pytest.mark.skipif(not (DATA / "manifest.json").exists(), reason="no published data yet")
def test_every_page_renders():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    for page in at.sidebar.selectbox[0].options:
        at.sidebar.selectbox[0].select(page).run()
        assert not at.exception, f"{page}: {at.exception}"
