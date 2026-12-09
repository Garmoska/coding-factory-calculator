"""Shared pytest fixtures for the Calculator test suite."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client() -> Iterator[TestClient]:
    """Provide a TestClient bound to the app, exercising startup/shutdown."""
    with TestClient(app) as test_client:
        yield test_client
