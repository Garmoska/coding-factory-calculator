"""CALC-7 — end-to-end validation of the user-visible status copy.

The review round 2 finding claimed that ``1 0 - 3 = - =`` writes the literal
text ``null = null`` into ``#calculator-status``. ``#calculator-status`` is
``role="status"`` user-visible copy, so this module validates it the way a user
meets it: over the real HTTP boundary, with the shipped scripts, through real
clicks, reading the status text after *every* key press.

Boundaries crossed
------------------
The boundaries are the same ones the E2E gate module crosses — this module
imports its ``live_server`` and ``served_page`` fixtures, so there is a single
server harness rather than a second one (see
``tests/test_e2e_subtraction_user_flow.py``):

1. a genuine ``uvicorn app.main:app`` subprocess on a free port;
2. the page and every ``<script src>`` fetched over real HTTP;
3. the shipped ``calculator-engine.js`` then ``app.js`` evaluated in page order;
4. real click events dispatched on the ``<button>`` elements of the served page;
5. assertions on what the user reads: ``#calculator-display`` and
   ``#calculator-status``.

The only test-local code is the existing minimal DOM harness in
``tests/fixtures/dom_harness.js``; it contains no calculator logic.

Honesty note about the finding
------------------------------
The pre-fix ``null = null`` text was *not reproducible* through the UI. This
sweep runs against the shipped tree and records the observed text instead of
asserting a negative control that never fires. What it gates is the contract:
no status text a user can see may contain ``null``, ``undefined`` or ``NaN``,
and the status bubble is never blank while the user is mid-calculation.
"""

from __future__ import annotations

import json
import os
import subprocess

import pytest

from tests.test_e2e_subtraction_user_flow import (  # noqa: F401 - fixture re-export
    HARNESS,
    NODE,
    live_server,
    served_page,
)

pytestmark = pytest.mark.skipif(
    NODE is None,
    reason="no JavaScript runtime (node) available — status copy sweep not executable here",
)

# Key sequences a user can reach while an operation is armed, including the
# reviewed `10 - 3 = - =` and its siblings. Each is replayed from a fresh page
# load, i.e. a fresh session, as a browser tab would be.
SWEPT_SEQUENCES = [
    "10-3=-=",  # the reviewed sequence
    "10-3=+=",
    "3-10=-=",
    "3-10=+=",
    "10-3=-",
    "10--=",
    "10-3=",  # the ticket flow itself
    "5-=",
    "10-3-=",
    "=",
    "3-10=7-2=-=",  # restart after a negative result, then re-arm
]

# Copy that must never appear in `#calculator-status`: JS coercion leakage is
# invalid user-facing text wherever it comes from.
FORBIDDEN_FRAGMENTS = ("null", "undefined", "NaN")

# The idle prompt the served markup ships with, and the prompt shown once an
# operator arms the second operand.
IDLE_STATUS = "Enter digits, then use the operations keys to calculate."
AWAITING_STATUS = "Enter the second number, then press =."


STATUS_SWEEP_DRIVER = r"""
const harness = require(process.env.CALC_DOM_HARNESS);

const html = process.env.CALC_HTML;
const scripts = JSON.parse(process.env.CALC_SCRIPTS);
const sequences = JSON.parse(process.env.CALC_SEQUENCES);

function bootstrap() {
  const browser = harness.createBrowser(html);
  for (const script of scripts) {
    new Function("window", "document", script.source)(
      browser.window,
      browser.document
    );
  }
  return browser.document;
}

function keySelector(character) {
  if (character >= "0" && character <= "9") {
    return '[data-digit="' + character + '"]';
  }
  const map = {
    "+": '[data-operation="add"]',
    "-": '[data-operation="subtract"]',
    "=": '[data-action="equals"]'
  };
  if (!Object.prototype.hasOwnProperty.call(map, character)) {
    throw new Error("unsupported key: " + JSON.stringify(character));
  }
  return map[character];
}

function sweep(sequence) {
  const document = bootstrap();
  const display = document.querySelector("#calculator-display");
  const status = document.querySelector("#calculator-status");
  if (!display || !status) {
    throw new Error(
      "served page is missing #calculator-display or #calculator-status"
    );
  }

  const before = { display: display.textContent, status: status.textContent };
  const steps = [];

  for (const character of sequence) {
    const element = document.querySelector(keySelector(character));
    if (!element) {
      return { missingKey: keySelector(character), before: before, steps: steps };
    }
    harness.click(element);
    steps.push({
      key: character,
      display: display.textContent,
      status: status.textContent,
      statusType: typeof status.textContent
    });
  }

  return {
    missingKey: null,
    before: before,
    steps: steps,
    display: display.textContent,
    status: status.textContent
  };
}

const runs = {};
for (const sequence of sequences) {
  runs[sequence] = sweep(sequence);
}

process.stdout.write(JSON.stringify(runs));
"""


@pytest.fixture(scope="module")
def sweeps(served_page: dict) -> dict:
    """Replay every swept sequence against the live served page in one Node run."""
    environment = dict(os.environ)
    environment["CALC_DOM_HARNESS"] = str(HARNESS)
    environment["CALC_HTML"] = served_page["html"]
    environment["CALC_SCRIPTS"] = json.dumps(served_page["scripts"])
    environment["CALC_SEQUENCES"] = json.dumps(SWEPT_SEQUENCES)

    completed = subprocess.run(
        [NODE, "-e", STATUS_SWEEP_DRIVER],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=environment,
    )
    assert completed.returncode == 0, (
        f"node status sweep driver failed (exit {completed.returncode}):\n"
        f"stdout: {completed.stdout}\nstderr: {completed.stderr}"
    )
    return json.loads(completed.stdout)


def _recorded_status_texts(report: dict) -> list[str]:
    """Every status text the user could have read during one sequence."""
    texts = [report["before"]["status"]]
    texts.extend(step["status"] for step in report["steps"])
    return texts


def test_sweep_is_not_vacuous(sweeps: dict) -> None:
    """Guard: every swept sequence actually ran and every key was present."""
    assert set(sweeps) == set(SWEPT_SEQUENCES)
    for sequence, report in sweeps.items():
        assert report["missingKey"] is None, (
            f"{sequence!r} could not be completed: missing {report['missingKey']}"
        )
        assert len(report["steps"]) == len(sequence)
        assert all(step["statusType"] == "string" for step in report["steps"])


@pytest.mark.parametrize("sequence", SWEPT_SEQUENCES)
def test_no_recorded_status_text_contains_a_js_coercion_leak(
    sweeps: dict, sequence: str
) -> None:
    """No status text a user can read may contain `null`, `undefined` or `NaN`."""
    for text in _recorded_status_texts(sweeps[sequence]):
        for fragment in FORBIDDEN_FRAGMENTS:
            assert fragment not in text, (
                f"{sequence!r} left {fragment!r} in #calculator-status: {text!r}"
            )


@pytest.mark.parametrize("sequence", SWEPT_SEQUENCES)
def test_every_status_text_is_non_empty_copy(sweeps: dict, sequence: str) -> None:
    """The status bubble is never blanked while the user is mid-calculation."""
    for text in _recorded_status_texts(sweeps[sequence]):
        assert text.strip(), f"{sequence!r} emptied #calculator-status"


def test_reviewed_sequence_ends_at_seven_with_a_valid_echo(sweeps: dict) -> None:
    """`1 0 - 3 = - =`: the display stays 7 and the echo stays readable copy."""
    report = sweeps["10-3=-="]

    assert report["display"] == "7"
    assert report["status"] == "7 = 7"


def test_equals_right_after_an_operator_echoes_only_the_entered_operand(
    sweeps: dict,
) -> None:
    """`5 - =` echoes `5 = 5`, never a doubled operand or a placeholder."""
    report = sweeps["5-="]

    assert report["display"] == "5"
    assert report["status"] == "5 = 5"


def test_minus_arms_the_second_operand_prompt(sweeps: dict) -> None:
    """The status copy after an operator press prompts for the second number."""
    steps = sweeps["10-3=-="]["steps"]

    assert steps[2]["key"] == "-"
    assert steps[2]["status"] == AWAITING_STATUS
    assert steps[2]["display"] == "10"


def test_ticket_flow_status_echo_reads_as_the_subtraction(sweeps: dict) -> None:
    """The ticket flow echoes `10 - 3 = 7` — operator, operands and result."""
    report = sweeps["10-3="]

    assert report["display"] == "7"
    assert report["status"] == "10 - 3 = 7"


def test_initial_page_status_is_the_idle_prompt(
    served_page: dict, sweeps: dict
) -> None:
    """Before any interaction the user sees the shipped idle prompt."""
    for report in sweeps.values():
        assert report["before"]["status"] == IDLE_STATUS
    assert IDLE_STATUS in served_page["html"]


def test_recovery_after_a_negative_result_keeps_valid_status_copy(
    sweeps: dict,
) -> None:
    """`3 - 10 = 7 - 2 = - =`: after recovering to an armed state from a negative
    result, no placeholder text reaches the status line.

    The display at the end is `5`: `3 - 10 =` gives `-7`, the `7` starts a fresh
    operand, `7 - 2 =` gives `5`, and the trailing `- =` re-arms without a
    second operand so the entered operand is kept (the documented `5 - =` rule).
    """
    report = sweeps["3-10=7-2=-="]

    assert report["display"] == "5"
    for text in _recorded_status_texts(report):
        for fragment in FORBIDDEN_FRAGMENTS:
            assert fragment not in text
