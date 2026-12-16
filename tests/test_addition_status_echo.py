"""CALC-6/CALC-7/CALC-8 — status-line echo copy after a completed calculation.

``#calculator-status`` is only an echo; the display is the authoritative place a
result appears (spec R4.1). The echo is still user-visible, so it must describe
the calculation that actually happened.

``5 + =`` (equals straight after an operator) is the interesting case: spec R3
defines the *display* result exactly (``5``, ``hasResult=true``) and open
question O2 documents it as the deterministic no-op. Because only one operand
was entered, echoing ``5 + 5 = 5`` would read as a wrong sum, so ``app.js``
echoes the single operand instead (``5 = 5``).

CALC-7 (R6) makes the echo operator-aware: the symbol is taken from the
operation that was pending, so a subtraction reads ``10 - 3 = 7`` instead of
``10 + 3 = 7``. CALC-8 generalises this: ``app.js`` derives the glyph from
``before.pendingOperation`` through ``operationSymbol``, so a multiplication
result reads ``12 × 3 = 36`` rather than ``12 + 3 = 36``. The mirrored ``_echo``
below matches that shipped rule.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "app.js"
).read_text(encoding="utf-8")

# Mirror of the `OPERATION_SYMBOLS` table in app.js.
OPERATION_SYMBOLS = {"add": "+", "subtract": "-", "multiply": "×"}


def _symbol(operation: object) -> str:
    """Mirror of ``operationSymbol`` — unknown/missing falls back to `+`."""
    if operation in OPERATION_SYMBOLS:
        return OPERATION_SYMBOLS[operation]
    return OPERATION_SYMBOLS["add"]


def _echo(before: dict, result: str) -> str:
    """Reproduce app.js's ``describeResult`` for a completed calculation."""
    if before["awaitingOperand"]:
        return f"{before['firstOperand']} = {before['firstOperand']}"
    return (
        f"{before['firstOperand']} "
        f"{_symbol(before.get('pendingOperation'))} "
        f"{before['currentEntry']} = {result}"
    )


@pytest.mark.parametrize(
    ("before", "result", "expected"),
    [
        # Normal completion: first operand + second operand = sum.
        (
            {
                "firstOperand": "125",
                "currentEntry": "75",
                "awaitingOperand": False,
                "pendingOperation": "add",
            },
            "200",
            "125 + 75 = 200",
        ),
        (
            {
                "firstOperand": "12",
                "currentEntry": "34",
                "awaitingOperand": False,
                "pendingOperation": "add",
            },
            "46",
            "12 + 34 = 46",
        ),
        # CALC-7: the same echo with the subtraction symbol.
        (
            {
                "firstOperand": "10",
                "currentEntry": "3",
                "awaitingOperand": False,
                "pendingOperation": "subtract",
            },
            "7",
            "10 - 3 = 7",
        ),
        (
            {
                "firstOperand": "3",
                "currentEntry": "10",
                "awaitingOperand": False,
                "pendingOperation": "subtract",
            },
            "-7",
            "3 - 10 = -7",
        ),
        # CALC-8: a multiplication echoes the multiplication glyph.
        (
            {
                "firstOperand": "12",
                "currentEntry": "3",
                "awaitingOperand": False,
                "pendingOperation": "multiply",
            },
            "36",
            "12 × 3 = 36",
        ),
        (
            {
                "firstOperand": "125",
                "currentEntry": "75",
                "awaitingOperand": False,
                "pendingOperation": "multiply",
            },
            "9375",
            "125 × 75 = 9375",
        ),
        # Equals straight after the operator: only one operand was entered.
        (
            {
                "firstOperand": "5",
                "currentEntry": "5",
                "awaitingOperand": True,
                "pendingOperation": "add",
            },
            "5",
            "5 = 5",
        ),
        (
            {
                "firstOperand": "5",
                "currentEntry": "5",
                "awaitingOperand": True,
                "pendingOperation": "subtract",
            },
            "5",
            "5 = 5",
        ),
        # Single-operand echo is glyph-free for multiplication too.
        (
            {
                "firstOperand": "12",
                "currentEntry": "12",
                "awaitingOperand": True,
                "pendingOperation": "multiply",
            },
            "12",
            "12 = 12",
        ),
    ],
)
def test_status_echo_shape(before: dict, result: str, expected: str) -> None:
    """The echo names only the operands the user actually entered."""
    assert _echo(before, result) == expected


def test_equals_after_operator_echo_states_one_operand() -> None:
    """``5 + =`` must not echo ``5 + 5 = 5`` (it would read as a wrong sum)."""
    echo = _echo(
        {
            "firstOperand": "5",
            "currentEntry": "5",
            "awaitingOperand": True,
            "pendingOperation": "add",
        },
        "5",
    )

    assert echo == "5 = 5"
    assert echo != "5 + 5 = 5"
    assert echo.split(" = ")[-1] == "5", "the echoed result must match the display"


def test_subtraction_echo_uses_the_minus_symbol() -> None:
    """CALC-7 R6: a subtraction must not be echoed with the addition symbol."""
    before = {
        "firstOperand": "10",
        "currentEntry": "3",
        "pendingOperation": "subtract",
        "awaitingOperand": False,
    }

    assert _echo(before, "7") == "10 - 3 = 7"
    assert " + " not in _echo(before, "7")


def test_multiplication_echo_never_shows_a_plus_sign() -> None:
    """CALC-8: a product must not be echoed as a sum."""
    echo = _echo(
        {
            "firstOperand": "12",
            "currentEntry": "3",
            "awaitingOperand": False,
            "pendingOperation": "multiply",
        },
        "36",
    )

    assert echo == "12 × 3 = 36"
    assert " + " not in echo, "multiplication echo still uses the addition glyph"
    assert echo.endswith("36"), "the echoed result must match the display"


def test_unknown_or_missing_operation_falls_back_to_the_addition_glyph() -> None:
    """The echo stays readable for a corrupt/missing `pendingOperation`."""
    base = {"firstOperand": "2", "currentEntry": "3", "awaitingOperand": False}

    assert _echo(dict(base), "5") == "2 + 3 = 5"
    assert _echo(dict(base, pendingOperation=None), "5") == "2 + 3 = 5"
    assert _echo(dict(base, pendingOperation="divide"), "5") == "2 + 3 = 5"


def test_app_echo_consults_the_operand_state() -> None:
    """``app.js`` builds the echo through ``describeResult`` and checks state."""
    assert "describeResult" in SCRIPT
    assert "awaitingOperand" in SCRIPT
    assert 'before.firstOperand + " = " + before.firstOperand' in SCRIPT
    assert re.search(r"renderStatus\(", SCRIPT)


def test_app_echo_consults_the_pending_operation_glyph() -> None:
    """CALC-8: the echoed glyph comes from state, not a hard-coded `+`."""
    assert "operationSymbol(" in SCRIPT
    assert '"×"' in SCRIPT

    body = SCRIPT.split("function describeResult(", 1)[1].split("\n  }", 1)[0]
    assert "before.pendingOperation" in body
    assert '" + "' not in body, "describeResult still hard-codes the plus sign"


def test_app_echo_maps_operations_to_their_symbols() -> None:
    """CALC-7 R6: the echo builder reads its symbol from the pending operation."""
    body = SCRIPT.split("function describeResult(", 1)[1].split("\n  }", 1)[0]

    assert "operationSymbol(" in body, "describeResult hardcodes the operator symbol"
    assert "before.pendingOperation" in body, (
        "describeResult ignores which operation was pending"
    )
    symbol_map = re.search(r"var\s+OPERATION_SYMBOLS\s*=\s*\{(.*?)\};", SCRIPT, re.DOTALL)
    assert symbol_map is not None, "no operation-symbol table in app.js"
    assert re.search(r'add:\s*"\+"', symbol_map.group(1))
    assert re.search(r'subtract:\s*"-"', symbol_map.group(1))
    assert re.search(r'multiply:\s*"×"', symbol_map.group(1))


def test_equals_handler_passes_the_pending_operation_to_the_echo() -> None:
    """CALC-7: the echo snapshot must carry the operation that was pending."""
    body = SCRIPT.split("function onOperationsClick(", 1)[1].split("\n  }", 1)[0]

    assert "pendingOperation: before.pendingOperation" in body
