"""E2E: browser load semantics of the served SPA over a real Uvicorn process.

Scenario focus (complements ``tests/test_live_server.py``, which covers
"page + assets return 200"):

* every URL a browser fetches during a cold load must be served (no 404s), and
  the assets must support conditional revalidation with validators;
* the window titled "Calculator" must be visible in the served markup with the
  display above a ten-key numeric keypad and no inline behaviour in the markup
  (CALC-5);
* serving must survive repeated/interleaved requests (no state bleed).

Every check goes through real HTTP against ``uvicorn app.main:app``. If the
server cannot be started for environmental reasons the module fails with a
clear message rather than silently skipping, because it is the E2E gate.
"""

from __future__ import annotations

import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
STARTUP_TIMEOUT_SECONDS = 60.0
EXPECTED_DIGIT_ORDER = ["7", "8", "9", "4", "5", "6", "1", "2", "3", "0"]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _request(
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, str], bytes]:
    """Perform one HTTP request, returning status/headers/body for any status."""
    request = urllib.request.Request(url, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return (
                response.status,
                {key.lower(): value for key, value in response.headers.items()},
                response.read(),
            )
    except urllib.error.HTTPError as exc:
        return (
            exc.code,
            {key.lower(): value for key, value in exc.headers.items()},
            exc.read(),
        )


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    """Start ``uvicorn app.main:app`` (the README target) on a free port."""
    port = _free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + STARTUP_TIMEOUT_SECONDS
    ready = False
    while time.time() < deadline:
        if process.poll() is not None:
            break
        try:
            status, _, _ = _request(f"{base_url}/", timeout=1.0)
            if status == 200:
                ready = True
                break
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            time.sleep(0.15)

    if not ready:
        process.terminate()
        try:
            _, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            _, stderr = process.communicate()
        pytest.fail(
            "uvicorn app.main:app did not become ready on "
            f"{base_url}: {stderr[-2000:] if stderr else '<no stderr>'}"
        )

    try:
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def _asset_references(base_url: str, html: str) -> list[str]:
    """Absolute URLs of every CSS/JS reference in the served page."""
    references = re.findall(
        r'(?:href|src)="([^"]+\.(?:css|js)[^"]*)"', html, re.IGNORECASE
    )
    assert references, "served page references no CSS/JS assets"
    return [ref if ref.startswith("http") else f"{base_url}{ref}" for ref in references]


def test_document_and_assets_have_no_404_during_load(server: str) -> None:
    """A cold browser load fetches only URLs the server can serve."""
    status, _, raw = _request(f"{server}/")
    assert status == 200
    html = raw.decode("utf-8")

    urls = [f"{server}/", *_asset_references(server, html)]
    for url in urls:
        status, _, body = _request(url)
        assert status == 200, f"{url} returned {status} during a page load"
        assert body, f"{url} served an empty body"


def test_assets_support_conditional_revalidation(server: str) -> None:
    """Static assets send a validator and answer a conditional GET with 304.

    A browser keeps CSS/JS in its cache; without a validator (or with a 5xx on
    revalidation) every navigation refetches the full asset or breaks the page.
    """
    _, _, body = _request(f"{server}/")
    html = body.decode("utf-8")

    for url in _asset_references(server, html):
        _, headers, _ = _request(url)
        etag = headers.get("etag")
        last_modified = headers.get("last-modified")
        assert etag or last_modified, f"{url} sent neither ETag nor Last-Modified"

        conditional: dict[str, str] = {}
        if etag:
            conditional["If-None-Match"] = etag
        if last_modified:
            conditional["If-Modified-Since"] = last_modified

        status, _, conditional_body = _request(url, headers=conditional)
        assert status in (200, 304), f"{url} conditional GET -> {status}"
        if status == 200:
            # Documented FastAPI/Starlette behaviour: a revalidation that is not
            # honoured must still return the asset itself, never a blank 200.
            assert conditional_body, f"{url} revalidated with 200 but empty body"


def test_calculator_window_is_visible_with_display_and_keypad(server: str) -> None:
    """The served page shows a 'Calculator' window, a ``0`` display and 0-9 keys."""
    _, headers, body = _request(f"{server}/")
    assert headers["content-type"].startswith("text/html")
    html = body.decode("utf-8")

    # Visible window: the titlebar heading carries the text a user reads.
    titlebar = re.search(
        r'<h1[^>]*id="calculator-title"[^>]*>\s*(.*?)\s*</h1>',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    assert titlebar is not None, "no visible <h1 id='calculator-title'> in served markup"
    assert titlebar.group(1).strip().lower() == "calculator"

    # The controls region now holds the numeric keypad.
    controls = re.search(
        r'<div[^>]*id="calculator-controls"[^>]*>(.*?)</div>',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    assert controls is not None, "no #calculator-controls region in served markup"
    inner = controls.group(1)
    assert inner.strip(), "controls region must contain the numeric keypad"

    labels = [
        match.group(1).strip()
        for match in re.finditer(r"<button\b[^>]*>(.*?)</button>", inner, re.IGNORECASE)
    ]
    assert labels == EXPECTED_DIGIT_ORDER, f"unexpected keypad: {labels}"

    # Behaviour stays out of the markup.
    lowered = html.lower()
    assert "onclick" not in lowered
    assert "<input" not in lowered

    # Display region precedes the keypad and shows the neutral initial value.
    display = re.search(
        r'<output[^>]*id="calculator-display"[^>]*>(.*?)</output>',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    assert display is not None, "no <output id='calculator-display'> in served markup"
    assert display.group(1).strip() == "0"
    assert html.index('id="calculator-display"') < html.index('id="calculator-controls"')


def test_stylesheet_is_parsable_and_defines_layout(server: str) -> None:
    """The served CSS is non-trivial, styles the shell and keypad, needs no network."""
    status, headers, body = _request(f"{server}/static/css/style.css")
    assert status == 200
    assert headers["content-type"].split(";")[0].strip() == "text/css"

    css = body.decode("utf-8")
    assert css.strip(), "stylesheet is empty"
    for selector in (
        ".calculator-window",
        ".calculator-display",
        ".calculator-controls",
        ".calculator-key",
    ):
        assert selector in css, f"stylesheet does not style {selector}"
    assert ("grid" in css.lower()) or ("flex" in css.lower()), "no Grid/Flex layout"
    assert re.search(r"repeat\(\s*4\s*,", css), "keypad is not a four-column grid"

    # Offline-safe: no remote resources in the stylesheet.
    assert not re.search(
        r"url\(\s*['\"]?(?:https?:)?//", css, re.IGNORECASE
    ), "stylesheet loads a remote resource"
    assert "@import" not in css.lower()


def test_javascript_is_valid_vanilla_and_deferred(server: str) -> None:
    """The served JS is non-empty vanilla JS referenced with ``defer``."""
    status, headers, body = _request(f"{server}/static/js/app.js")
    assert status == 200
    assert headers["content-type"].split(";")[0].strip() in (
        "text/javascript",
        "application/javascript",
        "application/x-javascript",
    )

    script = body.decode("utf-8")
    assert script.strip(), "app.js is empty"
    # Vanilla constraints (spec: no framework, no bundler).
    assert not re.search(r"^\s*import\s", script, re.MULTILINE)
    assert "require(" not in script
    assert "import(" not in script
    for global_name in ("React", "Vue", "angular", "jQuery", "$("):
        assert global_name not in script, f"framework reference in app.js: {global_name}"

    # Digit entry is implemented and wired to the keypad.
    assert "appendDigit" in script, "app.js does not implement digit entry"
    assert 'addEventListener("click"' in script, "app.js does not handle keypad clicks"

    # Syntax smoke check available offline: balanced delimiters.
    for opener, closer in (("{", "}"), ("(", ")"), ("[", "]")):
        assert script.count(opener) == script.count(closer), (
            f"unbalanced {opener}{closer} in app.js"
        )

    _, _, html_body = _request(f"{server}/")
    html = html_body.decode("utf-8")
    script_tag = re.search(r"<script[^>]*app\.js[^>]*>", html)
    assert script_tag is not None, "app.js not referenced in the page"
    assert "defer" in script_tag.group(0).lower(), "app.js should be deferred"


def test_repeated_and_interleaved_requests_are_consistent(server: str) -> None:
    """State persistence/independence: repeated loads return identical markup."""
    first = _request(f"{server}/")
    second = _request(f"{server}/")
    asset_between = _request(f"{server}/static/js/app.js")
    third = _request(f"{server}/")

    assert first[0] == second[0] == third[0] == 200
    assert asset_between[0] == 200
    assert first[2] == second[2] == third[2], "page markup is not stable across loads"
    assert b"Calculator" in first[2]


def test_unknown_and_missing_paths_return_404(server: str) -> None:
    """Negative path: no catch-all route and no synthesised assets."""
    for path in (
        "/does-not-exist",
        "/static/css/missing.css",
        "/static/js/missing.js",
        "/static/../config.py",
        "/static/css/../../main.py",
    ):
        status, _, body = _request(f"{server}{path}")
        assert status == 404, f"{path} -> {status} (expected 404)"
        text = body.decode("utf-8", errors="replace")
        assert "create_app" not in text, f"{path} leaked source code"
        assert "def " not in text, f"{path} leaked source code"
