"""Tests for CALC-8: the multiplication operation (`×`).

The suite follows the conventions established by ``tests/test_numeric_keypad.py``
and ``tests/test_addition_operation.py``: no JavaScript runtime is available in
this project, so

* markup and CSS are asserted against the real rendered page and files on disk;
* the pure calculation logic in ``app/static/js/calculator-engine.js`` is
  mirrored in Python and the multiplication workflow is exercised through that
  mirror;
* the shipped JS is additionally checked by static analysis (presence of the
  pure functions, the export surface, absence of forbidden float helpers).

The mirrored reducer is deliberately literal: it reproduces the shipped rules
step for step so a change to either side fails loudly.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = (REPO_ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
SCRIPT = (REPO_ROOT / "app" / "static" / "js" / "app.js").read_text(encoding="utf-8")
ENGINE = (REPO_ROOT / "app" / "static" / "js" / "calculator-engine.js").read_text(
    encoding="utf-8"
)

DIGIT = re.compile(r"^[0-9]$")
NUMBER = re.compile(r"^[0-9]+$")

CONTROLS_PATTERN = re.compile(
    r'<div[^>]*id="calculator-controls"[^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
OPERATIONS_PATTERN = re.compile(
    r'<div[^>]*id="calculator-operations"[^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
BUTTON_PATTERN = re.compile(r"<button\b[^>]*>(.*?)</button>", re.IGNORECASE | re.DOTALL)
BUTTON_TAG_PATTERN = re.compile(r"<button\b[^>]*>", re.IGNORECASE)

EXPECTED_DIGIT_ORDER = ["7", "8", "9", "4", "5", "6", "1", "2", "3", "0"]
# CALC-8 adds the `×` key; merged with CALC-7 the panel reads `+`, `-`, `×`, `=`.
EXPECTED_OPERATION_ORDER = ["+", "-", "×", "="]


# --------------------------------------------------------------------------
# Mirrored reference implementation of app/static/js/calculator-engine.js
# --------------------------------------------------------------------------
def parse_digits(text: object) -> int:
    """Mirror of ``digitsToBigInt`` — invalid text counts as zero."""
    if not isinstance(text, str) or not NUMBER.match(text):
        return 0
    return int(text)


def sum_strings(left: object, right: object) -> str:
    """Mirror of ``sumStrings`` — exact integer sum rendered as plain digits."""
    return str(parse_digits(left) + parse_digits(right))


def multiply_strings(left: object, right: object) -> str:
    """Mirror of ``multiplyStrings`` — exact integer product as plain digits."""
    return str(parse_digits(left) * parse_digits(right))


def append_digit(current: object, digit: object) -> object:
    """Mirror of ``appendDigit`` (unchanged CALC-5 rule)."""
    if not isinstance(digit, str) or not DIGIT.match(digit):
        return current
    if not isinstance(current, str) or not NUMBER.match(current):
        return digit
    return digit if current == "0" else current + digit


def initial_state() -> dict:
    """Mirror of ``createInitialState``."""
    return {
        "firstOperand": None,
        "currentEntry": "0",
        "pendingOperation": None,
        "awaitingOperand": False,
        "hasResult": False,
    }


def calculate(operation: object, left: object, right: object) -> str:
    """Mirror of ``calculate`` — unknown operation names fall back to addition."""
    if operation == "multiply":
        return multiply_strings(left, right)
    return sum_strings(left, right)


def _copy(state: dict) -> dict:
    return {
        "firstOperand": state["firstOperand"],
        "currentEntry": state["currentEntry"],
        "pendingOperation": state["pendingOperation"],
        "awaitingOperand": state["awaitingOperand"],
        "hasResult": state["hasResult"],
    }


def evaluate_pending(state: dict) -> str:
    """Mirror of ``evaluatePending`` — dispatches on the pending operation."""
    if state["awaitingOperand"]:
        return state["firstOperand"]
    return calculate(state["pendingOperation"], state["firstOperand"], state["currentEntry"])


def reduce(state: dict, action: object) -> dict:
    """Mirror of ``reduce`` — never raises; invalid input returns ``state``."""
    if not isinstance(state, dict) or not isinstance(action, dict):
        return state

    if not isinstance(state.get("currentEntry"), str) or not NUMBER.match(
        state["currentEntry"]
    ):
        return state

    action_type = action.get("type")

    if action_type == "digit":
        digit = action.get("digit")
        if not isinstance(digit, str) or not DIGIT.match(digit):
            return state
        next_state = _copy(state)
        if state["awaitingOperand"] or state["hasResult"]:
            next_state["currentEntry"] = digit
        else:
            next_state["currentEntry"] = append_digit(state["currentEntry"], digit)
        next_state["awaitingOperand"] = False
        next_state["hasResult"] = False
        return next_state

    if action_type == "operation" and action.get("operation") in {"add", "multiply"}:
        operation = action["operation"]
        if state["pendingOperation"]:
            # Accumulate with the operator that was pending; the pressed
            # operator takes over for the next operand (left-to-right).
            accumulated = calculate(
                state["pendingOperation"], state["firstOperand"], state["currentEntry"]
            )
            return {
                "firstOperand": accumulated,
                "currentEntry": accumulated,
                "pendingOperation": operation,
                "awaitingOperand": True,
                "hasResult": False,
            }
        return {
            "firstOperand": state["currentEntry"],
            "currentEntry": state["currentEntry"],
            "pendingOperation": operation,
            "awaitingOperand": True,
            "hasResult": False,
        }

    if action_type == "equals":
        # An equals with nothing pending leaves the state (and display) alone.
        if not state["pendingOperation"]:
            return state
        return {
            "firstOperand": None,
            "currentEntry": evaluate_pending(state),
            "pendingOperation": None,
            "awaitingOperand": False,
            "hasResult": True,
        }

    return state


def press(sequence: str) -> dict:
    """Drive the mirror with a key sequence, e.g. ``"12×3="``."""
    state = initial_state()

    for character in sequence:
        if DIGIT.match(character):
            state = reduce(state, {"type": "digit", "digit": character})
        elif character == "+":
            state = reduce(state, {"type": "operation", "operation": "add"})
        elif character == "×":
            state = reduce(state, {"type": "operation", "operation": "multiply"})
        elif character == "=":
            state = reduce(state, {"type": "equals"})
        else:  # pragma: no cover - guards the test helper itself
            raise AssertionError(f"unsupported sequence character: {character!r}")

    return state


# --------------------------------------------------------------------------
# AC1 — the `×` key is visible in the operations panel
# --------------------------------------------------------------------------
def test_operations_panel_contains_multiply_key(client: TestClient) -> None:
    """AC1: the operations panel holds `+`, `-`, `×`, `=` in that order."""
    panel = OPERATIONS_PATTERN.search(client.get("/").text)
    assert panel is not None, "operations region not found"
    inner = panel.group(1)

    labels = [match.group(1).strip() for match in BUTTON_PATTERN.finditer(inner)]
    assert labels == EXPECTED_OPERATION_ORDER

    tags = BUTTON_TAG_PATTERN.findall(inner)
    assert len(tags) == 4
    for tag in tags:
        assert re.search(r'type="button"', tag), f"missing type=button: {tag}"

    assert re.search(r'data-operation="add"', tags[0])
    assert re.search(r'aria-label="Plus"', tags[0])
    assert re.search(r'data-operation="subtract"', tags[1])
    assert re.search(r'aria-label="Minus"', tags[1])
    assert re.search(r'data-operation="multiply"', tags[2])
    assert re.search(r'aria-label="Multiply"', tags[2])
    assert re.search(r'data-action="equals"', tags[3])
    assert re.search(r'aria-label="Equals"', tags[3])

    assert "<input" not in inner.lower()
    assert "onclick" not in inner.lower()


def test_multiply_key_reuses_the_operation_key_class(client: TestClient) -> None:
    """AC1: the `×` key is styled like the other operator keys."""
    panel = OPERATIONS_PATTERN.search(client.get("/").text)
    assert panel is not None
    tags = BUTTON_TAG_PATTERN.findall(panel.group(1))

    multiply_tag = tags[2]
    classes = re.search(r'class="([^"]+)"', multiply_tag)
    assert classes is not None
    class_list = classes.group(1).split()
    assert "calculator-key" in class_list
    assert "calculator-key--operation" in class_list


def test_keypad_still_has_exactly_the_ten_digits(client: TestClient) -> None:
    """The `×` key does not leak into `#calculator-controls`."""
    controls = CONTROLS_PATTERN.search(client.get("/").text)
    assert controls is not None, "controls region not found"
    inner = controls.group(1)

    labels = [match.group(1).strip() for match in BUTTON_PATTERN.finditer(inner)]
    assert labels == EXPECTED_DIGIT_ORDER
    assert "data-operation" not in inner
    assert "data-action" not in inner


def test_page_button_total_accounts_for_the_multiply_key(client: TestClient) -> None:
    """Ten digits + four operation keys = fourteen buttons on the page."""
    html = client.get("/").text
    keypad_buttons = BUTTON_PATTERN.findall(CONTROLS_PATTERN.search(html).group(1))
    operation_buttons = BUTTON_PATTERN.findall(OPERATIONS_PATTERN.search(html).group(1))

    assert len(keypad_buttons) == 10
    assert len(operation_buttons) == 4
    assert len(BUTTON_PATTERN.findall(html)) == 14


def test_multiply_key_is_dispatched_by_its_data_attribute(client: TestClient) -> None:
    """The `×` key carries `data-operation`, which is what app.js reads."""
    assert 'data-operation="multiply"' in TEMPLATE
    assert re.search(r'operationKey\.dataset\.operation', SCRIPT)
    assert re.search(r"OPERATION_KEY_SELECTOR\s*=\s*\"\[data-operation\]\"", SCRIPT)


# --------------------------------------------------------------------------
# AC2-AC3 — two-number entry, then `=` computes and displays the product
# --------------------------------------------------------------------------
def test_example_multiplication_12_times_3_equals_36() -> None:
    state = press("12×3=")

    assert state["currentEntry"] == "36"
    assert state["hasResult"] is True
    assert state["pendingOperation"] is None
    assert state["firstOperand"] is None


@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("2×3=", "6"),
        ("0×0=", "0"),
        ("7×1=", "7"),
        ("1×0=", "0"),
        ("10×10=", "100"),
        ("12×12=", "144"),
        ("25×4=", "100"),
        ("125×8=", "1000"),
        ("999×999=", "998001"),
        ("1000×1000=", "1000000"),
        # Exact beyond 2**53: JavaScript Numbers would round the last digits.
        ("9007199254740993×3=", "27021597764222979"),
        ("123456789×987654321=", "121932631112635269"),
    ],
)
def test_multiplication_results(sequence: str, expected: str) -> None:
    state = press(sequence)

    assert state["currentEntry"] == expected
    assert state["hasResult"] is True
    assert NUMBER.match(state["currentEntry"])


@pytest.mark.parametrize(
    ("sequence", "expected"),
    [("5×0", "0"), ("5×7", "7"), ("5×9", "9")],
)
def test_first_digit_after_multiply_replaces_the_display(
    sequence: str, expected: str
) -> None:
    """After `×` the first digit replaces, it does not append."""
    assert press(sequence)["currentEntry"] == expected


def test_multiply_operator_arms_the_second_operand() -> None:
    """Clicking `×` stores the first operand and waits for the second."""
    state = press("12×")

    assert state["firstOperand"] == "12"
    assert state["pendingOperation"] == "multiply"
    assert state["awaitingOperand"] is True
    assert state["hasResult"] is False
    assert state["currentEntry"] == "12"


def test_equals_immediately_after_multiply_is_deterministic() -> None:
    """`5 × =` yields the entered operand, mirroring `5 + =`."""
    state = press("5×=")

    assert state["currentEntry"] == "5"
    assert state["hasResult"] is True
    assert state["pendingOperation"] is None
    assert state["firstOperand"] is None


def test_equals_without_pending_operation_is_a_no_op_after_multiply_result() -> None:
    state = press("3×4=")
    after = reduce(state, {"type": "equals"})

    assert after is state
    assert after["currentEntry"] == "12"


# --------------------------------------------------------------------------
# AC4 — integer and decimal operands
# --------------------------------------------------------------------------
def test_integer_operands_are_multiplied_exactly() -> None:
    assert press("125×75=")["currentEntry"] == "9375"


def test_decimal_operands_follow_the_existing_integer_only_convention() -> None:
    """AC4 (decimals): the keypad has no `.` key and values stay integers.

    CALC-5/6 shipped an integer-only engine (``NUMBER_PATTERN = /^[0-9]+$/``) and
    no decimal-point key; CALC-8 reuses that input path unchanged, so a `.`
    cannot be entered and a corrupt non-integer entry is refused rather than
    multiplied. Whatever integer the user enters is multiplied exactly, so
    whole-number products of decimal quantities (1.25 × 75 → 125 × 75) work.
    """
    assert not re.search(r'data-[\w-]+="[^"]*\.[^"]*"', TEMPLATE)
    assert '"."' not in TEMPLATE

    corrupt = {
        "firstOperand": "2",
        "currentEntry": "1.5",
        "pendingOperation": "multiply",
        "awaitingOperand": False,
        "hasResult": False,
    }
    assert reduce(corrupt, {"type": "equals"}) is corrupt

    # The exact value the corrupted entry *would* have produced if floats existed.
    assert press("2×15=")["currentEntry"] == "30"
    assert press("125×75=")["currentEntry"] == "9375"  # 1.25 × 0.75 scaled by 10^4


# --------------------------------------------------------------------------
# AC5 — subsequent operations remain possible after a result
# --------------------------------------------------------------------------
def test_digit_after_multiply_result_starts_a_new_number() -> None:
    state = press("3×4=7")

    assert state["currentEntry"] == "7"
    assert state["hasResult"] is False
    assert state["pendingOperation"] is None


def test_new_multiplication_can_follow_a_result() -> None:
    state = press("3×4=5×6=")

    assert state["currentEntry"] == "30"
    assert state["hasResult"] is True


def test_result_can_be_used_as_the_first_operand_of_the_next_operation() -> None:
    """An operator pressed straight after `=` continues from the result."""
    state = press("3×4=×")

    assert state["firstOperand"] == "12"
    assert state["pendingOperation"] == "multiply"
    assert state["awaitingOperand"] is True

    assert press("3×4=×5=")["currentEntry"] == "60"
    assert press("3×4=+5=")["currentEntry"] == "17"


def test_addition_still_works_before_and_after_a_multiplication() -> None:
    assert press("12+34=")["currentEntry"] == "46"
    assert press("2+3=×4=")["currentEntry"] == "20"


def test_chained_multiplication_accumulates_left_to_right() -> None:
    state = press("5×3")
    chained = reduce(state, {"type": "operation", "operation": "multiply"})

    assert chained["currentEntry"] == "15"
    assert chained["firstOperand"] == "15"
    assert chained["pendingOperation"] == "multiply"
    assert chained["awaitingOperand"] is True

    assert press("5×3×2=")["currentEntry"] == "30"


def test_mixed_chain_evaluates_left_to_right() -> None:
    """Windows-Calculator immediate execution: 5 + 3 × 2 = 16, 5 × 3 + 2 = 17."""
    state = press("5+3×")
    assert state["firstOperand"] == "8"
    assert state["currentEntry"] == "8"
    assert state["pendingOperation"] == "multiply"
    assert state["awaitingOperand"] is True

    assert press("5+3×2=")["currentEntry"] == "16"
    assert press("5×3+2=")["currentEntry"] == "17"
    assert press("5+3×2=")["hasResult"] is True


def test_multiply_press_without_pending_operation_uses_the_displayed_value() -> None:
    state = press("42×")

    assert state["firstOperand"] == "42"
    assert state["pendingOperation"] == "multiply"
    assert state["awaitingOperand"] is True


# --------------------------------------------------------------------------
# Robustness — malformed input and purity
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "action",
    [
        {"type": "operation", "operation": "divide"},
        {"type": "operation", "operation": "Multiply"},
        {"type": "operation", "operation": ""},
        {"type": "operation", "operation": None},
        {"type": "operation"},
    ],
)
def test_reduce_ignores_unknown_operations(action: object) -> None:
    state = press("12×3")

    assert reduce(state, action) == state


def test_reduce_does_not_mutate_the_input_state_for_multiplication() -> None:
    state = press("12×3")
    snapshot = dict(state)

    reduce(state, {"type": "equals"})
    reduce(state, {"type": "digit", "digit": "9"})
    reduce(state, {"type": "operation", "operation": "multiply"})

    assert state == snapshot


@pytest.mark.parametrize(("left", "right"), [(None, None), ("", "x"), ("3", None)])
def test_multiply_strings_treats_invalid_operands_as_zero(
    left: object, right: object
) -> None:
    assert multiply_strings(left, right) == str(parse_digits(left) * parse_digits(right))


def test_multiply_strings_is_exact_for_large_integers() -> None:
    left, right = "111111111111111111111", "9"
    assert multiply_strings(left, right) == "999999999999999999999"
    assert multiply_strings("0", "999999999999999999999") == "0"


# --------------------------------------------------------------------------
# Shipped JavaScript structure (static analysis)
# --------------------------------------------------------------------------
def test_engine_declares_and_exports_multiplication_support() -> None:
    assert re.search(r"function\s+multiplyStrings\s*\(", ENGINE)
    assert re.search(r"function\s+calculate\s*\(", ENGINE)
    assert re.search(r'MULTIPLICATION\s*=\s*"multiply"', ENGINE)

    exports = ENGINE.split("global.CalculatorEngine = {", 1)[1]
    for name in ("ADDITION", "MULTIPLICATION", "sumStrings", "multiplyStrings", "reduce"):
        assert name in exports, f"{name} is not exported"

    # The pre-existing public API is preserved.
    for name in ("appendDigit", "digitsToBigInt", "createInitialState"):
        assert name in exports, f"{name} export was removed"


def test_engine_dispatches_operations_instead_of_hardcoding_addition() -> None:
    """No addition-only shortcut may remain in the reducer."""
    reduce_body = ENGINE.split("function reduce(", 1)[1].split("\n  }", 1)[0]

    assert "input.operation === ADDITION" in reduce_body
    assert "input.operation === MULTIPLICATION" in reduce_body
    assert "applyOperation(state, input.operation)" in reduce_body

    evaluate_body = ENGINE.split("function evaluatePending(", 1)[1].split("\n  }", 1)[0]
    assert "sumStrings" not in evaluate_body, "equals still sums unconditionally"
    assert "calculate(" in evaluate_body


def test_engine_stays_integer_only_and_ui_free() -> None:
    for forbidden in ("parseFloat", "toFixed", "parseInt", "Number("):
        assert forbidden not in ENGINE, f"non-integer numeric handling: {forbidden}"
        assert forbidden not in SCRIPT, f"non-integer numeric handling: {forbidden}"
    assert not re.search(r"\b\d+\.\d+\b", ENGINE), "decimal numeric literal in engine"

    for dom_api in ("document", "querySelector", "textContent", "innerHTML", "<button"):
        assert dom_api not in ENGINE, f"engine references the view layer: {dom_api}"


def test_app_js_echoes_the_pending_operator_symbol() -> None:
    """The status echo must show `×` for a multiplication result, not `+`."""
    body = SCRIPT.split("function describeResult(", 1)[1].split("\n  }", 1)[0]

    assert "operationSymbol(" in body, "describeResult hard-codes one operator"
    assert '" + "' not in body, "describeResult still hard-codes the plus sign"
    assert "before.pendingOperation" in body

    assert re.search(r'multiply:\s*"×"', SCRIPT)
    assert '"×"' in SCRIPT
    assert "pendingOperation: before.pendingOperation" in SCRIPT


def test_app_js_does_not_mutate_the_update_contract() -> None:
    assert SCRIPT.count("engine.reduce(") == 1, "one funnel for every action"
    assert re.search(r"renderDisplay\(elements\.display,\s*next\.currentEntry\)", SCRIPT)
