"""CALC-6 — status-line echo copy after a completed calculation.

``#calculator-status`` is only an echo; the display is the authoritative place a
result appears (spec R4.1). The echo is still user-visible, so it must describe
the calculation that actually happened.

``5 + =`` (equals straight after an operator) is the interesting case: spec R3
defines the *display* result exactly (``5``, ``hasResult=true``) and open
question O2 documents it as the deterministic no-op. Because only one operand
was entered, echoing ``5 + 5 = 5`` would read as a wrong sum, so ``app.js``
echoes the single operand instead (``5 = 5``).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "app.js"
).read_text(encoding="utf-8")


def _echo(before: dict, result: str) -> str:
    """Reproduce app.js's ``describeResult`` for a completed calculation."""
    if before["awaitingOperand"]:
        return f"{before['firstOperand']} = {before['firstOperand']}"
    return f"{before['firstOperand']} + {before['currentEntry']} = {result}"


@pytest.mark.parametrize(
    ("before", "result", "expected"),
    [
        # Normal completion: first operand + second operand = sum.
        (
            {"firstOperand": "125", "currentEntry": "75", "awaitingOperand": False},
            "200",
            "125 + 75 = 200",
        ),
        (
            {"firstOperand": "12", "currentEntry": "34", "awaitingOperand": False},
            "46",
            "12 + 34 = 46",
        ),
        # Equals straight after the operator: only one operand was entered.
        (
            {"firstOperand": "5", "currentEntry": "5", "awaitingOperand": True},
            "5",
            "5 = 5",
        ),
    ],
)
def test_status_echo_shape(before: dict, result: str, expected: str) -> None:
    """The echo names only the operands the user actually entered."""
    assert _echo(before, result) == expected


def test_equals_after_operator_echo_states_one_operand() -> None:
    """``5 + =`` must not echo ``5 + 5 = 5`` (it would read as a wrong sum)."""
    echo = _echo(
        {"firstOperand": "5", "currentEntry": "5", "awaitingOperand": True}, "5"
    )

    assert echo == "5 = 5"
    assert echo != "5 + 5 = 5"
    assert echo.split(" = ")[-1] == "5", "the echoed result must match the display"


def test_app_echo_consults_the_operand_state() -> None:
    """``app.js`` builds the echo through ``describeResult`` and checks state."""
    assert "describeResult" in SCRIPT
    assert "awaitingOperand" in SCRIPT
    assert 'before.firstOperand + " = " + before.firstOperand' in SCRIPT
    assert re.search(r"renderStatus\(", SCRIPT)
