"""Guard: local browser assets must not depend on features the web target lacks.

No browser is available in this environment, so static checks stand in for the
frontend quality bar: modern-but-widely-supported syntax only, and no reliance
on server-side template variables that are not passed by the route.

These are deliberately narrow assertions tied to spec risks ("element-ID
stability", "basic accessibility") rather than a general lint pass.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = (REPO_ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
SCRIPT = (REPO_ROOT / "app" / "static" / "js" / "app.js").read_text(encoding="utf-8")
STYLESHEET = (REPO_ROOT / "app" / "static" / "css" / "style.css").read_text(
    encoding="utf-8"
)


def test_script_is_plain_vanilla_javascript() -> None:
    """Spec requires vanilla JS: no ES-module imports and no framework globals."""
    assert not re.search(r"^\s*import\s", SCRIPT, re.MULTILINE)
    assert "require(" not in SCRIPT
    for framework_global in ("React", "Vue", "angular", "$(", "jQuery"):
        assert framework_global not in SCRIPT, f"framework reference: {framework_global}"


def test_script_uses_stable_element_ids() -> None:
    """The ids consumed by app.js must exist in the template (spec risk: stability)."""
    ids_used = set(re.findall(r'"#([A-Za-z0-9_-]+)"', SCRIPT))
    assert ids_used, "app.js references no element ids"

    ids_in_template = set(re.findall(r'id="([A-Za-z0-9_-]+)"', TEMPLATE))
    missing = ids_used - ids_in_template
    assert not missing, f"app.js targets ids absent from the template: {sorted(missing)}"


def test_stylesheet_has_no_import_of_external_urls() -> None:
    """All styling is project-local; no remote font/CDN dependency (offline-safe)."""
    assert "@import" not in STYLESHEET.lower()
    external = re.findall(r"url\(\s*['\"]?(https?:|//)", STYLESHEET, re.IGNORECASE)
    assert not external, "stylesheet loads a remote resource"


def test_template_declares_lang_and_charset() -> None:
    """Basic accessibility/document hygiene (spec section 7)."""
    assert re.search(r'<html[^>]+lang="[a-zA-Z-]+"', TEMPLATE)
    assert re.search(r'<meta[^>]+charset="utf-8"', TEMPLATE, re.IGNORECASE)
    assert re.search(r'<meta[^>]+name="viewport"', TEMPLATE, re.IGNORECASE)


def test_template_uses_only_supplied_context_variables(client: TestClient) -> None:
    """No undefined Jinja2 variable is silently rendered as an empty string.

    Jinja2 renders unknown names as empty by default, so a typo'd variable would
    pass a plain 200 check. The rendered page must therefore contain no
    suspicious empty attribute values coming from template expressions.
    """
    html = client.get("/").text

    # The description meta tag is built from a context variable; it must not be blank.
    description = re.search(r'<meta name="description" content="([^"]*)"', html)
    assert description is not None
    assert description.group(1).strip(), "description rendered empty (undefined variable?)"
    assert description.group(1).strip().startswith("Calculator")


def test_template_variables_are_all_defined_in_route() -> None:
    """Every ``{{ name }}`` in the template is provided by the page route."""
    from app.routes.pages import index  # noqa: F401  (module import check)

    provided = {"app_title", "request"}
    used = set(re.findall(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)", TEMPLATE))
    # url_for is a Jinja2 global, not a context variable.
    used.discard("url_for")

    assert used <= provided, f"template uses undefined context: {sorted(used - provided)}"


def test_served_html_is_utf8_decodable_and_has_doctype(client: TestClient) -> None:
    response = client.get("/")
    body = response.content.decode("utf-8")

    assert body.lstrip().lower().startswith("<!doctype html>")
