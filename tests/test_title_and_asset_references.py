"""Regression guard: the window has exactly one visible "Calculator" title.

Spec assumption 3 requires *both* the document title and a visible in-page
window title to read "Calculator". The initial suite parametrized over ``h1``
and ``h2``, which wrongly required two headings; this module states the actual
requirement in a single, semantically correct form.
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient


def _visible_text(fragment: str) -> str:
    """Strip tags and collapse whitespace to approximate rendered text."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", fragment)).strip()


def test_visible_window_title_is_calculator(client: TestClient) -> None:
    """At least one visible h1-h3 heading reads exactly 'Calculator'."""
    html = client.get("/").text
    headings = re.findall(r"<h([1-3])[^>]*>(.*?)</h\1>", html, re.IGNORECASE | re.DOTALL)

    visible_titles = [
        text for _, inner in headings if (text := _visible_text(inner)).lower() == "calculator"
    ]

    assert visible_titles, (
        f"no visible h1-h3 heading reading 'Calculator'; found {[_visible_text(i) for _, i in headings]}"
    )


def test_document_title_and_visible_title_agree(client: TestClient) -> None:
    """Assumption 3: document <title> and in-page window title both say Calculator."""
    html = client.get("/").text

    doc_title = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    assert doc_title is not None
    assert _visible_text(doc_title.group(1)).lower() == "calculator"

    window_title = re.search(
        r'<h1[^>]*id="calculator-title"[^>]*>(.*?)</h1>',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    assert window_title is not None, "no window title element with id='calculator-title'"
    assert _visible_text(window_title.group(1)).lower() == "calculator"


def test_single_top_level_heading(client: TestClient) -> None:
    """Exactly one h1: the window title (clean, accessible document outline)."""
    html = client.get("/").text
    h1_count = len(re.findall(r"<h1[\s>]", html, re.IGNORECASE))

    assert h1_count == 1, f"expected exactly one <h1>, found {h1_count}"


def test_asset_references_are_same_origin_and_static(client: TestClient) -> None:
    """Corrected AC4 local-asset check: references resolve under /static, not a CDN.

    ``Jinja2Templates``/Starlette's ``url_for`` renders absolute URLs
    (``http://testserver/static/...``) in the test client, so origin equality
    with the request base URL — not the absence of a scheme — is the right test.
    """
    response = client.get("/")
    html = response.text
    base_url = str(response.url).rstrip("/")

    url_attributes = re.findall(
        r'(?:href|src)="([^"]+\.(?:css|js)[^"]*)"', html, re.IGNORECASE
    )
    assert url_attributes, "template references no CSS/JS assets"

    for url in url_attributes:
        assert "/static/" in url, f"asset not served from the static mount: {url}"
        assert url.startswith(base_url) or url.startswith("/"), (
            f"asset reference is not same-origin/project-local: {url}"
        )
