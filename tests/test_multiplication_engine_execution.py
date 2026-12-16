"""CALC-8 — execute the *shipped* multiplication engine, not just a Python mirror.

The rest of the CALC-8 suite (``tests/test_multiplication_operation.py``) mirrors
``app/static/js/calculator-engine.js`` in Python. A mirror proves the
*intended* rules; it cannot prove the shipped file implements them — a diverged
mirror would keep passing while the real browser behaviour broke.

Node is present on the developer/CI image but is **not** a project dependency
(there is no package.json and no JS test runner), so these tests:

* run the real ``calculator-engine.js`` inside a ``vm`` sandbox with ``node``;
* ``pytest.skip`` when ``node`` is unavailable, so the suite stays green in an
  environment without a JS runtime (the project's accepted convention).

Nothing here is a mirror: every expectation below is a hand-computed product or
the documented left-to-right precedence rule from
``docs/calc-8-design-decisions.md``.

Two encoding traps are avoided deliberately:

* key sequences travel to the harness as JSON arrays of **code points**, so no
  non-ASCII character ever crosses ``argv`` (Windows re-decodes the command
  line in the ANSI code page, turning ``×`` into mojibake);
* the harness returns results **keyed by sequence index**, not by the sequence
  string, so the response JSON is pure ASCII as well.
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

# The harness loads the shipped engine, replays each key sequence through
# ``CalculatorEngine.reduce`` and prints the resulting states as JSON, indexed
# by the position of the sequence in the incoming array.
HARNESS = r"""
const fs = require("fs");
const vm = require("vm");

const source = fs.readFileSync(process.argv[1], "utf8");
const sandbox = {};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(source, sandbox);

const engine = sandbox.CalculatorEngine;
const sequences = JSON.parse(process.argv[2]).map(function (points) {
  return points.map(function (point) { return String.fromCharCode(point); }).join("");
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


def _code_points(sequence: str) -> list[int]:
    """Encode a key sequence as code points for the harness (see docstring)."""
    return [ord(character) for character in sequence]


def _run(sequences: list[str]) -> list[dict]:
    """Replay ``sequences`` through the shipped engine; states in input order."""
    result = subprocess.run(
        [
            NODE,
            "-e",
            HARNESS,
            str(ENGINE_PATH),
            json.dumps([_code_points(sequence) for sequence in sequences]),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        timeout=120,
    )

    assert result.returncode == 0, (
        "the shipped engine could not be executed by node:\n"
        + result.stderr.decode("utf-8", "replace")
    )
    return json.loads(result.stdout.decode("utf-8"))


def _run_one(sequence: str) -> dict:
    """Replay a single key sequence through the shipped engine."""
    return _run([sequence])[0]


def _run_probe(probe: str):
    """Run a small JS probe against the shipped engine, returning parsed JSON."""
    result = subprocess.run(
        [NODE, "-e", probe, str(ENGINE_PATH)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    return json.loads(result.stdout.decode("utf-8"))


# --------------------------------------------------------------------------
# AC1 — the `×` key exists in the shipped engine's operation vocabulary
# --------------------------------------------------------------------------
EXPORTS_PROBE = r"""
const fs = require("fs");
const vm = require("vm");
const sandbox = {};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
const e = sandbox.CalculatorEngine;
process.stdout.write(JSON.stringify({
  multiplication: e.MULTIPLICATION,
  addition: e.ADDITION,
  multiplyStrings: typeof e.multiplyStrings,
  sumStrings: typeof e.sumStrings,
  reduce: typeof e.reduce,
  createInitialState: typeof e.createInitialState,
  appendDigit: typeof e.appendDigit,
  digitsToBigInt: typeof e.digitsToBigInt
}));
"""


def test_shipped_engine_exposes_the_multiply_operation() -> None:
    """The constant and the helper the `×` key depends on are exported."""
    payload = _run_probe(EXPORTS_PROBE)

    assert payload["multiplication"] == "multiply"
    assert payload["addition"] == "add"
    assert payload["multiplyStrings"] == "function"
    assert payload["sumStrings"] == "function"
    # The pre-existing public API survives CALC-8.
    for name in ("reduce", "createInitialState", "appendDigit", "digitsToBigInt"):
        assert payload[name] == "function", f"{name} export was removed"


# --------------------------------------------------------------------------
# AC2-AC3 — a real multiplication is computed by the real engine
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("12" + MULTIPLY + "3=", "36"),  # the ticket's worked example
        ("2" + MULTIPLY + "3=", "6"),
        ("9" + MULTIPLY + "9=", "81"),
        ("10" + MULTIPLY + "10=", "100"),
        ("25" + MULTIPLY + "4=", "100"),
        ("125" + MULTIPLY + "75=", "9375"),
        ("0" + MULTIPLY + "123456789=", "0"),
        ("123456789" + MULTIPLY + "0=", "0"),
        ("1" + MULTIPLY + "1=", "1"),
        ("999" + MULTIPLY + "999=", "998001"),
        # Exact beyond 2**53 — a float implementation would round these.
        ("9007199254740993" + MULTIPLY + "3=", "27021597764222979"),
        ("999999999999999999999" + MULTIPLY + "9=", "8999999999999999999991"),
    ],
)
def test_shipped_engine_multiplies(sequence: str, expected: str) -> None:
    state = _run_one(sequence)

    assert state["currentEntry"] == expected
    assert state["hasResult"] is True
    assert state["pendingOperation"] is None
    assert state["firstOperand"] is None


def test_shipped_engine_arms_the_second_operand_on_multiply() -> None:
    """Requirement 3: `×` stores the first number and waits for the second."""
    state = _run_one("12" + MULTIPLY)

    assert state["firstOperand"] == "12"
    assert state["pendingOperation"] == "multiply"
    assert state["awaitingOperand"] is True
    assert state["hasResult"] is False


def test_shipped_engine_replaces_the_display_for_the_second_operand() -> None:
    """Requirement 4: the first digit after `×` replaces, it does not append."""
    states = _run(["12" + MULTIPLY + "7", "12" + MULTIPLY + "0"])

    assert states[0]["currentEntry"] == "7"
    assert states[1]["currentEntry"] == "0"


# --------------------------------------------------------------------------
# AC5 — subsequent operations after a displayed result
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("3" + MULTIPLY + "4=7", "7"),  # a digit starts a fresh number
        ("3" + MULTIPLY + "4=5" + MULTIPLY + "6=", "30"),  # a second calculation
        ("3" + MULTIPLY + "4=" + MULTIPLY + "5=", "60"),  # `×` continues from it
        ("3" + MULTIPLY + "4=+5=", "17"),  # `+` continues from it
        ("3" + MULTIPLY + "4=5" + MULTIPLY + "6=" + MULTIPLY + "2=", "60"),
    ],
)
def test_shipped_engine_accepts_operations_after_a_result(
    sequence: str, expected: str
) -> None:
    assert _run_one(sequence)["currentEntry"] == expected


def test_shipped_engine_keeps_addition_working() -> None:
    """Regression: CALC-6 addition behaviour is unchanged by CALC-8."""
    states = _run(["125+75=", "12+34=", "5+3+2=", "5+=", "="])

    assert states[0]["currentEntry"] == "200"
    assert states[1]["currentEntry"] == "46"
    assert states[2]["currentEntry"] == "10"
    # `5 + =` keeps the entered operand (CALC-6 O2 no-op).
    assert states[3]["currentEntry"] == "5"
    # `=` with nothing pending is a no-op on the initial display.
    assert states[4]["currentEntry"] == "0"


# --------------------------------------------------------------------------
# Decision 2 — left-to-right (immediate execution), per the design record
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        # (5 + 3) x 2 = 16, NOT 5 + (3 x 2) = 11
        ("5+3" + MULTIPLY + "2=", "16"),
        # (5 x 3) + 2 = 17, NOT 5 x (3 + 2) = 25
        ("5" + MULTIPLY + "3+2=", "17"),
        ("5" + MULTIPLY + "3" + MULTIPLY + "2=", "30"),
        # (2+3)=5, 5x4=20, 20+5=25
        ("2+3" + MULTIPLY + "4+5=", "25"),
    ],
)
def test_shipped_engine_evaluates_chains_left_to_right(
    sequence: str, expected: str
) -> None:
    assert _run_one(sequence)["currentEntry"] == expected


def test_shipped_engine_applies_the_pending_operator_when_an_operator_is_pressed() -> None:
    """`5 + 3 ×` must show 8 (the `+` just applied) and then arm `×`."""
    state = _run_one("5+3" + MULTIPLY)

    assert state["currentEntry"] == "8"
    assert state["firstOperand"] == "8"
    assert state["pendingOperation"] == "multiply"
    assert state["awaitingOperand"] is True


# --------------------------------------------------------------------------
# Decision 1 — the shipped engine stays integer-only
# --------------------------------------------------------------------------
CORRUPT_PROBE = r"""
const fs = require("fs");
const vm = require("vm");
const sandbox = {};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
const engine = sandbox.CalculatorEngine;
const corrupt = {
  firstOperand: "2",
  currentEntry: "1.5",
  pendingOperation: "multiply",
  awaitingOperand: false,
  hasResult: false
};
const after = engine.reduce(corrupt, { type: "equals" });
const fresh = engine.createInitialState();
const dotDigit = engine.reduce(fresh, { type: "digit", digit: "." });
const dashDigit = engine.reduce(fresh, { type: "digit", digit: "-" });
process.stdout.write(JSON.stringify({
  refused: after === corrupt,
  entry: corrupt.currentEntry,
  display: after.currentEntry,
  afterDot: dotDigit.currentEntry,
  afterDash: dashDigit.currentEntry
}));
"""


def test_shipped_engine_refuses_a_non_integer_entry() -> None:
    """The numeric model is integer-only: no decimal entry, no float maths.

    A `.` cannot be produced by the keypad and a corrupt non-integer entry is
    refused by the engine's ``NUMBER_PATTERN`` guard rather than computed.
    """
    payload = _run_probe(CORRUPT_PROBE)

    assert payload["refused"] is True, "a non-integer entry was multiplied"
    assert payload["entry"] == "1.5", "the corrupt state was mutated"
    assert payload["display"] == "1.5", "the corrupt display value changed"
    assert payload["afterDot"] == "0", "a `.` keypress changed the display"
    assert payload["afterDash"] == "0", "a `-` keypress changed the display"


def test_shipped_engine_never_produces_a_non_integer_display() -> None:
    """The display of a multiplication is always an integer digit string."""
    states = _run(
        [
            "12" + MULTIPLY + "3=",
            "5+3" + MULTIPLY + "2=",
            "9007199254740993" + MULTIPLY + "3=",
        ]
    )

    for state in states:
        assert str(state["currentEntry"]).isdigit(), (
            f"engine produced a non-integer display: {state['currentEntry']!r}"
        )


# --------------------------------------------------------------------------
# Robustness — malformed input against the real engine
# --------------------------------------------------------------------------
UNKNOWN_PROBE = r"""
const fs = require("fs");
const vm = require("vm");
const sandbox = {};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
const engine = sandbox.CalculatorEngine;
let state = engine.createInitialState();
for (const key of "12") {
  state = engine.reduce(state, { type: "digit", digit: key });
}
const probes = [
  { type: "operation", operation: "divide" },
  { type: "operation", operation: "Multiply" },
  { type: "operation", operation: "" },
  { type: "operation" }
];
const unchanged = probes.map(function (action) {
  return engine.reduce(state, action) === state;
});
process.stdout.write(JSON.stringify({ unchanged: unchanged }));
"""


def test_shipped_engine_ignores_unknown_operations() -> None:
    """An unknown operation name must not alter the state (no throw)."""
    payload = _run_probe(UNKNOWN_PROBE)

    assert payload["unchanged"] == [True, True, True, True], (
        "an unknown operation changed the engine state"
    )
