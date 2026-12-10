"""Independent acceptance check: the README command is executable as written.

Spec acceptance criterion 8 requires *copy-pasteable* commands, and section 10
("Definition of done") requires the README commands to match the commands
actually used. Existing tests only assert on substrings (`uvicorn app.main:app`,
`--host`, `--port`). This module closes that gap by parsing the documented
`uvicorn` invocation out of ``README.md``, launching exactly that target on a
free port (with a substituted port), and asserting the served page and its
assets respond over real HTTP.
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
README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
STARTUP_TIMEOUT_SECONDS = 60.0


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _documented_uvicorn_command() -> list[str]:
    """Extract the README's `uvicorn <module>:app ...` line as an argv list."""
    match = re.search(r"^\s*uvicorn\s+(\S+)(.*)$", README, re.MULTILINE)
    assert match is not None, "README documents no `uvicorn ...` command"

    target, rest = match.group(1), match.group(2)
    flags = [token for token in rest.split() if not token.startswith("#")]
    return [sys.executable, "-m", "uvicorn", target, *flags]


def test_documented_command_uses_real_module_target() -> None:
    """The documented ASGI target must be an importable `module:attribute`."""
    command = _documented_uvicorn_command()
    target = command[3]

    assert ":" in target, f"documented target is not module:attribute -> {target!r}"
    module_path, attribute = target.split(":", 1)

    import importlib

    module = importlib.import_module(module_path)
    assert hasattr(module, attribute), f"{module_path} exposes no {attribute!r}"


@pytest.fixture(scope="module")
def documented_server() -> Iterator[str]:
    """Run the documented command (port substituted) and yield its base URL."""
    command = _documented_uvicorn_command()
    port = _free_port()

    # Substitute the documented port with a free one so the test is deterministic
    # and cannot collide with a developer's running instance.
    if "--port" in command:
        command[command.index("--port") + 1] = str(port)
    else:  # pragma: no cover - README is required to document a port
        command += ["--port", str(port)]
    # --reload spawns a supervisor process; drop it for deterministic teardown
    # while still exercising the documented target/host/port.
    command = [token for token in command if token != "--reload"]
    command += ["--log-level", "warning"]

    process = subprocess.Popen(
        command,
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
            with urllib.request.urlopen(f"{base_url}/", timeout=1.0) as response:
                if response.status == 200:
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
        pytest.fail(f"documented command did not serve {base_url}: {stderr[-2000:]}")

    try:
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def test_documented_command_serves_calculator_page(documented_server: str) -> None:
    """The command as documented yields the Calculator page and its assets."""
    with urllib.request.urlopen(f"{documented_server}/", timeout=10) as response:
        assert response.status == 200
        assert response.headers["Content-Type"].startswith("text/html")
        body = response.read().decode("utf-8")

    title = re.search(r"<title>(.*?)</title>", body, re.IGNORECASE | re.DOTALL)
    assert title is not None
    assert title.group(1).strip().lower() == "calculator"

    for asset, expected in (
        ("/static/css/style.css", "text/css"),
        ("/static/js/app.js", "text/javascript"),
    ):
        with urllib.request.urlopen(f"{documented_server}{asset}", timeout=10) as response:
            assert response.status == 200, f"{asset} -> {response.status}"
            assert response.headers["Content-Type"].split(";")[0].strip() == expected
            assert response.read(), f"{asset} served an empty body"
