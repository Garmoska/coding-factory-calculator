"""Tests for static asset serving (guards the CSS/JS references through routing)."""

import pytest
from fastapi.testclient import TestClient

ASSET_CASES = [
    ("/static/css/style.css", "text/css"),
    ("/static/js/app.js", "javascript"),
]


@pytest.mark.parametrize(("url", "expected_content_type"), ASSET_CASES)
def test_static_asset_is_served(
    client: TestClient, url: str, expected_content_type: str
) -> None:
    """Each referenced asset returns 200 with the expected content type."""
    response = client.get(url)

    assert response.status_code == 200
    assert expected_content_type in response.headers["content-type"]
    assert response.content


def test_stylesheet_contains_layout_rules(client: TestClient) -> None:
    """The served stylesheet defines the calculator window styles."""
    css = client.get("/static/css/style.css").text

    assert ".calculator-window" in css


def test_script_bootstraps_app_shell(client: TestClient) -> None:
    """The served script is the app bootstrap module."""
    js = client.get("/static/js/app.js").text

    assert "calculator:ready" in js
