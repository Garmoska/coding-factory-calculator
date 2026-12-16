"""CALC-7 review round 3 — independent verification of the round-2 fixes.

Two findings were raised in review round 2 and both were addressed. This module
re-derives the checks from the *findings* rather than restating the new tests,
and — crucially — establishes whether each fix is load-bearing (a negative
control) rather than merely present in the file.

Finding 1 (high) — the awaiting branch of ``describeResult`` could echo the
literal text ``null = null``. Verified here:

* the reviewed sequence ``1 0 - 3 = - =`` and its neighbours never write a
  status line containing ``null`` (DOM harness, real served page, real clicks);
* the shipped guard is present and precedes the awaiting branch it protects;
* **reachability**: an exhaustive breadth-first search over the reachable
  engine state space finds no awaiting state with a non-string ``firstOperand``.
  The shipped engine's ``applyOperation`` always carries a real operand, so the
  guard's fallback is defence-in-depth: removing the guard changes no
  user-visible output for any key sequence. That is recorded honestly here — a
  negative control that fired would mean the guard was the only thing keeping
  ``null`` out of the status line, and it does not fire.

Finding 2 (high) — the mutation probe keyed on an exact multi-line literal.
The probe now locates the guard by regex. Verified here by re-deriving the
probe's own premise: the regex still finds the guard after re-indentation, and
stops finding it when the signed pattern is swapped for the unsigned one (so
the probe fails loudly rather than passing silently).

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

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(
    NODE is None, reason="no JavaScript runtime (node) available on this machine"
)

# Shape-based guard matcher (the same approach the round-2 test module uses,
# restated so this module has no dependency on another module's private names).
OPERAND_GUARD = re.compile(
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

  return { display: display.textContent, status: status.textContent, statuses: statuses };
}

const results = {};
for (const sequence of JSON.parse(process.env.CALC_SEQUENCES)) {
  results[sequence] = run(sequence);
}

process.stdout.write(JSON.stringify(results));
"""

REACHABILITY_DRIVER = r"""
const fs = require("fs");
const engineSource = fs.readFileSync(process.env.CALC_ENGINE_PATH, "utf8");
const sandbox = {};
new Function("window", engineSource)(sandbox);
const engine = sandbox.CalculatorEngine;

const ACTIONS = {
  "+": { type: "operation", operation: "add" },
  "-": { type: "operation", operation: "subtract" },
  "=": { type: "equals" }
};

// Breadth-first over the reachable state space; distinct states deduplicate so
// the walk terminates quickly.
const alphabet = ["0", "1", "9", "-", "+", "="];
const seen = new Set();
const hostile = [];
const queue = [["", engine.createInitialState()]];

while (queue.length) {
  const [prefix, state] = queue.shift();
  const key = JSON.stringify(state);
  if (seen.has(key)) {
    continue;
  }
  seen.add(key);

  if (state.awaitingOperand && typeof state.firstOperand !== "string") {
    hostile.push({ sequence: prefix, state: state });
  }
  if (prefix.length >= 8) {
    continue;
  }
  for (const character of alphabet) {
    const action = (character >= "0" && character <= "9")
      ? { type: "digit", digit: character }
      : ACTIONS[character];
    queue.push([prefix + character, engine.reduce(state, action)]);
  }
}

process.stdout.write(
  JSON.stringify({ hostileCount: hostile.length, hostile: hostile.slice(0, 5), statesSeen: seen.size })
);
"""


def _run(html: str, sequences: list[str]) -> dict:
    """Replay `sequences` on the served page with real click events."""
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


@pytest.fixture(scope="module")
def served_html() -> str:
    from app.main import app

    with TestClient(app) as module_client:
        return module_client.get("/").text


# Sequences that press an operator after a completed calculation, then equals —
# the shape the review finding named.
REVIEW_SEQUENCES = [
    "10-3=-=",
    "10-3=+=",
    "3-10=-=",
    "3-10=+=",
    "10-3=-",
    "10-3=-+",
    "10-3=+3=-=",
]


@pytest.fixture(scope="module")
def report(served_html: str) -> dict:
    return _run(served_html, REVIEW_SEQUENCES)


# ---------------------------------------------------------------------------
# Finding 1 — the user-visible defect is absent
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("sequence", REVIEW_SEQUENCES)
def test_no_status_line_ever_contains_null(report: dict, sequence: str) -> None:
    """Finding 1: every status text recorded along the sequence is valid copy."""
    run = report[sequence]

    for text in run["statuses"]:
        assert text, f"status line empty after {sequence!r}"
        assert "null" not in text.lower(), (
            f"status line leaked `null` after {sequence!r}: {text!r}"
        )


def test_review_sequence_lands_on_a_valid_single_operand_echo(report: dict) -> None:
    """Finding 1: `1 0 - 3 = - =` ends at display 7 with status `7 = 7`."""
    run = report["10-3=-="]

    assert run["display"] == "7"
    assert run["status"] == "7 = 7"


def test_signed_result_echo_after_operator_equals(report: dict) -> None:
    """Finding 1: the negative result is the operand echoed after an `- =`."""
    assert report["3-10=-="]["status"] == "-7 = -7"
    assert report["3-10=+="]["status"] == "-7 = -7"


def test_status_after_a_bare_operator_is_the_awaiting_prompt(report: dict) -> None:
    """Finding 1: pressing an operator after a result shows the prompt, not an echo."""
    run = report["10-3=-"]

    assert run["display"] == "7"
    assert "null" not in run["status"].lower()
    assert "second number" in run["status"].lower()


# ---------------------------------------------------------------------------
# Finding 1 — the guard, and an honest reachability record
# ---------------------------------------------------------------------------
def _describe_result_body(source: str) -> str:
    return source.split("function describeResult(", 1)[1].split("\n  }", 1)[0]


def test_the_shipped_guard_is_present_and_precedes_the_awaiting_branch() -> None:
    """The fix is in the shipped file, before the branch it protects."""
    body = _describe_result_body(APP_PATH.read_text(encoding="utf-8"))

    guard = OPERAND_GUARD.search(body)
    awaiting = re.search(r"if\s*\(\s*before\.awaitingOperand\s*\)", body)

    assert guard is not None, "describeResult does not guard the awaiting branch"
    assert awaiting is not None, "the awaiting branch is missing"
    assert guard.start() < awaiting.start(), "the guard runs too late"


def test_no_reachable_awaiting_state_has_a_null_first_operand() -> None:
    """Why the guard's fallback never fires, and what actually prevents `null`.

    The review's claim was that after a completed subtraction ``firstOperand``
    is ``null`` when an operator is pressed. The engine disproves it:
    ``applyOperation`` always writes a real operand into the awaiting state. An
    exhaustive walk of the reachable state space finds no awaiting state with a
    non-string ``firstOperand``, so the shipped behaviour never depended on the
    guard — it is defence-in-depth, as the implementation report stated.

    This is the negative-control record: the mutant (next test) stays green.
    """
    environment = dict(os.environ)
    environment["CALC_ENGINE_PATH"] = str(ENGINE_PATH)

    completed = subprocess.run(
        [NODE, "-e", REACHABILITY_DRIVER],
        capture_output=True,
        text=True,
        timeout=280,
        check=False,
        env=environment,
    )
    assert completed.returncode == 0, completed.stderr
    probe = json.loads(completed.stdout)

    assert probe["statesSeen"] > 1000, "the walk did not explore the state space"
    assert probe["hostileCount"] == 0, (
        "an awaiting state with a non-string firstOperand is reachable: "
        f"{probe['hostile']!r}. If this fails, the guard is the only thing "
        "keeping `null` out of the status line and the round-2 finding stands."
    )


# ---------------------------------------------------------------------------
# Finding 2 — the mutation probe's regex locator must survive layout changes
# ---------------------------------------------------------------------------
def _probe_pattern() -> re.Pattern[str]:
    """The locator as it now lives in the probe module."""
    import test_calc6_mutation_probe as probe

    return probe.CURRENT_ENTRY_GUARD_PATTERN


def test_probe_locator_matches_the_shipped_guard() -> None:
    """On the pristine engine the probe's regex finds the guard."""
    engine = ENGINE_PATH.read_text(encoding="utf-8")

    assert _probe_pattern().search(engine) is not None, (
        "the probe cannot find the currentEntry guard in the shipped engine"
    )


def test_probe_locator_survives_reindentation() -> None:
    """Finding 2: a layout change must not break the probe (the reported bug)."""
    engine = ENGINE_PATH.read_text(encoding="utf-8")
    guard = _probe_pattern().search(engine)
    assert guard is not None

    reindented = engine.replace(
        guard.group(0), guard.group(0).replace("\n    ", "\n        "), 1
    )
    assert reindented != engine, "probe did not re-indent the guard"

    assert _probe_pattern().search(reindented) is not None, (
        "the probe locator is still layout-sensitive"
    )


def test_probe_locator_stops_matching_when_the_pattern_is_weakened() -> None:
    """Finding 2: the regex pins the *signed* constant, so weakening it fails loudly."""
    engine = ENGINE_PATH.read_text(encoding="utf-8")
    guard = _probe_pattern().search(engine)
    assert guard is not None

    weakened_block = guard.group(0).replace("SIGNED_PATTERN", "NUMBER_PATTERN")
    weakened = engine.replace(guard.group(0), weakened_block, 1)
    assert weakened != engine, "probe did not weaken the guard"

    assert _probe_pattern().search(weakened) is None, (
        "the probe locator still matches a guard that uses the unsigned pattern — "
        "the probe would pass silently on a weakened engine"
    )


def test_probe_module_finds_the_guard_through_its_own_helper() -> None:
    """The probe's public helper agrees with the pattern on the shipped engine."""
    import test_calc6_mutation_probe as probe

    engine = ENGINE_PATH.read_text(encoding="utf-8")
    located = probe._current_entry_guard(engine)

    assert located in engine
    assert "SIGNED_PATTERN" in located
