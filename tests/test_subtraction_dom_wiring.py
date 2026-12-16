"""CALC-7 — end-to-end UI wiring: real served markup + real shipped scripts.

The rest of the suite either mirrors the engine in Python or inspects the JS
text. Neither proves the *DOM* path the ticket describes:

    1. Enter the first number.            -> click digits
    2. Press the Minus (-) button.        -> click [data-operation="subtract"]
    3. Enter the second number.           -> click digits
    4. Press the Equals (=) button.       -> click [data-action="equals"]
    5. The calculator displays the result -> #calculator-display textContent

This module drives exactly that path. It takes the HTML the application serves
on ``GET /`` (real route, real Jinja template), loads the *shipped* scripts in
the same order the page declares them, and dispatches click events on the real
buttons. The only test-local code is a minimal DOM harness
(``tests/fixtures/dom_harness.js``); no calculator logic is duplicated, so a
mismatch between markup, wiring and engine shows up here.

Skipped when no JavaScript runtime is available (same policy as
``tests/test_subtraction_engine_behavior.py``).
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

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(
    NODE is None, reason="no JavaScript runtime (node) available on this machine"
)

# Replays a click sequence on the real page and reports what the user would see.
# A missing key is reported (not thrown) so a negative-control run can assert it.
DRIVER = r"""
const fs = require("fs");
const harness = require(process.env.CALC_DOM_HARNESS);

const sequences = JSON.parse(process.env.CALC_SEQUENCES);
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
  if (!Object.prototype.hasOwnProperty.call(KEY_SELECTORS, character)) {
    throw new Error("unsupported key: " + JSON.stringify(character));
  }
  return KEY_SELECTORS[character];
}

function bootstrap() {
  const browser = harness.createBrowser(html);
  const windowObject = browser.window;
  const document = browser.document;
  new Function("window", engineSource)(windowObject);
  new Function("window", "document", appSource)(windowObject, document);
  return { windowObject: windowObject, document: document };
}

function run(sequence) {
  // Each sequence gets a fresh browser: the app's own bootstrap sets the
  // initial display, so no test-local state juggling is needed.
  const session = bootstrap();
  const document = session.document;
  const display = document.querySelector("#calculator-display");
  const status = document.querySelector("#calculator-status");
  if (!display) {
    throw new Error("no #calculator-display in the served page");
  }

  let afterOperator = null;
  let missingKey = null;

  for (const character of sequence) {
    const selector = keySelector(character);
    const element = document.querySelector(selector);
    if (!element) {
      missingKey = selector;
      break;
    }
    harness.click(element);
    if (character === "-") {
      afterOperator = {
        display: display.textContent,
        status: status ? status.textContent : null
      };
    }
  }

  return {
    display: display.textContent,
    status: status ? status.textContent : null,
    afterOperator: afterOperator,
    missingKey: missingKey
  };
}

const runs = {};
for (const sequence of sequences) {
  runs[sequence] = run(sequence);
}

const inspection = bootstrap();
const minusKey = inspection.document.querySelector('[data-operation="subtract"]');

process.stdout.write(
  JSON.stringify({
    runs: runs,
    minusKey: minusKey
      ? {
          tagName: minusKey.tagName,
          textContent: minusKey.textContent.trim(),
          ariaLabel: minusKey.getAttribute("aria-label"),
          type: minusKey.getAttribute("type"),
          operation: minusKey.dataset.operation,
          className: minusKey.className
        }
      : null
  })
);
"""


def _run_driver(html: str, sequences: list[str]) -> dict:
    """Load the served page + shipped scripts in Node and replay the clicks."""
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
        timeout=60,
        check=False,
        env=environment,
    )
    assert completed.returncode == 0, (
        f"node DOM driver failed (exit {completed.returncode}):\n"
        f"stdout: {completed.stdout}\nstderr: {completed.stderr}"
    )
    return json.loads(completed.stdout)


SEQUENCES = [
    # The ticket's sequence, end to end.
    "10-3=",
    # Neighbours and the signed-difference contract.
    "7-3=",
    "100-100=",
    "3-10=",
    "5-=",
    # Second-operand entry replaces the display.
    "10-37",
    # Chaining stays left-to-right.
    "5+3-2=",
    # Regression: addition is untouched.
    "125+75=",
    # A new calculation after a result.
    "3-10=+3=",
]

EXPECTED_DISPLAY = {
    "10-3=": "7",
    "7-3=": "4",
    "100-100=": "0",
    "3-10=": "-7",
    "5-=": "5",
    "10-37": "37",
    "5+3-2=": "6",
    "125+75=": "200",
    "3-10=+3=": "-4",
}


@pytest.fixture(scope="module")
def served_html() -> str:
    """The HTML the application really serves on ``GET /``."""
    from app.main import app

    with TestClient(app) as module_client:
        return module_client.get("/").text


@pytest.fixture(scope="module")
def dom_report(served_html: str) -> dict:
    """One Node run against the real served page, shared by the tests below."""
    return _run_driver(served_html, SEQUENCES)


@pytest.mark.parametrize(("sequence", "expected"), sorted(EXPECTED_DISPLAY.items()))
def test_display_shows_the_result_after_the_click_sequence(
    dom_report: dict, sequence: str, expected: str
) -> None:
    """AC2/AC6: clicking the real keys leaves the expected text in the display."""
    assert dom_report["runs"][sequence]["missingKey"] is None
    assert dom_report["runs"][sequence]["display"] == expected


def test_ticket_sequence_10_minus_3_equals_7_in_the_display(dom_report: dict) -> None:
    """AC2/AC6: the ticket's worked example, clicked end to end."""
    assert dom_report["runs"]["10-3="]["display"] == "7"


def test_minus_button_exists_with_the_expected_accessible_name(dom_report: dict) -> None:
    """AC1/R1/R7: the real page renders a non-submitting, labelled Minus key."""
    key = dom_report["minusKey"]

    assert key is not None, 'no [data-operation="subtract"] key in the served page'
    assert key["textContent"] == "-"
    assert key["ariaLabel"] == "Minus"
    assert key["type"] == "button"
    assert key["operation"] == "subtract"
    assert "calculator-key" in key["className"].split()


def test_pressing_minus_keeps_the_first_operand_visible_and_prompts(
    dom_report: dict,
) -> None:
    """AC3/AC4: after `10 -` the display still shows `10` and the user is prompted."""
    after_operator = dom_report["runs"]["10-3="]["afterOperator"]

    assert after_operator is not None
    assert after_operator["display"] == "10"
    assert after_operator["status"], "status line is empty after pressing Minus"
    assert after_operator["status"].lower() != "0"


def test_status_echo_uses_the_minus_symbol_and_the_displayed_result(
    dom_report: dict,
) -> None:
    """R6/AC7: the echo reads `10 - 3 = 7`, not `10 + 3 = 7`."""
    echo = dom_report["runs"]["10-3="]["status"]

    assert echo == "10 - 3 = 7"
    assert " + " not in echo


def test_status_echo_for_a_negative_difference_matches_the_display(
    dom_report: dict,
) -> None:
    """R6: the echo reproduces the signed result the display shows."""
    run = dom_report["runs"]["3-10="]

    assert run["display"] == "-7"
    assert run["status"] == "3 - 10 = -7"


def test_addition_echo_is_unchanged(dom_report: dict) -> None:
    """R8: the addition echo keeps reading `125 + 75 = 200`."""
    run = dom_report["runs"]["125+75="]

    assert run["display"] == "200"
    assert run["status"] == "125 + 75 = 200"


def test_equals_after_minus_shows_the_entered_operand(dom_report: dict) -> None:
    """O4: `5 - =` mirrors `5 + =` — the display shows `5`."""
    assert dom_report["runs"]["5-="]["display"] == "5"


def test_chained_mixed_operators_are_left_to_right_in_the_ui(dom_report: dict) -> None:
    """O3/AC9: `5 + 3 - 2 =` displays `6`."""
    assert dom_report["runs"]["5+3-2="]["display"] == "6"


# --------------------------------------------------------------------------
# Negative control — the DOM witness is load-bearing
# --------------------------------------------------------------------------
def test_without_the_minus_key_the_ticket_sequence_cannot_complete(
    served_html: str,
) -> None:
    """Negative control: removing the Minus key from the markup breaks the flow.

    Proves the assertions above are not vacuous: the DOM witness depends on the
    shipped Minus key actually being present and reachable. The page is only
    edited in memory (the served template on disk is untouched).
    """
    stripped = re.sub(
        r'<button[^>]*data-operation="subtract"[^>]*>[^<]*</button>',
        "",
        served_html,
    )
    assert 'data-operation="subtract"' not in stripped, "probe did not remove the key"
    assert 'data-digit="1"' in stripped, "probe removed more than the Minus key"

    report = _run_driver(stripped, ["10-3="])

    assert report["minusKey"] is None
    assert report["runs"]["10-3="]["missingKey"] == '[data-operation="subtract"]'
    assert report["runs"]["10-3="]["display"] != "7", (
        "the ticket result must not be reachable without the Minus key"
    )
