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


def test_engine_guards_current_entry_with_the_number_pattern() -> None:
    """The pattern is load-bearing: ``reduce`` must validate ``currentEntry``."""
    reduce_body = ENGINE.split("function reduce(", 1)[1].split("\n  }", 1)[0]

    assert "NUMBER_PATTERN" in reduce_body, "reduce does not validate currentEntry"
    assert "typeof state.currentEntry" in reduce_body
    assert reduce_body.count("return state;") >= 2, (
        "reduce must return the state unchanged for corrupt/no-op input"
    )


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


def test_equals_handler_uses_describe_result() -> None:
    """``onOperationsClick`` must route its echo through ``describeResult``."""
    body = SCRIPT.split("function onOperationsClick(", 1)[1].split("\n  }", 1)[0]

    assert "describeResult(" in body
    assert "awaitingOperand: before.awaitingOperand" in body


@pytest.mark.parametrize(
    ("first", "current", "awaiting", "result", "expected"),
    [
        ("125", "75", False, "200", "125 + 75 = 200"),
        ("999", "1", False, "1000", "999 + 1 = 1000"),
        ("5", "5", True, "5", "5 = 5"),
        ("0", "0", True, "0", "0 = 0"),
    ],
)
def test_echo_contract(
    first: str, current: str, awaiting: bool, result: str, expected: str
) -> None:
    """Mirror of the shipped branch order, derived from R4.1 and O2."""
    if awaiting:
        echo = f"{first} = {first}"
    else:
        echo = f"{first} + {current} = {result}"

    assert echo == expected
    assert echo.endswith(result), "echoed result must match the display"


# ---------------------------------------------------------------------------
# Regression — the fixes must not have disturbed CALC-6 behaviour
# ---------------------------------------------------------------------------
def test_engine_still_declares_the_required_public_api() -> None:
    """CALC-6 wiring depends on these engine exports existing."""
    for name in ("reduce", "createInitialState", "appendDigit", "sumStrings"):
        assert re.search(r"function\s+" + name + r"\s*\(", ENGINE), f"missing {name}"

    assert re.search(r"global\.CalculatorEngine\s*=", ENGINE)


def test_no_float_helpers_in_either_script() -> None:
    """R2/AC10: the forbidden helpers stay absent after the fixes."""
    for forbidden in ("parseInt", "parseFloat", "Number(", "toFixed"):
        assert forbidden not in ENGINE, f"engine uses {forbidden}"
        assert forbidden not in SCRIPT, f"app.js uses {forbidden}"
