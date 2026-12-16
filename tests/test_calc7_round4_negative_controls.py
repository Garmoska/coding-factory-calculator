"""CALC-7 review round 3 — negative controls for the round-2 `describeResult` fix.

A fix that is "present in the file" is not the same as a fix that a test would
notice losing. These controls answer that question for the guard introduced in
round 2:

* ``test_guard_assertion_fires_when_the_guard_is_removed`` — take the shipped
  ``app.js`` text, strip the operand guard, and re-run the *round-2* module's own
  guard assertion against that text. If it still passed, the round-2 test would
  be decorative.
* ``test_guard_assertion_fires_when_the_guard_is_moved_after_the_branch`` — the
  order assertion in the round-2 module must also be load-bearing.

Nothing is written to disk: the mutant lives in memory and is fed to the
module's own compiled regex, so the shipped files are never touched.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_PATH = REPO_ROOT / "app" / "static" / "js" / "app.js"

import test_status_echo_null_guard as round2  # noqa: E402


def _app_source() -> str:
    return APP_PATH.read_text(encoding="utf-8")


def _describe_body(source: str) -> str:
    return source.split("function describeResult(", 1)[1].split("\n  }", 1)[0]


def test_round2_guard_pattern_matches_the_shipped_guard() -> None:
    """Baseline: on the shipped file the round-2 guard assertion holds."""
    body = _describe_body(_app_source())

    assert round2.OPERAND_GUARD_PATTERN.search(body) is not None, (
        "the round-2 guard assertion does not hold on the shipped app.js"
    )


def test_guard_assertion_fires_when_the_guard_is_removed() -> None:
    """Negative control: deleting the guard must make the round-2 test fail."""
    body = _describe_body(_app_source())
    guard = round2.OPERAND_GUARD_PATTERN.search(body)
    assert guard is not None, "no guard to remove — cannot run the control"

    without_guard = body.replace(guard.group(0), "", 1)
    assert without_guard != body, "the guard was not removed"

    assert round2.OPERAND_GUARD_PATTERN.search(without_guard) is None, (
        "the round-2 guard assertion still passes with the guard deleted — "
        "the round-2 test is decorative, not load-bearing"
    )


def test_guard_assertion_fires_when_the_guard_is_loosened_to_empty_string() -> None:
    """Negative control: a guard that accepts "" is not the shipped guard."""
    body = _describe_body(_app_source())
    guard = round2.OPERAND_GUARD_PATTERN.search(body)
    assert guard is not None

    loosened = body.replace(
        guard.group(0),
        guard.group(0).replace(
            'typeof before.firstOperand !== "string" || before.firstOperand === ""',
            'typeof before.firstOperand !== "string"',
        ),
        1,
    )
    assert loosened != body, "the guard was not loosened"

    assert round2.OPERAND_GUARD_PATTERN.search(loosened) is None, (
        "the round-2 guard assertion accepts a guard that no longer refuses an "
        "empty firstOperand — it would echo ' = ' into the status line"
    )


def test_order_assertion_fires_when_the_guard_is_moved_after_the_branch() -> None:
    """Negative control: the round-2 order check must detect a moved guard."""
    body = _describe_body(_app_source())
    guard = round2.OPERAND_GUARD_PATTERN.search(body)
    awaiting = re.search(r"if\s*\(\s*before\.awaitingOperand\s*\)", body)
    assert guard is not None and awaiting is not None

    # Rebuild the body with the guard block appended after the awaiting branch.
    moved = body.replace(guard.group(0), "", 1) + "\n" + guard.group(0)
    moved_guard = round2.OPERAND_GUARD_PATTERN.search(moved)
    moved_awaiting = re.search(r"if\s*\(\s*before\.awaitingOperand\s*\)", moved)
    assert moved_guard is not None, "the guard must still be found after moving it"
    assert moved_awaiting is not None

    assert not moved_guard.start() < moved_awaiting.start(), (
        "the round-2 order assertion cannot detect a guard moved after the "
        "awaiting branch — the order check is not load-bearing"
    )


@pytest.mark.parametrize(
    "sequence",
    ["10-3=-=", "3-10=-="],
)
def test_reviewed_sequences_do_not_depend_on_the_guard(
    sequence: str,
) -> None:
    """The engine, not the guard, is what keeps `null` out of the status line.

    Recorded so the round-2 finding's premise is not left ambiguous: the guard
    is defence-in-depth. Deleting it from an in-memory copy of the script and
    replaying the sequence on the DOM harness still yields no `null`, because
    the engine's ``applyOperation`` always carries a real operand into an
    awaiting state. (An in-memory mutant keeps the shipped file untouched.)
    """
    import json
    import os
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("no JavaScript runtime (node) available on this machine")

    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as client:
        html = client.get("/").text

    app_source = _app_source()
    body = _describe_body(app_source)
    guard = round2.OPERAND_GUARD_PATTERN.search(body)
    assert guard is not None
    mutated_app = app_source.replace(guard.group(0), "", 1)
    assert mutated_app != app_source

    driver = r"""
const fs = require("fs");
const harness = require(process.env.CALC_DOM_HARNESS);

const html = process.env.CALC_HTML;
const engineSource = fs.readFileSync(process.env.CALC_ENGINE_PATH, "utf8");
const appSource = process.env.CALC_APP_SOURCE;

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

const sequence = process.env.CALC_SEQUENCE;
const browser = harness.createBrowser(html);
new Function("window", engineSource)(browser.window);
new Function("window", "document", appSource)(browser.window, browser.document);

const display = browser.document.querySelector("#calculator-display");
const status = browser.document.querySelector("#calculator-status");
const statuses = [];
for (const character of sequence) {
  const element = browser.document.querySelector(keySelector(character));
  harness.click(element);
  statuses.push(status.textContent);
}
process.stdout.write(JSON.stringify({
  display: display.textContent,
  status: status.textContent,
  statuses: statuses
}));
"""

    environment = dict(os.environ)
    environment["CALC_HTML"] = html
    environment["CALC_SEQUENCE"] = sequence
    environment["CALC_APP_SOURCE"] = mutated_app
    environment["CALC_DOM_HARNESS"] = str(
        REPO_ROOT / "tests" / "fixtures" / "dom_harness.js"
    )
    environment["CALC_ENGINE_PATH"] = str(
        REPO_ROOT / "app" / "static" / "js" / "calculator-engine.js"
    )

    completed = subprocess.run(
        [node, "-e", driver],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=environment,
    )
    assert completed.returncode == 0, completed.stderr

    result = json.loads(completed.stdout)
    for text in result["statuses"]:
        assert text, "status line is empty"
        assert "null" not in text.lower(), (
            f"with the guard removed the status line leaked `null` after "
            f"{sequence!r}: {text!r} — the guard is load-bearing after all"
        )
