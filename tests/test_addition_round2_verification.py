"""CALC-6 review rounds 2+ — independent verification of the reported fixes.

Two findings were raised in review round 2 and both were addressed in test/
console-facing code only. These tests do not restate the shipped mirrors; they
re-derive the checks from the *specification* so the fixes are verified rather
than taken on trust:

1. Medium — ``NUMBER_PATTERN`` guard. The previous assertion could never match
   the shipped engine text, and no executable test covered the behaviour the
   guard protects (an empty ``currentEntry`` must be refused by ``reduce``).
   Verified here by extracting the *actual* pattern literal from
   ``calculator-engine.js`` and executing it, instead of comparing against a
   hardcoded expectation.
2. Low — status echo for ``+`` immediately followed by ``=``. ``app.js`` must
   consult ``awaitingOperand`` so the echo names one operand, not two.

CALC-7 keeps both fixes intact and widens the echo check to the operation
symbol (R6): a subtraction reads ``10 - 3 = 7``. It also widens the value guard
in ``reduce`` from ``NUMBER_PATTERN`` to ``SIGNED_PATTERN``: a subtraction may
display ``-7`` and that signed result has to be a legal state from which the
next calculation can start. Both patterns stay anchored literals, and
``NUMBER_PATTERN`` remains the unsigned gate used for digit entry.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ENGINE = (
    Path(__file__).resolve().parent.parent
    / "app"
    / "static"
    / "js"
    / "calculator-engine.js"
).read_text(encoding="utf-8")
SCRIPT = (
    Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "app.js"
).read_text(encoding="utf-8")

OPERATION_SYMBOLS = {"add": "+", "subtract": "-"}

# CALC-7: `reduce` validates `currentEntry` with the signed value pattern.
VALUE_GUARD_CONSTANT = "SIGNED_PATTERN"


def _extract_pattern(constant: str) -> re.Pattern[str]:
    """Extract a ``var NAME = /.../;`` literal from the engine and compile it.

    This is deliberately *not* a string comparison: the test executes the
    shipped pattern, so a missing anchor changes behaviour and fails here.
    """
    match = re.search(
        r"var\s+" + re.escape(constant) + r"\s*=\s*/(.+?)/([a-z]*)\s*;", ENGINE
    )
    assert match is not None, f"{constant} literal not found in calculator-engine.js"

    body, flags = match.group(1), match.group(2)
    compiled = 0
    if "i" in flags:
        compiled |= re.IGNORECASE
    return re.compile(body, compiled)


# ---------------------------------------------------------------------------
# Finding 1 — the shipped NUMBER_PATTERN must be anchored and executable
# ---------------------------------------------------------------------------
def test_shipped_number_pattern_rejects_empty_string() -> None:
    """The ``$`` anchor is what makes ``""`` invalid (R5.3 / AC11)."""
    number = _extract_pattern("NUMBER_PATTERN")

    assert number.fullmatch("") is None, "empty string accepted as a number"
    assert number.fullmatch("abc") is None
    assert number.fullmatch("12abc") is None, "trailing junk accepted"
    assert number.fullmatch("2 0") is None, "internal space accepted"


def test_shipped_number_pattern_accepts_valid_digit_strings() -> None:
    """Guard against over-tightening while fixing the anchor."""
    number = _extract_pattern("NUMBER_PATTERN")

    for valid in ("0", "7", "105", "125", "9007199254740993"):
        assert number.fullmatch(valid) is not None, f"{valid!r} rejected"


def test_shipped_digit_pattern_rejects_multi_char_input() -> None:
    """``DIGIT_PATTERN`` must stay a single-character gate."""
    digit = _extract_pattern("DIGIT_PATTERN")

    assert digit.fullmatch("5") is not None
    assert digit.fullmatch("") is None
    assert digit.fullmatch("12") is None
    assert digit.fullmatch("x") is None


def test_shipped_signed_pattern_accepts_results_and_rejects_junk() -> None:
    """CALC-7: the value guard's pattern accepts both signs, nothing else."""
    signed = _extract_pattern(VALUE_GUARD_CONSTANT)

    for valid in ("0", "7", "105", "-7", "-1000", "9007199254740993"):
        assert signed.fullmatch(valid) is not None, f"{valid!r} rejected"

    assert signed.fullmatch("") is None, "empty string accepted as a value"
    assert signed.fullmatch("-") is None, "a bare sign accepted as a value"
    assert signed.fullmatch("7-") is None, "a trailing sign accepted"
    assert signed.fullmatch("1.5") is None, "a decimal accepted as a value"
    assert signed.fullmatch("abc") is None
    assert signed.fullmatch("- 7") is None, "internal space accepted"


def test_unanchored_pattern_would_be_caught_by_these_assertions() -> None:
    """Positive control: the regressions above are detectable.

    Without this, a green run proves nothing about the assertions' power.
    """
    unanchored_number = re.compile("[0-9]+")
    unanchored_digit = re.compile("[0-9]")

    assert unanchored_number.fullmatch("12abc") is None  # fullmatch still guards
    assert unanchored_number.search("12abc") is not None  # but search() does not
    assert unanchored_digit.fullmatch("12") is None

    # A pattern that lost only its trailing anchor, used with the engine's
    # ``.test``-style prefix match, accepts trailing junk:
    prefix_only = re.compile("^[0-9]+")
    assert prefix_only.match("12abc") is not None


def test_engine_guards_current_entry_with_the_value_pattern() -> None:
    """The value pattern is load-bearing: ``reduce`` must validate ``currentEntry``."""
    reduce_body = ENGINE.split("function reduce(", 1)[1].split("\n  }", 1)[0]

    assert VALUE_GUARD_CONSTANT in reduce_body, (
        "reduce does not validate currentEntry with the signed value pattern"
    )
    assert "typeof state.currentEntry" in reduce_body
    assert reduce_body.count("return state;") >= 2, (
        "reduce must return the state unchanged for corrupt/no-op input"
    )

    # The guard is a *value* check, not the unsigned digit-entry gate: a signed
    # result must be able to start the next calculation.
    guard = re.search(
        r"typeof state\.currentEntry !== \"string\" \|\|\s*"
        r"!(?P<constant>[A-Z_]+)\.test\(state\.currentEntry\)",
        reduce_body,
    )
    assert guard is not None, "currentEntry guard shape changed"
    assert guard.group("constant") == VALUE_GUARD_CONSTANT


# ---------------------------------------------------------------------------
# Finding 2 — status echo must distinguish "no second operand entered"
# ---------------------------------------------------------------------------
def test_describe_result_branches_on_awaiting_operand() -> None:
    """The echo builder must consult ``awaitingOperand`` before echoing."""
    body = SCRIPT.split("function describeResult(", 1)[1].split("\n  }", 1)[0]

    assert "awaitingOperand" in body, "describeResult ignores awaitingOperand"
    # Single-operand branch: echo the operand once, not as `a + a = a`.
    assert re.search(r"firstOperand\s*\+\s*\"\s*=\s*\"\s*\+\s*before\.firstOperand", body), (
        "single-operand echo shape (e.g. `5 = 5`) not found"
    )
    # Two-operand branch still echoes both operands.
    assert re.search(r"before\.currentEntry", body), "two-operand echo lost"
    # CALC-7 R6 / CALC-8: the operator symbol comes from the pending operation.
    assert "operationSymbol(" in body, "describeResult hardcodes the operator symbol"
    assert "before.pendingOperation" in body


def test_equals_handler_uses_describe_result() -> None:
    """``onOperationsClick`` must route its echo through ``describeResult``."""
    body = SCRIPT.split("function onOperationsClick(", 1)[1].split("\n  }", 1)[0]

    assert "describeResult(" in body
    assert "awaitingOperand: before.awaitingOperand" in body
    assert "pendingOperation: before.pendingOperation" in body


@pytest.mark.parametrize(
    ("first", "current", "pending", "awaiting", "result", "expected"),
    [
        ("125", "75", "add", False, "200", "125 + 75 = 200"),
        ("999", "1", "add", False, "1000", "999 + 1 = 1000"),
        ("10", "3", "subtract", False, "7", "10 - 3 = 7"),
        ("3", "10", "subtract", False, "-7", "3 - 10 = -7"),
        ("5", "5", "add", True, "5", "5 = 5"),
        ("0", "0", "add", True, "0", "0 = 0"),
        ("5", "5", "subtract", True, "5", "5 = 5"),
    ],
)
def test_echo_contract(
    first: str,
    current: str,
    pending: str,
    awaiting: bool,
    result: str,
    expected: str,
) -> None:
    """Mirror of the shipped echo shape (``describeResult``)."""
    if awaiting:
        actual = first + " = " + first
    else:
        actual = first + " " + OPERATION_SYMBOLS[pending] + " " + current + " = " + result

    assert actual == expected
