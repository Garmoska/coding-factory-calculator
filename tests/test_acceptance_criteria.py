"""Specification-derived acceptance tests for CALC-4 (section 5 criteria).

These tests are written independently of the shipped developer suite and encode
the technical specification directly. Where the spec imposes a constraint on the
*shape* of the repository (modularity, no inline HTML, path independence), the
assertion is made against the real files on disk as well as the real routes.

Title/heading and asset-reference assertions live in
``tests/test_title_and_asset_references.py``.
"""

from __future__ import annotations

import importlib
import inspect
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = REPO_ROOT / "app"


# --------------------------------------------------------------------------
# AC1 — importable app object from a backend module, no import errors
# --------------------------------------------------------------------------
def test_ac1_app_module_imports_cleanly_in_fresh_interpreter() -> None:
    """``import app.main`` must succeed in a subprocess with no prior imports."""
    result = subprocess.run(
        [sys.executable, "-c", "import app.main as m; print(type(m.app).__name__)"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert "FastAPI" in result.stdout


def test_ac1_module_level_app_is_fastapi_instance() -> None:
    module = importlib.import_module("app.main")

    assert isinstance(module.app, FastAPI)


def test_ac1_documented_uvicorn_target_imports() -> None:
    """The module path documented for uvicorn must import and expose ``app``."""
    result = subprocess.run(
        [sys.executable, "-c", "from app.main import app; print(app.title)"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Calculator"


# --------------------------------------------------------------------------
# AC2 — GET / returns 200 text/html
# --------------------------------------------------------------------------
def test_ac2_root_returns_200_html(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")


def test_ac2_root_is_reachable_with_static_mount_present(client: TestClient) -> None:
    """Mounting /static must not shadow the / route (ordering regression guard)."""
    root = client.get("/")
    asset = client.get("/static/css/style.css")

    assert root.status_code == 200
    assert asset.status_code == 200
    assert root.headers["content-type"].startswith("text/html")


# --------------------------------------------------------------------------
# AC3 — title assertions: see tests/test_title_and_asset_references.py
# --------------------------------------------------------------------------
def test_ac3_body_mentions_calculator(client: TestClient) -> None:
    assert "calculator" in client.get("/").text.lower()


# --------------------------------------------------------------------------
# AC4 — references/assets: see tests/test_title_and_asset_references.py
# --------------------------------------------------------------------------
def test_ac4_every_referenced_asset_is_served(client: TestClient) -> None:
    """Follow each CSS/JS reference from the rendered page through real routing."""
    html = client.get("/").text
    urls = re.findall(r'(?:href|src)="([^"]+\.(?:css|js)[^"]*)"', html, re.IGNORECASE)

    assert urls, "template references no CSS/JS assets"
    for url in urls:
        path = re.sub(r"^https?://[^/]+", "", url)
        response = client.get(path)
        assert response.status_code == 200, f"{path} -> {response.status_code}"
        assert response.content, f"{path} served an empty body"


def test_ac4_asset_content_types(client: TestClient) -> None:
    css = client.get("/static/css/style.css")
    js = client.get("/static/js/app.js")

    assert css.status_code == 200
    assert css.headers["content-type"].split(";")[0].strip() == "text/css"
    assert js.status_code == 200
    assert js.headers["content-type"].split(";")[0].strip() in {
        "application/javascript",
        "text/javascript",
        "application/x-javascript",
    }


# --------------------------------------------------------------------------
# AC5 — window container with display + controls regions; CALC-5 adds the
# ten digit keys, CALC-6 the operations panel. Every behaviour stays out of
# the markup.
# --------------------------------------------------------------------------
WINDOW_MARKUP_PATTERNS = [
    r'id="calculator"',
    r'id="calculator-display"',
    r'id="calculator-controls"',
    r'id="calculator-operations"',
]

DIGIT_BUTTON_PATTERN = re.compile(r"<button\b[^>]*>(.*?)</button>", re.IGNORECASE)


@pytest.mark.parametrize("pattern", WINDOW_MARKUP_PATTERNS)
def test_ac5_layout_regions_present(client: TestClient, pattern: str) -> None:
    html = client.get("/").text

    assert re.search(pattern, html), f"missing layout region: {pattern}"


def test_ac5_controls_region_contains_exactly_ten_digit_buttons(
    client: TestClient,
) -> None:
    """CALC-5/CALC-6: the controls region holds exactly the digits 0-9 and nothing else."""
    html = client.get("/").text
    controls = re.search(
        r'<div[^>]*id="calculator-controls"[^>]*>(.*?)</div>',
        html,
        re.DOTALL | re.IGNORECASE,
    )

    assert controls is not None, "controls region not found"
    inner = controls.group(1)
    labels = [match.group(1).strip() for match in DIGIT_BUTTON_PATTERN.finditer(inner)]

    assert labels == ["7", "8", "9", "4", "5", "6", "1", "2", "3", "0"], (
        f"unexpected keypad button order/labels: {labels}"
    )
    assert "<input" not in inner.lower()
    assert "onclick" not in inner.lower()
    assert "addEventListener" not in inner


def test_ac5_page_has_no_inline_handlers(client: TestClient) -> None:
    """Buttons are allowed inside the keypad; inline handler attributes are not."""
    html = client.get("/").text.lower()

    assert "onclick" not in html
    assert "onchange" not in html
    for inline_handler in re.findall(r"<[^>]*?\son[a-z]+\s*=", html):
        pytest.fail(f"inline event handler attribute found: {inline_handler.strip()}")

    # No inline <script> blocks: every script tag is an external, deferred asset
    # (CALC-5 app.js, CALC-6 calculator-engine.js).
    script_tags = re.findall(r"<script\b[^>]*>", html)
    assert len(script_tags) >= 1, "no script tag in the page"
    for tag in script_tags:
        assert re.search(r'src="[^"]+\.js"', tag), f"inline script block: {tag}"
        assert "defer" in tag, f"script is not deferred: {tag}"
    assert "<script>" not in html


def test_ac5_script_contains_digit_logic_only(client: TestClient) -> None:
    """app.js may implement digit entry but must not build markup or use handlers."""
    js = client.get("/static/js/app.js").text

    assert "<button" not in js.lower()
    assert "onclick" not in js.lower()
    assert "innerHTML" not in js, "behaviour must not generate HTML"
    # Vanilla constraints still hold.
    assert not re.search(r"^\s*import\s", js, re.MULTILINE)
    assert "require(" not in js


def test_ac5_controls_region_uses_grid_or_flex_layout(client: TestClient) -> None:
    """The window layout must be CSS Grid or Flexbox based (spec R5)."""
    css = client.get("/static/css/style.css").text

    assert re.search(r"display:\s*(grid|flex)", css, re.IGNORECASE), (
        "stylesheet uses neither CSS Grid nor Flexbox"
    )


# --------------------------------------------------------------------------
# AC6 — modular structure, no inline HTML in the route layer
# --------------------------------------------------------------------------
def test_ac6_directory_separation() -> None:
    templates = APP_DIR / "templates"
    static = APP_DIR / "static"

    assert templates.is_dir(), "templates directory missing under app/"
    assert static.is_dir(), "static directory missing under app/"
    assert templates != APP_DIR
    assert static != APP_DIR

    html_files = list(templates.rglob("*.html"))
    assert html_files, "no HTML templates found"
    assert any("{{" in f.read_text(encoding="utf-8") for f in html_files), (
        "no template uses Jinja2 expression syntax"
    )


def test_ac6_route_layer_contains_no_inline_html() -> None:
    pages_module = importlib.import_module("app.routes.pages")
    source = inspect.getsource(pages_module)

    assert "<!doctype" not in source.lower()
    assert "<html" not in source.lower()
    assert "TemplateResponse" in source or "Jinja2Templates" in source


def test_ac6_render_is_deterministic(client: TestClient) -> None:
    """Two renders of the page are byte-identical (i.e. template-driven)."""
    assert client.get("/").text == client.get("/").text


# --------------------------------------------------------------------------
# AC7 — requirements.txt names fastapi, uvicorn, jinja2, pytest
# --------------------------------------------------------------------------
def _requirement_names() -> set[str]:
    text = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    names: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        name = re.split(r"[<>=!~\[; ]", line, maxsplit=1)[0].strip().lower()
        if name:
            names.add(name)
    return names


@pytest.mark.parametrize("package", ["fastapi", "uvicorn", "jinja2", "pytest"])
def test_ac7_requirements_declares_package(package: str) -> None:
    assert package in _requirement_names(), f"{package} missing from requirements.txt"


def test_ac7_requirements_installable_shape() -> None:
    """Every non-comment line must be a valid-looking requirement specifier."""
    text = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    assert lines, "requirements.txt declares no requirements"
    for line in lines:
        assert re.match(
            r"^[A-Za-z0-9_.\-]+(\[[^\]]+\])?\s*([<>=!~]=?[^,\s]+)?"
            r"(\s*,\s*[<>=!~]=?[^,\s]+)*\s*$",
            line,
        ), f"malformed requirement line: {line!r}"


# --------------------------------------------------------------------------
# AC8 — README documents venv, install, start, and pytest commands
# --------------------------------------------------------------------------
README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "snippet",
    [
        "venv",
        "pip install -r requirements.txt",
        "uvicorn app.main:app",
        "pytest",
        "3.12",
    ],
)
def test_ac8_readme_documents_required_commands(snippet: str) -> None:
    assert snippet in README, f"README does not document {snippet!r}"


def test_ac8_readme_start_command_resolves_module() -> None:
    """The module path documented for uvicorn must be the real one."""
    match = re.search(r"uvicorn\s+([\w.]+):app", README)
    assert match is not None, "README documents no `uvicorn <module>:app` command"

    module = importlib.import_module(match.group(1))
    assert isinstance(module.app, FastAPI)


def test_ac8_readme_documents_host_and_port() -> None:
    assert "--host" in README
    assert "--port" in README


# --------------------------------------------------------------------------
# AC9 — startup via TestClient context manager; factory; negative cases
# --------------------------------------------------------------------------
def test_ac9_app_object_non_null_and_starts() -> None:
    from app.main import app as application

    assert application is not None
    assert isinstance(application, FastAPI)

    with TestClient(application) as scoped_client:
        response = scoped_client.get("/")
        assert response.status_code == 200
        assert "Calculator" in response.text


def test_ac9_factory_produces_independent_instances() -> None:
    from app.main import create_app

    first, second = create_app(), create_app()
    assert first is not second
    assert first.title == second.title == "Calculator"


def test_ac9_unknown_route_returns_404(client: TestClient) -> None:
    """Negative case: routes are explicit; no catch-all serves arbitrary paths."""
    assert client.get("/this-page-does-not-exist").status_code == 404


def test_ac9_missing_asset_returns_404(client: TestClient) -> None:
    """Negative case: the static mount must not synthesise missing files."""
    assert client.get("/static/css/does-not-exist.css").status_code == 404


def test_ac9_static_mount_blocks_path_traversal(client: TestClient) -> None:
    """Security: static serving must not escape STATIC_DIR."""
    for probe in (
        "/static/../config.py",
        "/static/../../requirements.txt",
        "/static/css/../../main.py",
    ):
        response = client.get(probe)
        assert response.status_code in {403, 404}, (
            f"traversal probe {probe} returned {response.status_code}"
        )
        assert "create_app" not in response.text
        assert "fastapi>" not in response.text.lower()
