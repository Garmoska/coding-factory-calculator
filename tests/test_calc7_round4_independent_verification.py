"""CALC-7 review round 3 — independent re-verification of the two review findings.

This module is deliberately *not* a restatement of the round-2 modules. It
re-derives the checks from the findings themselves and asks the two questions a
review verdict depends on:

1. Is the reviewed user-visible defect — the literal text ``null`` in
   ``#calculator-status`` — actually absent from the shipped UI for the exact
   sequence raised in review (``1 0 - 3 = - =``) and for the wider family of
   sequences that press an operator after a completed calculation?
2. Is the round-2 fix to the mutation probe *load-bearing*, i.e. does the
   probe's regex locator still locate the guard after a layout change and still
   refuse a weakened guard?

Everything here runs against the shipped files: the real served page
(``GET /``), the real ``calculator-engine.js``/``app.js``, real click events.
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

# `describeResult`'s operand guard, matched by shape (layout-insensitive).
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

# `describeResult`'s awaiting branch, as the source of the reported echo.
AWAITING_BRANCH = re.compile(
    r"""return\s+before\.firstOperand\s*\+\s*"\s*=\s*"\s*\+\s*before\.firstOperand""",
    re.VERBOSE,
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
    """Replay `sequences` against the served page with real click events."""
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


# The finding named `1 0 - 3 = - =`. These are that shape and its nearest
# neighbours: an operator pressed after a *completed* calculation (the state in
# which `applyEquals` has already cleared `firstOperand`), followed by `=`.
FINDING_SEQUENCES = [
    "10-3=-=",
    "10-3=+=",
    "3-10=-=",
    "3-10=+=",
    "10-3=-",
    "10-3=+",
    "10-3=+0-=",
    "9-9=-=",
]


@pytest.fixture(scope="module")
def finding_report(served_html: str) -> dict:
    return _run(served_html, FINDING_SEQUENCES)


# ---------------------------------------------------------------------------
# Finding 1 — the reported user-visible defect is absent
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("sequence", FINDING_SEQUENCES)
def test_finding1_no_status_text_contains_null(
    finding_report: dict, sequence: str
) -> None:
    """The status line is user-visible copy: `null` must never appear in it."""
    for text in finding_report[sequence]["statuses"]:
        assert text, f"status line is empty after {sequence!r}"
        assert "null" not in text.lower(), (
            f"status line leaked `null` after {sequence!r}: {text!r}"
        )


def test_finding1_reviewed_sequence_result_and_echo(finding_report: dict) -> None:
    """`1 0 - 3 = - =` completes the subtraction and echoes a single operand."""
    run = finding_report["10-3=-="]

    assert run["display"] == "7"
    assert "null" not in run["status"].lower()
    # A single-operand echo is the only echo that is valid here: the second
    # equals has no second entered operand, and `7 = 7` is what the spec's
    # mirror rule (O4) prescribes.
    assert run["status"] == "7 = 7"


def test_finding1_signed_result_is_echoed_as_the_single_operand(
    finding_report: dict,
) -> None:
    """The negative result is the operand echoed after the trailing `- =`."""
    assert finding_report["3-10=-="]["status"] == "-7 = -7"
    assert finding_report["3-10=+="]["status"] == "-7 = -7"


def test_finding1_bare_operator_after_a_result_shows_the_prompt(
    finding_report: dict,
) -> None:
    """An operator after a result prompts for the second operand."""
    run = finding_report["10-3=-"]

    assert run["display"] == "7"
    assert "null" not in run["status"].lower()
    assert "second number" in run["status"].lower()


# ---------------------------------------------------------------------------
# Finding 1 — the guard is in the shipped file, before the branch it protects
# ---------------------------------------------------------------------------
def _describe_result_body() -> str:
    source = APP_PATH.read_text(encoding="utf-8")
    assert "function describeResult(" in source, "describeResult is missing"
    return source.split("function describeResult(", 1)[1].split("\n  }", 1)[0]


def test_finding1_guard_sits_before_the_awaiting_branch() -> None:
    """A guard placed after the branch would not protect anything."""
    body = _describe_result_body()

    guard = OPERAND_GUARD.search(body)
    waiting = AWAITING_BRANCH.search(body)

    assert waiting is not None, "the awaiting echo branch is missing"
    assert guard is not None, (
        "describeResult does not guard the awaiting branch on a real "
        "firstOperand — a missing operand would echo `null = null`"
    )
    assert guard.start() < waiting.start(), (
        "the operand guard runs after the awaiting echo it is meant to protect"
    )


def test_finding1_guard_falls_back_to_valid_copy() -> None:
    """The fallback must be readable status text, never an empty string."""
    body = _describe_result_body()
    source = APP_PATH.read_text(encoding="utf-8")

    assert "return IDLE_STATUS;" in body
    assert re.search(r'IDLE_STATUS\s*=\s*"[^"]+"', source) is not None, (
        "IDLE_STATUS is not a non-empty string literal"
    )


# ---------------------------------------------------------------------------
# Finding 2 — the probe's regex locator survives layout, refuses weakening
# ---------------------------------------------------------------------------
def _probe_module():
    import test_calc6_mutation_probe as probe

    return probe


def test_finding2_probe_locator_finds_the_shipped_guard() -> None:
    """On the pristine engine the probe's regex locates the guard block."""
    probe = _probe_module()
    engine = ENGINE_PATH.read_text(encoding="utf-8")

    match = probe.CURRENT_ENTRY_GUARD_PATTERN.search(engine)

    assert match is not None, (
        "the probe's regex cannot find the currentEntry guard in the shipped "
        "engine — the probe module would fail on a pristine tree"
    )
    assert "SIGNED_PATTERN" in match.group(0), (
        "the probe locator matched a guard that does not use the signed pattern"
    )


def test_finding2_probe_locator_survives_reindentation() -> None:
    """Finding 2's reported bug: a layout change must not break the probe."""
    probe = _probe_module()
    engine = ENGINE_PATH.read_text(encoding="utf-8")
    match = probe.CURRENT_ENTRY_GUARD_PATTERN.search(engine)
    assert match is not None, "cannot test survivability: locator already failed"

    reindented = engine.replace(
        match.group(0), match.group(0).replace("\n    ", "\n        "), 1
    )
    assert reindented != engine, "the probe did not re-indent the guard"

    assert probe.CURRENT_ENTRY_GUARD_PATTERN.search(reindented) is not None, (
        "the probe's guard locator is still layout-sensitive — the round-2 "
        "finding stands"
    )


def test_finding2_probe_locator_refuses_a_weakened_guard() -> None:
    """The locator must pin the signed constant, not just the block's shape."""
    probe = _probe_module()
    engine = ENGINE_PATH.read_text(encoding="utf-8")
    match = probe.CURRENT_ENTRY_GUARD_PATTERN.search(engine)
    assert match is not None

    weakened = engine.replace(
        match.group(0), match.group(0).replace("SIGNED_PATTERN", "NUMBER_PATTERN"), 1
    )
    assert weakened != engine, "the guard was not weakened"

    assert probe.CURRENT_ENTRY_GUARD_PATTERN.search(weakened) is None, (
        "the probe locator still matches a guard weakened to the unsigned "
        "pattern — the probe would pass silently on a regressed engine"
    )


def test_finding2_probe_restores_the_engine() -> None:
    """The probe mutates the engine on disk; it must leave it pristine."""
    probe = _probe_module()
    engine = ENGINE_PATH.read_text(encoding="utf-8")

    assert probe._current_entry_guard(engine) in engine
    assert "var NUMBER_PATTERN = /^[0-9]+$/;" in engine, (
        "the engine's anchored NUMBER_PATTERN literal is missing or reworded"
    )
