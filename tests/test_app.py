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
    # Window shell, display region, numeric keypad and (CALC-6) operations panel.
    assert 'id="calculator"' in html
    assert 'id="calculator-display"' in html
    assert 'id="calculator-controls"' in html
    assert 'id="calculator-operations"' in html


def test_main_page_has_no_inline_calculator_logic(client: TestClient) -> None:
    """Interactive behaviour is external only: no inline handlers or scripts.

    CALC-5 adds the digit keypad and CALC-6 the operations panel, so buttons are
    expected; what stays forbidden is behaviour embedded in the markup. The two
    <script> tags are the deferred external assets: the pure calculation engine
    and the UI wiring.
    """
    html = client.get("/").text
    lowered = html.lower()

    assert "onclick" not in lowered
    assert "onchange" not in lowered
    assert "onsubmit" not in lowered
    # Only deferred external assets; no inline JS blocks.
    assert lowered.count("<script") == lowered.count("</script>") == 2, ("unexpected inline scripts")
    assert "calculator-engine.js" in lowered
    assert "app.js" in lowered


def test_main_page_references_project_local_assets(client: TestClient) -> None:
    """The template links a project-local stylesheet and scripts."""
    html = client.get("/").text

    assert "/static/css/style.css" in html
    assert "/static/js/calculator-engine.js" in html
    assert "/static/js/app.js" in html

    # The engine must load before the UI wiring that consumes it.
    assert html.index("/static/js/calculator-engine.js") < html.index(
        "/static/js/app.js"
    )
