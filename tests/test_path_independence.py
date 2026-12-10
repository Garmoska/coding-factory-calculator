"""Path-resolution robustness tests (spec section 7, "Path fragility").

Templates and static assets are resolved from ``Path(__file__)``, so importing
the app and rendering the page must succeed even when the process working
directory is not the repository root. These tests run a real subprocess with a
different CWD to prove that property hold under the documented import path.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

# Renders the page via the ASGI test client from an arbitrary working directory.
SMOKE_SCRIPT = """
import sys
from fastapi.testclient import TestClient
from app.main import app

with TestClient(app) as client:
    page = client.get("/")
    css = client.get("/static/css/style.css")
    js = client.get("/static/js/app.js")

print(page.status_code, css.status_code, js.status_code)
print("Calculator" in page.text)
"""


@pytest.mark.parametrize("cwd", [".", "app", "tests"])
def test_app_serves_page_from_any_working_directory(tmp_path: Path, cwd: str) -> None:
    working_dir = (REPO_ROOT / cwd).resolve()

    result = subprocess.run(
        [sys.executable, "-c", SMOKE_SCRIPT],
        cwd=str(working_dir),
        capture_output=True,
        text=True,
        timeout=120,
        env={
            "PYTHONPATH": str(REPO_ROOT),
            "SYSTEMROOT": _system_root(),
            "PATH": _path_env(),
        },
    )

    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.strip().splitlines() if line]
    assert lines[0].split() == ["200", "200", "200"], result.stdout
    assert lines[1] == "True"


def _system_root() -> str:
    import os

    return os.environ.get("SYSTEMROOT", "")


def _path_env() -> str:
    import os

    return os.environ.get("PATH", "")
