"""CALC-7 — behaviour of the *shipped* JavaScript engine, executed for real.

The rest of the suite mirrors ``app/static/js/calculator-engine.js`` in Python.
A mirror can drift from the file it mirrors: the mirror is Python, the product
is JavaScript, and only the static-analysis tests look at the JavaScript text.
This module closes that gap for the subtraction contract by running the
shipped file in Node and asserting the observable results of the ticket's
sequence.

The JS under test is the real file on disk, loaded the way the browser loads it
(the whole file is evaluated with a ``window`` object supplied). No production
code is modified and no copy of the logic is kept here: the assertions drive
``CalculatorEngine.reduce`` and read the same state fields ``app.js`` reads.

Skipped only when no JavaScript runtime is available on the machine, so the
suite stays green in an environment without Node (see the note in
``tests/test_addition_operation.py``).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
ENGINE_PATH = REPO_ROOT / "app" / "static" / "js" / "calculator-engine.js"

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(
    NODE is None, reason="no JavaScript runtime (node) available on this machine"
)

# Driver evaluated by Node. It reads its inputs from the environment (a
# ``node -e`` script has no script path in ``process.argv``), loads the shipped
# engine file, replays each key sequence through ``reduce`` and prints the
# resulting states plus a few direct probes as JSON.
DRIVER = r"""
const fs = require("fs");

const enginePath = process.env.CALC_ENGINE_PATH;
const sequences = JSON.parse(process.env.CALC_SEQUENCES);

const sandbox = {};
(function (window) {
  // The engine is an IIFE that publishes onto the `window` argument, which is
  // exactly what the browser does with a `<script>` tag.
  new Function("window", fs.readFileSync(enginePath, "utf8"))(window);
})(sandbox);

const engine = sandbox.CalculatorEngine;
if (!engine) {
  throw new Error("calculator-engine.js did not publish window.CalculatorEngine");
}

const ACTIONS = {
  "+": { type: "operation", operation: "add" },
  "-": { type: "operation", operation: "subtract" },
  "=": { type: "equals" }
};

function actionFor(character) {
  if (character >= "0" && character <= "9") {
    return { type: "digit", digit: character };
  }
  return ACTIONS[character];
}

function replay(sequence) {
  let state = engine.createInitialState();
  for (const character of sequence) {
    const action = actionFor(character);
    if (!action) {
      throw new Error("unsupported sequence character: " + JSON.stringify(character));
    }
    state = engine.reduce(state, action);
  }
  return state;
}

const states = {};
for (const sequence of sequences) {
  states[sequence] = replay(sequence);
}

// Direct probes: state-identity semantics of the reducer.
const typed = replay("10");
const afterSubtract = engine.reduce(typed, { type: "operation", operation: "subtract" });
const afterAdd = engine.reduce(typed, { type: "operation", operation: "add" });
const unsupported = ["multiply", "divide", "sub", "Subtract", "SUBTRACT", "subtract ", "", null];
const unsupportedIdentity = unsupported.every(function (operation) {
  return engine.reduce(typed, { type: "operation", operation: operation }) === typed;
});

const finished = replay("10-3=");
const repeatedEquals = engine.reduce(finished, { type: "equals" });

process.stdout.write(
  JSON.stringify({
    states: states,
    identity: {
      subtractChangedState: afterSubtract !== typed,
      addChangedState: afterAdd !== typed,
      unsupportedIdentity: unsupportedIdentity
    },
    repeatedEquals: {
      sameObject: repeatedEquals === finished,
      currentEntry: repeatedEquals.currentEntry,
      hasResult: repeatedEquals.hasResult
    },
    constants: { ADDITION: engine.ADDITION, SUBTRACTION: engine.SUBTRACTION },
    helpers: {
      difference10_3: engine.differenceStrings("10", "3"),
      difference3_10: engine.differenceStrings("3", "10"),
      sum125_75: engine.sumStrings("125", "75"),
      appendDigitSigned: engine.appendDigit("-7", "2"),
      appendDigitZero: engine.appendDigit("0", "7")
    }
  })
);
"""


def _run_driver(sequences: list[str]) -> dict:
    """Run the shipped engine in Node and return the JSON report."""
    environment = dict(os.environ)
    environment["CALC_ENGINE_PATH"] = str(ENGINE_PATH)
    environment["CALC_SEQUENCES"] = json.dumps(sequences)

    completed = subprocess.run(
        [NODE, "-e", DRIVER],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=environment,
    )
    assert completed.returncode == 0, (
        f"node driver failed (exit {completed.returncode}):\n"
        f"stdout: {completed.stdout}\nstderr: {completed.stderr}"
    )
    return json.loads(completed.stdout)


SEQUENCES = [
    # AC2/AC6 — the ticket's example and neighbours.
    "10-3=",
    "7-3=",
    "20-5=",
    "100-100=",
    "1000-1=",
    "100000-99999=",
    "5-0=",
    # Exactness beyond 2**53 (a Number-based implementation would round).
    "9007199254740994-1=",
    "9007199254740993-9007199254740993=",
    "18014398509481986-9007199254740993=",
    # Signed differences (spec O1).
    "3-10=",
    "0-1=",
    "0-1000=",
    "1-9007199254740993=",
    # AC3/AC4 — operator selection and second-operand entry.
    "10-",
    "10-3",
    "10-37",
    "10-0",
    "125-7",
    # AC8 — repeated equals and operator edge cases.
    "5-=",
    "100-25-25=",
    # AC9 — mixed chains stay left-to-right.
    "5+3-2=",
    "5-3+2=",
    "10-3+1-4=",
    "1-10+20=",
    "1-10+20-5=",
    "20-30+5=",
    "10+3-10=",
    "5+-3=",
    "5-+3=",
    "5-+-3=",
    # After a result.
    "3-10=+3=",
    "2+3=10-5=",
    # Regression: addition still works through the shared dispatch.
    "125+75=",
    # A digit typed after a result starts a fresh entry (hasResult clears).
    "2+3=7",
]

# Sequences that end with a displayed result (hasResult true, no pending op).
EXPECTED_RESULTS = {
    "10-3=": "7",
    "7-3=": "4",
    "20-5=": "15",
    "100-100=": "0",
    "1000-1=": "999",
    "100000-99999=": "1",
    "5-0=": "5",
    "9007199254740994-1=": "9007199254740993",
    "9007199254740993-9007199254740993=": "0",
    "18014398509481986-9007199254740993=": "9007199254740993",
    "3-10=": "-7",
    "0-1=": "-1",
    "0-1000=": "-1000",
    "1-9007199254740993=": "-9007199254740992",
    "5-=": "5",
    "100-25-25=": "50",
    "5+3-2=": "6",
    "5-3+2=": "4",
    "10-3+1-4=": "4",
    "1-10+20=": "11",
    "1-10+20-5=": "6",
    "20-30+5=": "-5",
    "10+3-10=": "3",
    "5+-3=": "2",
    "5-+3=": "8",
    "5-+-3=": "2",
    "3-10=+3=": "-4",
    "2+3=10-5=": "5",
    "125+75=": "200",
}


@pytest.fixture(scope="module")
def engine_report() -> dict:
    """One Node run of the shipped engine, shared by the tests below."""
    return _run_driver(SEQUENCES)


@pytest.mark.parametrize(("sequence", "expected"), sorted(EXPECTED_RESULTS.items()))
def test_shipped_engine_produces_the_expected_result(
    engine_report: dict, sequence: str, expected: str
) -> None:
    """AC2/AC6/AC9: the real JS engine, run in Node, shows the expected value."""
    state = engine_report["states"][sequence]

    assert state["currentEntry"] == expected
    assert state["pendingOperation"] is None
    assert state["hasResult"] is True
    assert state["firstOperand"] is None


def test_ticket_example_is_seven_in_the_shipped_engine(engine_report: dict) -> None:
    """AC2/AC6: `10 - 3 =` displays `7` — the ticket's worked example."""
    state = engine_report["states"]["10-3="]

    assert state["currentEntry"] == "7"


def test_minus_key_selects_subtraction_in_the_shipped_engine(
    engine_report: dict,
) -> None:
    """AC3/R2: the engine records `subtract` (not the hardcoded add constant)."""
    state = engine_report["states"]["10-"]

    assert state["firstOperand"] == "10"
    assert state["pendingOperation"] == "subtract"
    assert state["pendingOperation"] != engine_report["constants"]["ADDITION"]
    assert state["awaitingOperand"] is True
    assert state["hasResult"] is False
    assert state["currentEntry"] == "10"


def test_addition_still_selects_addition_in_the_shipped_engine(
    engine_report: dict,
) -> None:
    """R8: the shared dispatch did not collapse both operators into one."""
    assert (
        engine_report["constants"]["SUBTRACTION"]
        != engine_report["constants"]["ADDITION"]
    )
    assert engine_report["identity"]["addChangedState"] is True


def test_second_operand_replaces_the_display_in_the_shipped_engine(
    engine_report: dict,
) -> None:
    """AC4/R3: the first digit after `-` replaces the display, then appends."""
    states = engine_report["states"]

    assert states["10-3"]["currentEntry"] == "3"
    assert states["10-37"]["currentEntry"] == "37"
    assert states["10-0"]["currentEntry"] == "0"
    assert states["125-7"]["currentEntry"] == "7"
    assert states["125-7"]["awaitingOperand"] is False
    assert states["125-7"]["firstOperand"] == "125"


def test_digit_after_a_result_starts_a_fresh_entry(engine_report: dict) -> None:
    """AC6: after `=` the next digit replaces the result and clears hasResult."""
    state = engine_report["states"]["2+3=7"]

    assert state["currentEntry"] == "7"
    assert state["hasResult"] is False
    assert state["pendingOperation"] is None


def test_negative_difference_is_signed_not_clamped(engine_report: dict) -> None:
    """O1: `3 - 10` is `-7`, never `0`."""
    state = engine_report["states"]["3-10="]

    assert state["currentEntry"] == "-7"
    assert state["currentEntry"] != "0"


def test_subtract_is_not_a_silent_noop_in_the_shipped_engine(
    engine_report: dict,
) -> None:
    """AC5: `{type:"operation", operation:"subtract"}` returns a changed state."""
    assert engine_report["identity"]["subtractChangedState"] is True


def test_unsupported_operations_keep_returning_the_identical_state(
    engine_report: dict,
) -> None:
    """AC5/R5: widening the dispatch did not accept anything else."""
    assert engine_report["identity"]["unsupportedIdentity"] is True


def test_repeated_equals_leaves_the_shipped_result_untouched(
    engine_report: dict,
) -> None:
    """AC8: a second `=` after `10 - 3 =` changes nothing."""
    repeated = engine_report["repeatedEquals"]

    assert repeated["sameObject"] is True
    assert repeated["currentEntry"] == "7"
    assert repeated["hasResult"] is True


def test_equals_right_after_minus_is_a_deterministic_noop(engine_report: dict) -> None:
    """O4: `5 - =` mirrors `5 + =` — the entered operand is the result."""
    state = engine_report["states"]["5-="]

    assert state["currentEntry"] == "5"
    assert state["hasResult"] is True
    assert state["pendingOperation"] is None


def test_exact_integer_arithmetic_survives_the_subtraction_path(
    engine_report: dict,
) -> None:
    """R5: differences beyond 2**53 stay exact."""
    helpers = engine_report["helpers"]

    assert helpers["difference10_3"] == "7"
    assert helpers["difference3_10"] == "-7"
    assert helpers["sum125_75"] == "200"
    assert helpers["appendDigitSigned"] == "2", "a signed result is not extended"
    assert helpers["appendDigitZero"] == "7"
