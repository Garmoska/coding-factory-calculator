"""CALC-7 review round 2 — the status echo must never print `null`.

`describeResult`'s awaiting branch builds `firstOperand + " = " + firstOperand`.
`applyEquals` clears `firstOperand` to `null`, so that branch is only correct
while a real operand is present. Two independent things keep `null` out of
`#calculator-status`:

1. the engine's `applyOperation` always carries a real operand into an awaiting
   state (`state.firstOperand`, or `state.currentEntry`), so an awaiting state
   reached from the UI always has one;
2. `describeResult` guards the branch on `firstOperand` being a non-empty
   string, so a state that is awaiting an operand without one (however it was
   produced) falls back to the idle prompt instead of echoing `null = null`.

This module drives the *shipped* scripts through the real DOM harness for the
exact sequence raised in review (`1 0 - 3 = - =`) and its neighbours, and pins
both layers: the DOM behaviour and the guard's presence in `describeResult`.

Skipped when no JavaScript runtime is available (same policy as
`tests/test_subtraction_dom_wiring.py`).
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

# The operand guard inside `describeResult`, matched by shape so re-indentation
# of app.js does not break these assertions.
OPERAND_GUARD_PATTERN = re.compile(
    r"""if\s*\(\s*
          typeof\s+before\.firstOperand\s*!==\s*"string"
          \s*\|\|\s*
          before\.firstOperand\s*===\s*""
        \s*\)\s*\{\s*
          return\s+IDLE_STATUS;\s*
        \}""",
    re.DOTALL | re.VERBOSE,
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
  return (character >= "0" && character <= "9")
    ? '[data-digit="' + character + '"]'
    : KEY_SELECTORS[character];
}

function run(sequence) {
  const browser = harness.createBrowser(html);
  new Function("window", engineSource)(browser.window);
  new Function("window", "document", appSource)(browser.window, browser.document);

  const display = browser.document.querySelector("#calculator-display");
  const status = browser.document.querySelector("#calculator-status");
  if (!display || !status) {
    throw new Error("served page is missing #calculator-display or #calculator-status");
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
    """Replay `sequences` on the served page using real click events."""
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
    # The exact sequence from the review finding: operator then = after a result.
    "10-3=-=",
    "10-3=+=",
    # Same shape reached through addition, and from a negative result.
    "3-10=-=",
    "3-10=+=",
    # Operator pressed after a result, no equals yet (status is the prompt).
    "10-3=-",
    # A second operator immediately after the first (no second operand entered).
    "10--=",
]


@pytest.fixture(scope="module")
def served_html() -> str:
    from app.main import app

    with TestClient(app) as module_client:
        return module_client.get("/").text


@pytest.fixture(scope="module")
def dom_report(served_html: str) -> dict:
    return _run(served_html, SEQUENCES)


@pytest.mark.parametrize("sequence", SEQUENCES)
def test_status_never_shows_the_literal_null(dom_report: dict, sequence: str) -> None:
    """The status line is user-visible copy: no `null` may ever appear in it."""
    run = dom_report[sequence]

    assert run["statuses"], "no status text was recorded"
    for text in run["statuses"]:
        assert text, "status line is empty"
        assert "null" not in text.lower(), (
            f"status line leaked a null operand after {sequence!r}: {text!r}"
        )
    assert "null" not in run["status"].lower()


def test_review_sequence_10_3_minus_equals_minus_equals_keeps_a_valid_echo(
    dom_report: dict,
) -> None:
    """`1 0 - 3 = - =` completes as a single-operand echo, not `null = null`."""
    run = dom_report["10-3=-="]

    assert run["display"] == "7"
    assert run["status"] == "7 = 7"


def test_signed_result_operator_equals_echo_uses_the_result(dom_report: dict) -> None:
    """The negative result is the operand echoed after `- =`."""
    assert dom_report["3-10=-="]["status"] == "-7 = -7"


# --------------------------------------------------------------------------
# The guard itself — `describeResult` must refuse a missing operand
# --------------------------------------------------------------------------
def test_describe_result_guards_the_awaiting_branch_on_a_real_operand() -> None:
    """The awaiting branch is only valid while `firstOperand` is a string."""
    source = APP_PATH.read_text(encoding="utf-8")
    body = source.split("function describeResult(", 1)[1].split("\n  }", 1)[0]

    assert OPERAND_GUARD_PATTERN.search(body) is not None, (
        "describeResult's awaiting branch is not guarded on a non-empty "
        "string firstOperand — a missing operand would echo `null = null`"
    )


def test_guard_precedes_the_awaiting_branch() -> None:
    """Order matters: the guard must run before the awaiting echo is built."""
    source = APP_PATH.read_text(encoding="utf-8")
    body = source.split("function describeResult(", 1)[1].split("\n  }", 1)[0]

    guard = OPERAND_GUARD_PATTERN.search(body)
    awaiting = re.search(r"if\s*\(\s*before\.awaitingOperand\s*\)", body)

    assert guard is not None and awaiting is not None
    assert guard.start() < awaiting.start(), (
        "the operand guard must run before the awaiting branch echoes the operand"
    )


def test_guard_returns_the_idle_prompt_not_an_empty_string() -> None:
    """The fallback is valid copy, so the status line is never blank."""
    source = APP_PATH.read_text(encoding="utf-8")
    body = source.split("function describeResult(", 1)[1].split("\n  }", 1)[0]

    assert "return IDLE_STATUS;" in body
    assert 'IDLE_STATUS = "Enter digits' in source
