"""Fixtures every test file shares. Run the tests with: uv run --with pytest --with httpx --with pyyaml pytest"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # hue.py sits at the repository's root
import hue  # noqa: E402
from home import sample_snapshot  # noqa: E402


@pytest.fixture
def res():
    return hue.index(sample_snapshot())


@pytest.fixture
def want(tmp_path):
    path = tmp_path / "layout.yaml"
    path.write_text(hue.export(sample_snapshot(), "a sample home"), encoding="utf-8")
    return hue.load(path)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(hue.time, "sleep", lambda seconds: None)
