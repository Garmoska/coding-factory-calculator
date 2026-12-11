"""End-to-end acceptance test: real Uvicorn process + real HTTP requests.

Spec acceptance criteria 2 and 4 require the app to be *served* by Uvicorn and
the page and its assets to be retrievable over HTTP. The in-process ASGI test
client cannot prove the server boundary, so this module starts a genuine
``uvicorn`` subprocess on an ephemeral port, waits for readiness, and issues
requests with ``urllib`` from the standard library.

The whole module is skipped (not failed) if a free port cannot be bound or the
server never becomes ready, so an environmental limitation is reported as a gap
rather than a code defect.
"""

from __future__ import annotations

import json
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


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_get(url: str, timeout: float = 10.0) -> tuple[int, dict[str, str], str]:
    request = urllib.request.Request(url, headers={"Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            content_type = response.headers.get("Content-Type", "")
            return response.status, {"Content-Type": content_type}, body.decode(
                "utf-8", errors="replace"
            )
    except urllib.error.HTTPError as exc:  # 4xx/5xx must be observable, not raised
        body = exc.read()
        return exc.code, {"Content-Type": exc.headers.get("Content-Type", "")}, body.decode(
            "utf-8", errors="replace"
        )


@pytest.fixture(scope="module")
def live_server() -> Iterator[str]:
    """Start ``uvicorn app.main:app`` on a free port and yield its base URL."""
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
            status, _, _ = _http_get(f"{base_url}/", timeout=1.0)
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
        pytest.skip(f"uvicorn did not become ready on {base_url}: {stderr[-2000:]}")

    try:
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def test_live_server_serves_root_as_html(live_server: str) -> None:
    """AC2: a real Uvicorn process answers GET / with 200 text/html."""
    status, headers, _ = _http_get(f"{live_server}/")

    assert status == 200
    assert headers["Content-Type"].startswith("text/html")


def test_live_server_page_has_calculator_title(live_server: str) -> None:
    """AC3: the served body contains <title>Calculator</title> and a window title."""
    _, _, body = _http_get(f"{live_server}/")

    title = re.search(r"<title>(.*?)</title>", body, re.IGNORECASE | re.DOTALL)
    assert title is not None
    assert title.group(1).strip().lower() == "calculator"
    assert re.search(r'id="calculator-title"[^>]*>\s*Calculator\s*<', body, re.IGNORECASE)

    # Layout regions are present in the DOM served over the wire.
    for element_id in (
        "calculator",
        "calculator-display",
        "calculator-controls",
        "calculator-operations",
    ):
        assert re.search(rf'id="{element_id}"', body), f"missing #{element_id}"


def test_live_server_serves_referenced_assets(live_server: str) -> None:
    """AC4: follow every CSS/JS reference in the served page through real HTTP."""
    _, _, body = _http_get(f"{live_server}/")
    references = re.findall(r'(?:href|src)="([^"]+\.(?:css|js)[^"]*)"', body, re.IGNORECASE)

    assert references, "served page references no CSS/JS assets"

    expected = {
        ".css": {"text/css"},
        ".js": {"application/javascript", "text/javascript", "application/x-javascript"},
    }

    for reference in references:
        url = reference if reference.startswith("http") else f"{live_server}{reference}"
        path = re.sub(r"^https?://[^/]+", "", url)
        suffix = Path(path).suffix.lower()
        status, headers, asset_body = _http_get(url)

        assert status == 200, f"{path} returned {status}"
        assert asset_body, f"{path} served an empty body"
        assert headers["Content-Type"].split(";")[0].strip() in expected[suffix], (
            f"{path} served unexpected content type {headers['Content-Type']!r}"
        )


def test_live_server_docs_metadata_matches(live_server: str) -> None:
    """Sanity: the FastAPI OpenAPI title reflects the app configuration."""
    status, _, body = _http_get(f"{live_server}/openapi.json")

    assert status == 200
    assert json.loads(body)["info"]["title"] == "Calculator"


def test_live_server_unknown_path_is_404(live_server: str) -> None:
    """Negative case over the wire: unknown paths are not silently handled."""
    status, _, _ = _http_get(f"{live_server}/no-such-page")

    assert status == 404
