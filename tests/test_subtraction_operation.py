"""Tests for CALC-7: the subtraction operation (minus key, ``-``, ``=``).

The suite has no JavaScript runtime (see ``tests/test_numeric_keypad.py`` for
the convention), so this module follows the CALC-6 pattern:

* the markup of the new Minus key and the three-column operations panel are
  asserted against the real rendered page and the real stylesheet;
* the pure engine in ``app/static/js/calculator-engine.js`` is mirrored in
  Python — the mirror reproduces the shipped rules step for step, including the
  operation dispatch, the signed result representation and left-to-right
  chaining;
* the shipped JS is checked by static analysis for the subtraction contract
  (``SUBTRACTION`` constant, ``differenceStrings``, the dispatch that accepts
  ``subtract``) and for the invariants the ticket must not disturb (exact
  integer arithmetic, anchored patterns, no floating-point helpers).

Contract decisions (spec open questions, defaults accepted by the plan):
O1 a negative difference is shown signed (``3 - 10 = -7``) — operands are still
   entered as unsigned digits, only results may be negative;
O3 chained mixed operators stay left-to-right (``5 + 3 - 2 = 6``);
O4 ``-`` immediately followed by ``=`` mirrors ``+ =`` (the entered operand is
   the result);
O5 the data attribute value is ``data-operation="subtract"``;
O6 the status echo uses the operator symbol (``10 - 3 = 7``).

Note on O1: a signed result is a legal calculation state, not new input.
``reduce`` accepts a signed ``currentEntry`` (``SIGNED_PATTERN``), so a displayed
``-7`` can start the next calculation (``3 - 10 = + 3 =`` gives ``-4``).
``appendDigit`` still refuses to extend a signed value, so no ``-72`` can ever
be typed.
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
STYLESHEET = (REPO_ROOT / "app" / "static" / "css" / "style.css").read_text(
    encoding="utf-8"
)

DIGIT = re.compile(r"^[0-9]$")
NUMBER = re.compile(r"^[0-9]+$")
SIGNED = re.compile(r"^-?[0-9]+$")

OPERATIONS_PATTERN = re.compile(
    r'<div[^>]*id="calculator-operations"[^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
BUTTON_PATTERN = re.compile(r"<button\b[^>]*>(.*?)</button>", re.IGNORECASE | re.DOTALL)
BUTTON_TAG_PATTERN = re.compile(r"<button\b[^>]*>", re.IGNORECASE)

EXPECTED_OPERATION_ORDER = ["+", "-", "×", "="]
OPERATION_KEYS = {"add": "+", "subtract": "-"}
FORBIDDEN_HELPERS = ("parseInt", "parseFloat", "Number(", "toFixed")


# --------------------------------------------------------------------------
# Mirrored reference implementation of app/static/js/calculator-engine.js
# --------------------------------------------------------------------------
def parse_digits(text: object) -> int:
    """Mirror of ``digitsToBigInt`` — invalid text counts as zero."""
    if not isinstance(text, str) or not SIGNED.match(text):
        return 0
    return int(text)


def sum_strings(left: object, right: object) -> str:
    """Mirror of ``sumStrings`` — exact integer sum, plain digits."""
    return str(parse_digits(left) + parse_digits(right))


def difference_strings(left: object, right: object) -> str:
    """Mirror of ``differenceStrings`` — exact difference, signed when negative."""
    return str(parse_digits(left) - parse_digits(right))


def calculate(operation: object, left: object, right: object) -> str:
    """Mirror of ``calculate`` — dispatch on the pending operation key."""
    if operation == "subtract":
        return difference_strings(left, right)
    return sum_strings(left, right)


def append_digit(current: object, digit: object) -> object:
    """Mirror of ``appendDigit`` — unsigned entries only."""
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


def _copy(state: dict) -> dict:
    return {
        "firstOperand": state["firstOperand"],
        "currentEntry": state["currentEntry"],
        "pendingOperation": state["pendingOperation"],
        "awaitingOperand": state["awaitingOperand"],
        "hasResult": state["hasResult"],
    }


def apply_operation(state: dict, operation: str) -> dict:
    """Mirror of ``applyOperation`` — accumulate left-to-right, record operator."""
    if state["pendingOperation"]:
        combined = (
            state["firstOperand"]
            if state["awaitingOperand"]
            else calculate(
                state["pendingOperation"], state["firstOperand"], state["currentEntry"]
            )
        )
        return {
            "firstOperand": combined,
            "currentEntry": combined,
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


def evaluate_pending(state: dict) -> str:
    """Mirror of ``evaluatePending`` — `- =` keeps the entered operand."""
    if state["awaitingOperand"]:
        return state["firstOperand"]
    return calculate(state["pendingOperation"], state["firstOperand"], state["currentEntry"])


def reduce(state: dict, action: object) -> dict:
    """Mirror of ``reduce`` — never raises; invalid input returns ``state``."""
    if not isinstance(state, dict) or not isinstance(action, dict):
        return state

    if not isinstance(state.get("currentEntry"), str) or not SIGNED.match(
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

    if action_type == "operation" and action.get("operation") in OPERATION_KEYS:
        return apply_operation(state, action["operation"])

    if action_type == "equals":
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
    """Drive the mirror with a key sequence, e.g. ``"10-3="``."""
    state = initial_state()

    for character in sequence:
        if DIGIT.match(character):
            state = reduce(state, {"type": "digit", "digit": character})
        elif character == "+":
            state = reduce(state, {"type": "operation", "operation": "add"})
        elif character == "-":
            state = reduce(state, {"type": "operation", "operation": "subtract"})
        elif character == "=":
            state = reduce(state, {"type": "equals"})
        else:  # pragma: no cover - guards the test helper itself
            raise AssertionError(f"unsupported sequence character: {character!r}")

    return state


# --------------------------------------------------------------------------
# AC1 — the Minus key exists in the operations panel
# --------------------------------------------------------------------------
def test_minus_button_is_rendered_in_the_operations_panel(client: TestClient) -> None:
    """AC1/R1: a Minus key with `data-operation="subtract"` inside the panel."""
    panel = OPERATIONS_PATTERN.search(client.get("/").text)
    assert panel is not None, "operations region not found"
    inner = panel.group(1)

    tags = BUTTON_TAG_PATTERN.findall(inner)
    labels = [match.group(1).strip() for match in BUTTON_PATTERN.finditer(inner)]

    assert labels == EXPECTED_OPERATION_ORDER
    minus_index = labels.index("-")
    assert minus_index < labels.index("="), "the minus key must precede `=`"

    minus_tag = tags[minus_index]
    assert re.search(r'type="button"', minus_tag), "minus key must not submit"
    assert re.search(r'data-operation="subtract"', minus_tag)
    assert re.search(r'aria-label="Minus"', minus_tag), "accessible name missing"
    assert "calculator-key--operation" in minus_tag
    assert "calculator-key" in re.search(r'class="([^"]+)"', minus_tag).group(1).split()


def test_minus_key_sits_between_plus_and_equals(client: TestClient) -> None:
    """R1: the panel reads `+`, `-`, `=` in document order."""
    panel = OPERATIONS_PATTERN.search(client.get("/").text)
    assert panel is not None
    inner = panel.group(1)

    plus_at = inner.index('data-operation="add"')
    minus_at = inner.index('data-operation="subtract"')
    equals_at = inner.index('data-action="equals"')

    assert plus_at < minus_at < equals_at


def test_operations_panel_has_one_column_per_key() -> None:
    """R1: the panel grid grew to one column per key (four after CALC-8)."""
    block = re.search(
        r"\.calculator-operations\s*\{(.*?)\}", STYLESHEET, re.DOTALL | re.IGNORECASE
    )
    assert block is not None, "no .calculator-operations rule"
    assert re.search(r"grid-template-columns:\s*repeat\(\s*4\s*,", block.group(1)), (
        "the four-key panel needs four columns"
    )
    assert ".calculator-key--operation" in STYLESHEET


def test_keypad_and_equals_key_are_unchanged(client: TestClient) -> None:
    """R8: CALC-5/CALC-6 keys keep their markup and order."""
    html = client.get("/").text
    controls = re.search(
        r'<div[^>]*id="calculator-controls"[^>]*>(.*?)</div>',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    assert controls is not None
    assert [
        match.group(1).strip() for match in BUTTON_PATTERN.finditer(controls.group(1))
    ] == ["7", "8", "9", "4", "5", "6", "1", "2", "3", "0"]

    panel = OPERATIONS_PATTERN.search(html)
    assert panel is not None
    assert re.search(r'data-action="equals"', panel.group(1))
    assert re.search(r'aria-label="Equals"', panel.group(1))


def test_page_still_exposes_no_inline_behaviour(client: TestClient) -> None:
    """R7/R8: the new key adds no inline handler and no inline script."""
    html = client.get("/").text.lower()

    assert "onclick" not in html
    for inline_handler in re.findall(r"<[^>]*?\son[a-z]+\s*=", html):
        pytest.fail(f"inline event handler attribute found: {inline_handler.strip()}")
    assert html.count("<script") == html.count("</script>") == 2


# --------------------------------------------------------------------------
# AC3/AC4 — operation selection and second operand
# --------------------------------------------------------------------------
def test_minus_operator_selects_subtraction() -> None:
    """AC3/R2: the minus key records a subtraction and awaits an operand."""
    state = press("10-")

    assert state["firstOperand"] == "10"
    assert state["pendingOperation"] == "subtract"
    assert state["awaitingOperand"] is True
    assert state["hasResult"] is False
    assert state["currentEntry"] == "10"


def test_both_supported_operations_select_their_own_pending_operation() -> None:
    """R2: the engine records the pressed operator, not a hardcoded one."""
    assert press("10+")["pendingOperation"] == "add"
    assert press("10-")["pendingOperation"] == "subtract"


def test_first_digit_after_minus_replaces_the_display() -> None:
    """AC4/R3: after `-` the first digit replaces, it does not append."""
    assert press("10-3")["currentEntry"] == "3"
    assert press("10-37")["currentEntry"] == "37"
    assert press("10-0")["currentEntry"] == "0"


def test_digits_after_minus_start_a_fresh_entry() -> None:
    """R3: existing digit-entry semantics survive `-`."""
    state = press("125-7")

    assert state["currentEntry"] == "7"
    assert state["firstOperand"] == "125"
    assert state["awaitingOperand"] is False
    assert state["hasResult"] is False


# --------------------------------------------------------------------------
# AC2/AC6 — the ticket's sequence and the arithmetic
# --------------------------------------------------------------------------
def test_ticket_example_10_minus_3_equals_7() -> None:
    """AC2/AC6: the ticket's worked example (10 -> - -> 3 -> =)."""
    state = press("10-3=")

    assert state["currentEntry"] == "7"
    assert state["hasResult"] is True
    assert state["pendingOperation"] is None
    assert state["firstOperand"] is None
    assert SIGNED.match(state["currentEntry"])


@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("7-3=", "4"),
        ("20-5=", "15"),
        ("100-100=", "0"),
        ("1000-1=", "999"),
        ("100000-99999=", "1"),
        ("5-0=", "5"),
        # Exact beyond 2**53: JavaScript Numbers would round the last digit.
        ("9007199254740994-1=", "9007199254740993"),
        ("9007199254740993-9007199254740993=", "0"),
        ("18014398509481986-9007199254740993=", "9007199254740993"),
    ],
)
def test_subtraction_results(sequence: str, expected: str) -> None:
    """AC6: exact integer subtraction, plus arbitrary-length operands."""
    state = press(sequence)

    assert state["currentEntry"] == expected
    assert state["hasResult"] is True
    assert SIGNED.match(state["currentEntry"])


@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("3-10=", "-7"),
        ("0-1=", "-1"),
        ("0-1000=", "-1000"),
        ("1-9007199254740993=", "-9007199254740992"),
    ],
)
def test_negative_differences_are_signed_exact_values(
    sequence: str, expected: str
) -> None:
    """O1: a negative difference is shown signed, never clamped to 0."""
    state = press(sequence)

    assert state["currentEntry"] == expected
    assert state["hasResult"] is True
    assert state["currentEntry"] != "0"


def test_mirror_arithmetic_matches_the_engine_contract() -> None:
    """Guard rail: the mirror stays literal (exact sum/difference parity)."""
    assert sum_strings("10", "3") == "13"
    assert difference_strings("10", "3") == "7"
    assert difference_strings("3", "10") == "-7"
    assert parse_digits("-7") == -7
    assert parse_digits("7") == 7
    assert parse_digits("nope") == 0


# --------------------------------------------------------------------------
# AC5 — the reducer accepts `subtract` and returns a new state
# --------------------------------------------------------------------------
def test_reduce_accepts_the_subtract_operation() -> None:
    """AC5/R2: `{type:"operation", operation:"subtract"}` changes the state."""
    state = press("10")
    after = reduce(state, {"type": "operation", "operation": "subtract"})

    assert after is not state, "subtract must not be a silent no-op"
    assert after["pendingOperation"] == "subtract"
    assert after["firstOperand"] == "10"


@pytest.mark.parametrize(
    "operation",
    ["multiply", "divide", "sub", "Subtract", "SUBTRACT", "subtract ", "", None],
)
def test_unsupported_operations_remain_a_silent_noop(operation: object) -> None:
    """AC5: any other operation string still returns the identical state."""
    state = press("10")
    assert reduce(state, {"type": "operation", "operation": operation}) is state


def test_subtraction_operation_is_exported_from_the_engine() -> None:
    """R2: the operation key is a named constant, like `ADDITION`."""
    assert re.search(r'var\s+SUBTRACTION\s*=\s*"subtract"', ENGINE)
    assert re.search(r"SUBTRACTION\s*:\s*SUBTRACTION", ENGINE)


# --------------------------------------------------------------------------
# AC8/AC9 — repeated equals, operator edge cases and chaining
# --------------------------------------------------------------------------
def test_repeated_equals_keeps_the_same_result() -> None:
    """AC8: a second `=` after a completed subtraction does not corrupt state."""
    state = press("10-3=")
    after = reduce(state, {"type": "equals"})

    assert after is state, "repeated `=` must leave the result untouched"
    assert after["currentEntry"] == "7"
    assert after["hasResult"] is True


def test_equals_immediately_after_minus_is_deterministic() -> None:
    """O4: `5 - =` mirrors `5 + =` — the entered operand is the result."""
    state = press("5-=")

    assert state["currentEntry"] == "5"
    assert state["hasResult"] is True
    assert state["pendingOperation"] is None
    assert state["firstOperand"] is None


def test_equals_without_any_pending_operation_is_still_a_noop() -> None:
    """R8: `=` after digits only ignores the subtraction machinery."""
    state = press("42")
    assert reduce(state, {"type": "equals"}) is state


def test_chained_subtraction_accumulates_left_to_right() -> None:
    """O3: 100 - 25 - 25 = 50."""
    state = reduce(press("100-25"), {"type": "operation", "operation": "subtract"})

    assert state["currentEntry"] == "75", "the first difference is shown while chaining"
    assert state["firstOperand"] == "75"
    assert state["pendingOperation"] == "subtract"
    assert state["awaitingOperand"] is True

    assert press("100-25-25=")["currentEntry"] == "50"


@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("5+3-2=", "6"),
        ("5-3+2=", "4"),
        ("10-3+1-4=", "4"),
        ("1-10+20=", "11"),
        ("1-10+20-5=", "6"),
        ("20-30+5=", "-5"),
        ("10+3-10=", "3"),
    ],
)
def test_mixed_operator_chains_stay_left_to_right(sequence: str, expected: str) -> None:
    """O3: operators accumulate left-to-right across both supported operations."""
    assert press(sequence)["currentEntry"] == expected


def test_operator_pressed_straight_after_another_operator_carries_the_operand() -> None:
    """`5 + - 3 = 2`: the pending operator is replaced without combining."""
    state = press("5+-")

    assert state["firstOperand"] == "5"
    assert state["pendingOperation"] == "subtract"
    assert state["awaitingOperand"] is True

    assert press("5+-3=")["currentEntry"] == "2"
    assert press("5-+3=")["currentEntry"] == "8"


def test_triple_operator_before_the_second_operand_stays_deterministic() -> None:
    """R4: `5 - + - 3 = 2` — the last operator pressed wins."""
    state = press("5-+-")

    assert state["firstOperand"] == "5"
    assert state["pendingOperation"] == "subtract"
    assert state["awaitingOperand"] is True

    assert press("5-+-3=")["currentEntry"] == "2"


# --------------------------------------------------------------------------
# AC6 — after a result: fresh entry, signed values are not operands
# --------------------------------------------------------------------------
def test_digit_after_a_subtraction_result_starts_a_new_number() -> None:
    """AC6: the next digit starts fresh after `=`."""
    state = press("10-3=7")

    assert state["currentEntry"] == "7"
    assert state["hasResult"] is False
    assert state["pendingOperation"] is None


def test_non_negative_result_can_start_the_next_calculation() -> None:
    """AC6: a new calculation follows a displayed subtraction result."""
    state = press("10-3=+7=")

    assert state["currentEntry"] == "14"
    assert state["hasResult"] is True


def test_negative_current_entry_is_not_typed_by_digits() -> None:
    """O2: `appendDigit` keeps refusing a signed entry, so no `-72` is typed."""
    assert append_digit("-7", "2") == "2"
    assert append_digit("7", "2") == "72"


def test_negative_result_is_a_legal_starting_value_for_the_next_calculation() -> None:
    """O1: a signed result is a legal state; the next calculation may use it.

    A ``currentEntry`` of ``-7`` is accepted by ``reduce`` (the value guard is
    ``SIGNED_PATTERN``), so the calculator is never left read-only after a
    subtraction. ``appendDigit`` still refuses to extend a signed value, so
    typing digits after a negative result starts a fresh unsigned operand.
    """
    state = press("3-10=")
    assert state["currentEntry"] == "-7"

    for action in (
        {"type": "digit", "digit": "2"},
        {"type": "operation", "operation": "subtract"},
        {"type": "operation", "operation": "add"},
    ):
        assert reduce(state, action) is not state, action

    # A fresh operand replaces the signed result ...
    assert press("3-10=2")["currentEntry"] == "2"

    # ... and the signed value itself can start the next calculation.
    assert press("3-10=+3=")["currentEntry"] == "-4"
    assert press("3-10=-1=")["currentEntry"] == "-8"


def test_subtraction_never_mutates_the_input_state() -> None:
    """R5: the reducer stays pure for the new operation too."""
    state = press("10-3")
    snapshot = dict(state)

    reduce(state, {"type": "operation", "operation": "subtract"})
    reduce(state, {"type": "equals"})
    reduce(state, {"type": "digit", "digit": "9"})

    assert state == snapshot


@pytest.mark.parametrize("broken", ["", "abc", None, "-", "7-", "1.5", "- 7"])
def test_corrupt_state_is_still_refused_before_subtraction(broken: object) -> None:
    """R5: the value-pattern guard still runs first, even for `subtract`."""
    state = {
        "firstOperand": None,
        "currentEntry": broken,
        "pendingOperation": None,
        "awaitingOperand": False,
        "hasResult": False,
    }

    assert reduce(state, {"type": "operation", "operation": "subtract"}) is state


def test_a_signed_value_is_not_corrupt_state() -> None:
    """O1: a displayed negative result is a legal starting value."""
    state = {
        "firstOperand": None,
        "currentEntry": "-7",
        "pendingOperation": None,
        "awaitingOperand": False,
        "hasResult": True,
    }

    after = reduce(state, {"type": "operation", "operation": "subtract"})

    assert after is not state
    assert after["firstOperand"] == "-7"
    assert after["pendingOperation"] == "subtract"
    assert after["awaitingOperand"] is True


# --------------------------------------------------------------------------
# AC10 — shipped JavaScript structure and invariants for subtraction
# --------------------------------------------------------------------------
def test_engine_declares_the_subtraction_contract() -> None:
    """R2/R4: the engine owns the subtraction arithmetic and the dispatch."""
    assert re.search(r"function\s+differenceStrings\s*\(", ENGINE)
    assert re.search(r"function\s+calculate\s*\(", ENGINE)

    calculate_body = ENGINE.split("function calculate(", 1)[1].split("\n  }", 1)[0]
    assert "SUBTRACTION" in calculate_body, "calculate must branch on subtraction"
    assert "differenceStrings(" in calculate_body
    assert "sumStrings(" in calculate_body

    reduce_body = ENGINE.split("function reduce(", 1)[1].split("\n  }", 1)[0]
    assert "SUBTRACTION" in reduce_body, "reduce must accept the subtract operation"
    assert "applyOperation(state, input.operation)" in reduce_body, (
        "the pressed operator must be handed to applyOperation"
    )

    apply_body = ENGINE.split("function applyOperation(", 1)[1].split("\n  }", 1)[0]
    assert "calculate(" in apply_body, "chained operators must use the pending operation"
    assert "pendingOperation: operation" in apply_body, (
        "applyOperation must record the pressed operator"
    )


def test_engine_keeps_exact_integer_arithmetic_only() -> None:
    """R5: subtraction is BigInt-exact; no float helper appears anywhere."""
    assert "BigInt" in ENGINE
    for forbidden in FORBIDDEN_HELPERS:
        assert forbidden not in ENGINE, f"engine uses {forbidden}"
        assert forbidden not in SCRIPT, f"app.js uses {forbidden}"
    assert not re.search(r"\b\d+\.\d+\b", ENGINE)
    assert not re.search(r"\b\d+\.\d+\b", SCRIPT)


def test_engine_patterns_stay_anchored_literals() -> None:
    """R5/AC10: the numeric guards stay anchored literals, signed values included."""
    assert "/^[0-9]$/" in ENGINE, "DIGIT_PATTERN must stay the anchored literal"
    assert "/^[0-9]+$/" in ENGINE, "NUMBER_PATTERN must stay the anchored literal"
    assert "/^-?[0-9]+$/" in ENGINE, "SIGNED_PATTERN must be an anchored literal"
    assert re.search(r"var\s+SIGNED_PATTERN\s*=\s*/", ENGINE)


def test_engine_remains_ui_free_for_the_subtraction_change() -> None:
    """R5: arithmetic logic stays out of the view layer."""
    for dom_api in ("document", "querySelector", "textContent", "innerHTML", "<button"):
        assert dom_api not in ENGINE, f"engine references the view layer: {dom_api}"
    assert "onclick" not in ENGINE.lower()
    assert SCRIPT.count("engine.reduce(") == 1, "one funnel for every action"


# --------------------------------------------------------------------------
# AC7 — the status echo is operator-aware
# --------------------------------------------------------------------------
def test_status_echo_for_subtraction_uses_the_minus_symbol() -> None:
    """AC7/R6: the echo for `10 - 3 =` reads `10 - 3 = 7`."""
    body = SCRIPT.split("function describeResult(", 1)[1].split("\n  }", 1)[0]
    symbol_map = re.search(r"var\s+OPERATION_SYMBOLS\s*=\s*\{(.*?)\};", SCRIPT, re.DOTALL)

    assert symbol_map is not None, "no operation-symbol table in app.js"
    symbols = dict(re.findall(r"(\w+):\s*\"([^\"]*)\"", symbol_map.group(1)))
    assert symbols == {"add": "+", "subtract": "-", "multiply": "×"}
    assert "before.pendingOperation" in body, (
        "describeResult must read the operation that was pending"
    )

    # Rebuild the echo from the shipped symbol table.
    def echo(first: str, current: str, operation: str, result: str) -> str:
        return f"{first} {symbols[operation]} {current} = {result}"

    assert echo("10", "3", "subtract", "7") == "10 - 3 = 7"
    assert echo("3", "10", "subtract", "-7") == "3 - 10 = -7"
    assert echo("125", "75", "add", "200") == "125 + 75 = 200"


def test_equals_handler_snapshot_carries_the_pending_operation() -> None:
    """R6: the echo snapshot passed to describeResult names the operation."""
    body = SCRIPT.split("function onOperationsClick(", 1)[1].split("\n  }", 1)[0]

    assert "pendingOperation: before.pendingOperation" in body


def test_app_js_wires_the_minus_key_through_the_existing_delegation() -> None:
    """R2: the minus key needs no new wiring — the existing funnel handles it."""
    assert re.search(r"operationKey\.dataset\.operation", SCRIPT)
    assert not re.search(r'type:\s*"operation",\s*operation:\s*"subtract"', SCRIPT), (
        "app.js must not hardcode the operation value"
    )
    assert 'data-operation="subtract"' in TEMPLATE
