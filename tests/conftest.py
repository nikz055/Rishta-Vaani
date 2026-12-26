"""Shared test setup: tests never touch the real database named in .env."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_services(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
