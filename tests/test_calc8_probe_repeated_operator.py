"""Probe: is `5 × × 2 =` behaviour new in CALC-8 or inherited from CALC-6?

`applyOperation` applies the pending operator whenever `pendingOperation` is
set, without checking `awaitingOperand`. For `5 + + 2 =` that means the pending
`+` is applied to `firstOperand` and the *displayed* entry, both of which are
`5`, giving `10` and then arming `+` again — the same shape as the CALC-8
multiplication case. This test records the inherited behaviour so the CALC-8
verdict can distinguish a regression from an existing rule.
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


def test_repeated_addition_operator_shows_the_inherited_rule() -> None:
    """CALC-7 guard: a repeated operator re-arms without applying it."""
    state = _run(["5++"])[0]

    # The pending `+` is not applied to (5, 5); the first operand is carried
    # over and `+` re-arms.
    assert state["firstOperand"] == "5"
    assert state["currentEntry"] == "5"
    assert state["pendingOperation"] == "add"
    assert state["awaitingOperand"] is True


def test_repeated_multiplication_operator_mirrors_the_addition_rule() -> None:
    """`5 × ×` behaves like `5 + +`: the first operand is carried over."""
    state = _run(["5" + MULTIPLY + MULTIPLY])[0]

    assert state["firstOperand"] == "5"
    assert state["currentEntry"] == "5"
    assert state["pendingOperation"] == "multiply"
    assert state["awaitingOperand"] is True


def test_repeated_operator_is_deterministic_and_never_throws() -> None:
    """Whether or not the rule is ideal, it is stable and keeps a valid state."""
    first = _run(["5" + MULTIPLY + MULTIPLY])[0]
    second = _run(["5" + MULTIPLY + MULTIPLY])[0]

    assert first == second
    assert str(first["currentEntry"]).isdigit()
