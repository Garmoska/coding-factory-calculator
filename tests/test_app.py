"""Tests for application startup and the main page."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app, create_app


def test_app_object_is_constructible() -> None:
    """The backend exposes an importable, configured FastAPI instance."""
    assert isinstance(app, FastAPI)

    second_app = create_app()
    assert isinstance(second_app, FastAPI)
    assert second_app is not app


def test_app_starts_with_test_client(client: TestClient) -> None:
    """The app completes ASGI startup and shutdown cleanly."""
    assert client.app is app
    assert app.title == "Calculator"


def test_main_page_responds_with_html(client: TestClient) -> None:
    """``GET /`` returns a rendered HTML page."""
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")


def test_main_page_shows_calculator_window(client: TestClient) -> None:
    """The page title and visible window heading both read 'Calculator'."""
    html = client.get("/").text

    assert "<title>Calculator</title>" in html
    assert 'id="calculator-title"' in html
    assert "Calculator" in html
    # Window shell, display region and reserved controls region are in the DOM.
    assert 'id="calculator"' in html
    assert 'id="calculator-display"' in html
    assert 'id="calculator-controls"' in html


def test_main_page_has_no_calculator_logic(client: TestClient) -> None:
    """This ticket ships the layout only: no buttons or handlers exist yet."""
    html = client.get("/").text

    assert "<button" not in html
    assert "onclick" not in html


def test_main_page_references_project_local_assets(client: TestClient) -> None:
    """The template links a project-local stylesheet and script."""
    html = client.get("/").text

    assert "/static/css/style.css" in html
    assert "/static/js/app.js" in html
