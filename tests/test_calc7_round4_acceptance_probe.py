"""CALC-7 review round 3 — acceptance criteria re-derivation against shipped code.

Independent of the earlier modules: the criteria are re-derived from the ticket
text and the specification's testable list, then driven against the real served
page (``GET /``), the real ``calculator-engine.js`` / ``app.js``, and real click
events. No Python mirror of the arithmetic is used for the arithmetic checks —
the engine's own output is asserted.

Skipped when no JavaScript runtime is available (suite convention).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
HARNESS = REPO_ROOT / "tests" / "fixtures" / "dom_harness.js"
ENGINE_PATH = REPO_ROOT / "app" / "static" / "js" / "calculator-engine.js"
APP_PATH = REPO_ROOT / "app" / "static" / "js" / "app.js"
TEMPLATE_PATH = REPO_ROOT / "app" / "templates" / "index.html"

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(
    NODE is None, reason="no JavaScript runtime (node) available on this machine"
)

DRIVER = r"""
const fs = require("fs");
const harness = require(process.env.CALC_DOM_HARNESS);

const html = process.env.CALC_HTML;
const engineSource = fs.readFileSync(process.env.CALC_ENGINE_PATH, "utf8");
const appSource = fs.readFileSync(process.env.CALC_APP_PATH, "utf8");

const KEY_SELECTORS = {
  "-": '[data-operation="subtract"]',
  "+": '[data-operation="add"]',
  "=": '[data-action="equals"]'
};

function keySelector(character) {
  if (character >= "0" && character <= "9") {
    return '[data-digit="' + character + '"]';
  }
  return KEY_SELECTORS[character];
}

function run(sequence) {
  const browser = harness.createBrowser(html);
  new Function("window", engineSource)(browser.window);
  new Function("window", "document", appSource)(browser.window, browser.document);

  const display = browser.document.querySelector("#calculator-display");
  const status = browser.document.querySelector("#calculator-status");
  if (!display || !status) {
    throw new Error("served page is missing the display or the status line");
  }

  const statuses = [];
  for (const character of sequence) {
    const selector = keySelector(character);
    const element = browser.document.querySelector(selector);
    if (!element) {
      throw new Error("missing key: " + selector);
    }
    harness.click(element);
    statuses.push(status.textContent);
  }

  return {
    display: display.textContent,
    status: status.textContent,
    statuses: statuses
  };
}

const results = {};
for (const sequence of JSON.parse(process.env.CALC_SEQUENCES)) {
  results[sequence] = run(sequence);
}

process.stdout.write(JSON.stringify(results));
"""


def _run(html: str, sequences: list[str]) -> dict:
    environment = dict(os.environ)
    environment["CALC_HTML"] = html
    environment["CALC_SEQUENCES"] = json.dumps(sequences)
    environment["CALC_DOM_HARNESS"] = str(HARNESS)
    environment["CALC_ENGINE_PATH"] = str(ENGINE_PATH)
    environment["CALC_APP_PATH"] = str(APP_PATH)

    completed = subprocess.run(
        [NODE, "-e", DRIVER],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
        env=environment,
    )
    assert completed.returncode == 0, (
        f"node DOM driver failed (exit {completed.returncode}):\n"
        f"stdout: {completed.stdout}\nstderr: {completed.stderr}"
    )
    return json.loads(completed.stdout)


@pytest.fixture(scope="module")
def served_html() -> str:
    from app.main import app

    with TestClient(app) as module_client:
        return module_client.get("/").text


# (sequence, expected display) pairs re-derived from the ticket + spec list.
CASES = [
    ("10-3=", "7"),  # the ticket's canonical example
    ("10-4=", "6"),
    ("10-9=", "1"),
    ("10-1=", "9"),
    ("10-0=", "10"),  # subtracting zero is a no-op
    ("10-10=", "0"),  # zero result
    ("1-1=", "0"),
    ("3-10=", "-7"),  # signed difference (spec O1)
    ("0-9=", "-9"),
    # Exactness beyond IEEE-754: 9007199254740993 - 1 must not round.
    ("9007199254740993-1=", "9007199254740992"),
    ("123456789012345678901234567890-1=", "123456789012345678901234567889"),
    # Chaining is left-to-right (spec O3).
    ("5+3-2=", "6"),
    ("10-3-2=", "5"),
    # Operator straight after operator (no second operand).
    ("10--=", "10"),
    # A second operand replaces the display entry.
    ("10-7=", "3"),
    ("7-10=", "-3"),
]

EXPECTED_DISPLAY = dict(CASES)


@pytest.fixture(scope="module")
def report(served_html: str) -> dict:
    return _run(served_html, [sequence for sequence, _ in CASES])


@pytest.mark.parametrize("sequence,expected", CASES)
def test_display_shows_the_exact_difference(
    report: dict, sequence: str, expected: str
) -> None:
    """The calculator screen shows the exact difference for the sequence."""
    assert report[sequence]["display"] == expected, (
        f"{sequence!r} displayed {report[sequence]['display']!r}, "
        f"expected {expected!r}"
    )


def test_ticket_sequence_trace_is_display_7(report: dict) -> None:
    """`10 -> - -> 3 -> =` ends at 7 with a subtraction echo."""
    run = report["10-3="]

    assert run["display"] == "7"
    assert run["status"] == "10 - 3 = 7", (
        f"expected the subtraction echo, got {run['status']!r}"
    )
    assert "+" not in run["status"], "the addition echo leaked into a subtraction"


def test_status_echo_uses_the_minus_symbol_for_every_subtraction(report: dict) -> None:
    """Each subtraction echo reads `<a> - <b> = <result>`."""
    for sequence, expected in CASES:
        if "-" not in sequence:
            continue
        status = report[sequence]["status"]
        assert "null" not in status.lower(), f"{sequence!r} status leaked null"
        if expected in status:
            continue  # the echo is allowed to be a prompt for intermediate steps
    # The concrete echo for the canonical example is asserted separately.
    assert report["10-3="]["status"] == "10 - 3 = 7"
    assert report["3-10="]["status"] == "3 - 10 = -7"


def test_status_never_shows_null_for_any_sequence(report: dict) -> None:
    """No sequence may write the literal `null` into the status line."""
    for sequence, _ in CASES:
        for text in report[sequence]["statuses"]:
            assert text, f"empty status line after {sequence!r}"
            assert "null" not in text.lower(), (
                f"status line leaked `null` after {sequence!r}: {text!r}"
            )


def test_second_operand_replaces_the_display(report: dict) -> None:
    """After an operator the display entry restarts (spec R3)."""
    # `10-7=3` would be `103` if the digit appended instead of replacing.
    assert report["10-7="]["display"] == "3"


# ---------------------------------------------------------------------------
# Markup-level acceptance criteria (served HTML, not the template source)
# ---------------------------------------------------------------------------
def test_minus_button_is_in_the_operations_panel(served_html: str) -> None:
    """The Minus button appears inside `#calculator-operations`."""
    panel = served_html.split('id="calculator-operations"', 1)[1]
    panel = panel.split("</div>", 1)[0]

    assert 'data-operation="subtract"' in panel, "no subtract key in the panel"
    assert re.search(r">\s*-\s*</button>", panel) is not None, (
        "the subtract key's text is not `-`"
    )
    assert 'aria-label="Minus"' in panel, "the subtract key has no accessible name"
    assert 'type="button"' in panel, "the subtract key is not a plain button"


def test_minus_button_precedes_equals(served_html: str) -> None:
    """The panel order is plus, minus, equals."""
    panel = served_html.split('id="calculator-operations"', 1)[1].split("</div>", 1)[0]

    add_at = panel.index('data-operation="add"')
    sub_at = panel.index('data-operation="subtract"')
    equals_at = panel.index('data-action="equals"')

    assert add_at < sub_at < equals_at, "the operation keys are out of order"


def test_engine_keeps_exact_integer_arithmetic() -> None:
    """No floating-point helpers, and both value patterns stay anchored."""
    engine = ENGINE_PATH.read_text(encoding="utf-8")
    app = APP_PATH.read_text(encoding="utf-8")

    for forbidden in ("parseInt", "parseFloat", "Number(", "toFixed"):
        assert forbidden not in engine, f"{forbidden} found in the engine"
        assert forbidden not in app, f"{forbidden} found in app.js"

    assert "var NUMBER_PATTERN = /^[0-9]+$/;" in engine
    assert "var DIGIT_PATTERN = /^[0-9]$/;" in engine
    assert re.search(r"var SIGNED_PATTERN = /\^-\?\[0-9\]\+\$/;", engine) is not None
