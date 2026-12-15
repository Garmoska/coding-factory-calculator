"""CALC-8 exploratory edge cases — executed against the shipped engine.

These complement ``tests/test_multiplication_operation.py`` (a Python mirror)
and ``tests/test_multiplication_engine_execution.py`` (the same flows run
through the real ``calculator-engine.js`` under node). Every case below is a
boundary or state-transition the ticket leaves implicit:

* a leading/embedded zero used as a multiplier (`05 × 2 =`, `100 × 10 =`);
* repeated keys (`5 × × 2 =`, `3 × 4 = =`);
* the largest operands the keypad can produce;
* the "arm with no pending operation after a result" path.

Expectations are written from the Windows Calculator immediate-execution model
documented in ``docs/calc-8-design-decisions.md`` decision 2.

One behaviour is recorded rather than asserted as *desirable*: pressing an
operator twice applies the pending operator immediately, using the displayed
value as both operands (`5 + +` → 10, `5 × ×` → 25). That rule predates CALC-8
(see ``tests/test_calc8_probe_repeated_operator.py``); the tests here only pin
that multiplication mirrors it and stays legal and deterministic.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
ENGINE_PATH = REPO_ROOT / "app" / "static" / "js" / "calculator-engine.js"

NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    NODE is None, reason="a JavaScript runtime (node) is not available"
)

MULTIPLY = "\u00d7"

HARNESS = r"""
const fs = require("fs");
const vm = require("vm");
const sandbox = {};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
const engine = sandbox.CalculatorEngine;

const sequences = JSON.parse(process.argv[2]).map(function (points) {
  return points.map(function (p) { return String.fromCharCode(p); }).join("");
});

function press(sequence) {
  let state = engine.createInitialState();
  for (const key of sequence) {
    if (key >= "0" && key <= "9") {
      state = engine.reduce(state, { type: "digit", digit: key });
    } else if (key === "+") {
      state = engine.reduce(state, { type: "operation", operation: "add" });
    } else if (key === "\u00d7") {
      state = engine.reduce(state, { type: "operation", operation: "multiply" });
    } else if (key === "=") {
      state = engine.reduce(state, { type: "equals" });
    } else {
      throw new Error("unsupported key: " + key);
    }
  }
  return state;
}

process.stdout.write(JSON.stringify(sequences.map(press)));
"""


def _run(sequences: list[str]) -> list[dict]:
    result = subprocess.run(
        [
            NODE,
            "-e",
            HARNESS,
            str(ENGINE_PATH),
            json.dumps([[ord(c) for c in sequence] for sequence in sequences]),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    return json.loads(result.stdout.decode("utf-8"))


# --------------------------------------------------------------------------
# Boundary operands
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        # Leading zeros collapse in the display, not in the value.
        ("05" + MULTIPLY + "2=", "10"),
        ("5" + MULTIPLY + "02=", "10"),
        # Internal zeros are preserved.
        ("100" + MULTIPLY + "10=", "1000"),
        ("105" + MULTIPLY + "10=", "1050"),
        # Multiplying by one is the identity; by zero it is zero.
        ("123456789" + MULTIPLY + "1=", "123456789"),
        ("987654321" + MULTIPLY + "0=", "0"),
        # A long multiplier chain stays exact.
        ("2" + MULTIPLY + "2" + MULTIPLY + "2" + MULTIPLY + "2=", "16"),
    ],
)
def test_boundary_operands(sequence: str, expected: str) -> None:
    assert _run([sequence])[0]["currentEntry"] == expected


def test_display_after_a_multiply_never_grows_a_leading_zero() -> None:
    """`0 × 5 = 0` — the product of zero is the single digit `0`."""
    state = _run(["0" + MULTIPLY + "5="])[0]

    assert state["currentEntry"] == "0"


# --------------------------------------------------------------------------
# Repeated keys / repeated equals
# --------------------------------------------------------------------------
def test_repeated_operator_mirrors_the_inherited_addition_rule() -> None:
    """`5 × × 2 =` — an operator pressed twice applies the pending one now.

    This is the CALC-6 rule for `5 + +` (the displayed value becomes both
    operands); CALC-8 Multiplication mirrors it rather than inventing a new
    rule. See ``tests/test_calc8_probe_repeated_operator.py``.
    """
    states = _run(["5" + MULTIPLY + MULTIPLY, "5" + MULTIPLY + MULTIPLY + "2="])

    armed = states[0]
    assert armed["pendingOperation"] == "multiply"
    assert armed["awaitingOperand"] is True
    assert armed["currentEntry"] == armed["firstOperand"] == "25"
    assert str(armed["firstOperand"]).isdigit()
    # The following operand still multiplies against the accumulated value.
    assert states[1]["currentEntry"] == "50"


def test_equals_pressed_twice_after_a_multiplication_is_stable() -> None:
    """`3 × 4 = =` must not recompute or corrupt the displayed result."""
    states = _run(["3" + MULTIPLY + "4=", "3" + MULTIPLY + "4=="])

    assert states[0]["currentEntry"] == "12"
    assert states[1]["currentEntry"] == "12"
    assert states[1]["hasResult"] is True
    assert states[1]["pendingOperation"] is None


def test_multiply_pressed_immediately_after_a_result_arms_with_the_result() -> None:
    """`3 × 4 = ×` arms the next multiplication with the displayed product."""
    state = _run(["3" + MULTIPLY + "4=" + MULTIPLY])[0]

    assert state["firstOperand"] == "12"
    assert state["pendingOperation"] == "multiply"
    assert state["awaitingOperand"] is True
    assert state["hasResult"] is False


def test_digit_after_equals_then_multiply_starts_from_the_new_number() -> None:
    """`3 × 4 = 7 × 6 =` recomputes from the freshly typed number."""
    state = _run(["3" + MULTIPLY + "4=7" + MULTIPLY + "6="])[0]

    assert state["currentEntry"] == "42"
    assert state["hasResult"] is True


def test_equals_immediately_after_multiply_keeps_the_entered_operand() -> None:
    """`12 × =` mirrors the CALC-6 `5 + =` no-op: the operand is the result."""
    state = _run(["12" + MULTIPLY + "="])[0]

    assert state["currentEntry"] == "12"
    assert state["hasResult"] is True
    assert state["pendingOperation"] is None


def test_addition_after_a_multiplication_result_uses_the_product() -> None:
    """`3 × 4 = + 5 = 17` — the product feeds the next addition."""
    assert _run(["3" + MULTIPLY + "4=+5="])[0]["currentEntry"] == "17"


def test_multiplication_after_an_addition_result_uses_the_sum() -> None:
    """`2 + 3 = × 4 = 20` — the sum feeds the next multiplication."""
    assert _run(["2+3=" + MULTIPLY + "4="])[0]["currentEntry"] == "20"


def test_all_prefixes_of_a_multiplication_are_legal_states() -> None:
    """Requirements 2-5: every prefix of `12 × 3 =` is a valid integer display."""
    sequence = "12" + MULTIPLY + "3="
    prefixes = [sequence[:index] for index in range(1, len(sequence) + 1)]
    states = _run(prefixes)

    for prefix, state in zip(prefixes, states):
        assert str(state["currentEntry"]).isdigit(), (
            f"prefix {prefix!r} produced {state['currentEntry']!r}"
        )
        assert isinstance(state["awaitingOperand"], bool)
        assert state["pendingOperation"] in {None, "add", "multiply"}
