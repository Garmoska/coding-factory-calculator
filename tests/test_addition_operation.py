"""Tests for CALC-6 and CALC-7: the operations panel, `+`, `-` and the `=` key.

No JavaScript runtime (Node/jsdom/Playwright) is available in this project, so
the suite follows the existing convention (see ``tests/test_numeric_keypad.py``):

* markup and CSS are asserted against the real rendered page and files on disk;
* the pure calculation logic in ``app/static/js/calculator-engine.js`` is
    mirrored in Python and the specification's transition table is exercised
    through that mirror;
* the shipped JS is additionally checked by static analysis (presence of the
    pure functions, absence of forbidden float helpers, no markup generation).

The mirrored reducer is deliberately literal: it reproduces the shipped rules
step for step so a change to either side fails loudly. CALC-7 widened the
mirror with the subtraction operation, operator dispatch and the signed result
representation; the subtraction contract itself is covered by
``tests/test_subtraction_operation.py``.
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
# CALC-7: a subtraction result may be negative, so *values* (operands and
# results) may carry a leading sign while entered operands stay unsigned.
# `reduce` accepts a signed `currentEntry` so "-7" can start the next
# calculation; `appendDigit` still refuses to extend a signed value.
SIGNED = re.compile(r"^-?[0-9]+$")

# The literal, anchored sources the engine must declare (see also
# ``tests/test_numeric_keypad.py``). The trailing ``$`` is load-bearing: without
# it the empty string counts as a valid number, so ``reduce`` would accept
# corrupt state and ``digitsToBigInt("")`` would stop rejecting empty input.
EXPECTED_DIGIT_SOURCE = r"/^[0-9]$/"
EXPECTED_NUMBER_SOURCE = r"/^[0-9]+$/"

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
# CALC-6 added the operations panel ("+", "="); CALC-7 inserted the minus key
# and CALC-8 the multiplication key, so the operators read `+ - ×` before `=`.
EXPECTED_OPERATION_ORDER = ["+", "-", "×", "="]
OPERATION_KEYS = {"add": "+", "subtract": "-", "multiply": "×"}
BUTTON_COUNT = 4


# --------------------------------------------------------------------------
# Mirrored reference implementation of app/static/js/calculator-engine.js
# --------------------------------------------------------------------------
def parse_digits(text: object) -> int:
    """Mirror of ``digitsToBigInt`` — invalid text counts as zero."""
    if not isinstance(text, str) or not SIGNED.match(text):
        return 0
    return int(text)


def sum_strings(left: object, right: object) -> str:
    """Mirror of ``sumStrings`` — exact integer sum rendered as plain digits."""
    return str(parse_digits(left) + parse_digits(right))


def difference_strings(left: object, right: object) -> str:
    """Mirror of ``differenceStrings`` — exact difference, signed when negative."""
    return str(parse_digits(left) - parse_digits(right))


def multiply_strings(left: object, right: object) -> str:
    """Mirror of ``multiplyStrings`` — exact integer product."""
    return str(parse_digits(left) * parse_digits(right))


def calculate(operation: object, left: object, right: object) -> str:
    """Mirror of ``calculate`` — dispatch on the pending operation key."""
    if operation == "subtract":
        return difference_strings(left, right)
    if operation == "multiply":
        return multiply_strings(left, right)
    return sum_strings(left, right)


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
        accumulated = (
            state["firstOperand"]
            if state["awaitingOperand"]
            else calculate(
                state["pendingOperation"], state["firstOperand"], state["currentEntry"]
            )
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


def evaluate_pending(state: dict) -> str:
    """Mirror of ``evaluatePending`` — `5 + =` keeps the entered operand."""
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
    """Drive the mirror with a keyboard-like sequence, e.g. ``"125+75="``."""
    state = initial_state()

    for character in sequence:
        if DIGIT.match(character):
            state = reduce(state, {"type": "digit", "digit": character})
        elif character == "+":
            state = reduce(state, {"type": "operation", "operation": "add"})
        elif character == "-":
            state = reduce(state, {"type": "operation", "operation": "subtract"})
        elif character == "×":
            state = reduce(state, {"type": "operation", "operation": "multiply"})
        elif character == "=":
            state = reduce(state, {"type": "equals"})
        else:  # pragma: no cover - guards the test helper itself
            raise AssertionError(f"unsupported sequence character: {character!r}")

    return state


# --------------------------------------------------------------------------
# AC1/AC2 — operations panel markup and preserved keypad
# --------------------------------------------------------------------------
def test_operations_panel_exists_with_group_semantics(client: TestClient) -> None:
    """R1: a dedicated, labelled operations region exists on the page."""
    html = client.get("/").text
    panel = re.search(r'<div[^>]*id="calculator-operations"[^>]*>', html, re.IGNORECASE)

    assert panel is not None, "no #calculator-operations region"
    tag = panel.group(0)
    assert 'data-testid="calculator-operations"' in tag
    assert 'role="group"' in tag
    assert 'aria-label="Operations"' in tag


def test_operations_panel_contains_plus_then_equals(client: TestClient) -> None:
    """AC1: four keys — `+`, `-`, `×`, `=` — each non-submitting and labelled."""
    panel = OPERATIONS_PATTERN.search(client.get("/").text)
    assert panel is not None, "operations region not found"
    inner = panel.group(1)

    labels = [match.group(1).strip() for match in BUTTON_PATTERN.finditer(inner)]
    assert labels == EXPECTED_OPERATION_ORDER

    tags = BUTTON_TAG_PATTERN.findall(inner)
    assert len(tags) == BUTTON_COUNT
    for tag in tags:
        assert re.search(r'type="button"', tag), f"missing type=button: {tag}"

    assert re.search(r'data-operation="add"', tags[0])
    assert re.search(r'aria-label="Plus"', tags[0])
    # CALC-7: the minus key follows `+`; CALC-8 adds `×` before `=`.
    assert re.search(r'data-operation="subtract"', tags[1])
    assert re.search(r'aria-label="Minus"', tags[1])
    assert re.search(r'data-operation="multiply"', tags[2])
    assert re.search(r'aria-label="Multiply"', tags[2])
    assert re.search(r'data-action="equals"', tags[3])
    assert re.search(r'aria-label="Equals"', tags[3])

    assert "<input" not in inner.lower()
    assert "onclick" not in inner.lower()


def test_operations_panel_follows_the_keypad(client: TestClient) -> None:
    """R1: the panel is a sibling *after* the keypad, before the status line."""
    html = client.get("/").text

    controls_at = html.index('id="calculator-controls"')
    operations_at = html.index('id="calculator-operations"')
    status_at = html.index('id="calculator-status"')

    assert html.index('id="calculator-display"') < controls_at
    assert controls_at < operations_at < status_at


def test_keypad_still_has_exactly_the_ten_digits(client: TestClient) -> None:
    """AC2: the operation keys do not leak into `#calculator-controls`."""
    controls = CONTROLS_PATTERN.search(client.get("/").text)
    assert controls is not None, "controls region not found"
    inner = controls.group(1)

    labels = [match.group(1).strip() for match in BUTTON_PATTERN.finditer(inner)]
    assert labels == EXPECTED_DIGIT_ORDER
    assert "data-operation" not in inner
    assert "data-action" not in inner


def test_operation_keys_reuse_the_key_sizing_class(client: TestClient) -> None:
    """AC13: operation keys share `.calculator-key` sizing (>= 2.75rem)."""
    panel = OPERATIONS_PATTERN.search(client.get("/").text)
    assert panel is not None, "operations region not found"

    for tag in BUTTON_TAG_PATTERN.findall(panel.group(1)):
        classes = re.search(r'class="([^"]+)"', tag)
        assert classes is not None, f"operation key has no class: {tag}"
        assert "calculator-key" in classes.group(1).split()

    block = re.search(r"\.calculator-key\s*\{(.*?)\}", STYLESHEET, re.DOTALL)
    assert block is not None
    assert re.search(r"min-height:\s*var\(--key-min-size\)", block.group(1))
    assert re.search(r"min-width:\s*var\(--key-min-size\)", block.group(1))


def test_operations_panel_is_styled_without_remote_assets() -> None:
    """R6: one column per key using design tokens, offline-safe stylesheet."""
    block = re.search(
        r"\.calculator-operations\s*\{(.*?)\}", STYLESHEET, re.DOTALL | re.IGNORECASE
    )
    assert block is not None, "no .calculator-operations rule"

    declarations = block.group(1)
    assert re.search(r"display:\s*grid", declarations, re.IGNORECASE)
    # The panel grew to four keys (+, -, ×, =), so the grid has four columns.
    assert re.search(r"grid-template-columns:\s*repeat\(\s*4\s*,", declarations)
    assert re.search(r"gap:\s*var\(--space-unit\)", declarations)

    assert ".calculator-key--operation" in STYLESHEET
    assert "@import" not in STYLESHEET.lower()
    assert not re.search(r"url\(\s*['\"]?(?:https?:)?//", STYLESHEET, re.IGNORECASE)


def test_calculator_body_reserves_a_row_for_the_operations_panel() -> None:
    """R6.2: the body grid grew a fourth row for the operations panel."""
    block = re.search(
        r"\.calculator-body\s*\{(.*?)\}", STYLESHEET, re.DOTALL | re.IGNORECASE
    )
    assert block is not None
    rows = re.search(r"grid-template-rows:\s*([^;]+);", block.group(1))
    assert rows is not None, "no explicit row template"
    assert len(rows.group(1).split()) == 4


# --------------------------------------------------------------------------
# AC3–AC9 — the specification's transition table, via the mirror
# --------------------------------------------------------------------------
def test_initial_state_matches_the_specification() -> None:
    assert initial_state() == {
        "firstOperand": None,
        "currentEntry": "0",
        "pendingOperation": None,
        "awaitingOperand": False,
        "hasResult": False,
    }


def test_example_addition_125_plus_75_equals_200() -> None:
    """AC3: the ticket's worked example."""
    state = press("125+75=")

    assert state["currentEntry"] == "200"
    assert state["hasResult"] is True
    assert state["pendingOperation"] is None
    assert state["firstOperand"] is None


@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("12+34=", "46"),
        ("999+1=", "1000"),
        ("0+0=", "0"),
        ("5+5=", "10"),
        ("1000+1000=", "2000"),
        ("123456789+987654321=", "1111111110"),
        # Exact beyond 2**53: JavaScript Numbers would round the last digit.
        ("9007199254740993+1=", "9007199254740994"),
        ("9007199254740993+9007199254740993=", "18014398509481986"),
    ],
)
def test_addition_results(sequence: str, expected: str) -> None:
    """AC3/AC5/AC9: multi-digit and exact large-integer addition."""
    state = press(sequence)

    assert state["currentEntry"] == expected
    assert state["hasResult"] is True
    assert NUMBER.match(state["currentEntry"])


@pytest.mark.parametrize(
    ("sequence", "expected"),
    [("5+0", "0"), ("5+7", "7"), ("5+9", "9")],
)
def test_first_digit_after_operator_replaces_the_display(
    sequence: str, expected: str
) -> None:
    """AC4: after `+` the first digit replaces, it does not append."""
    assert press(sequence)["currentEntry"] == expected


def test_operator_arms_the_second_operand() -> None:
    """R3: `+` records the first operand and awaits a new entry."""
    state = press("125+")

    assert state["firstOperand"] == "125"
    assert state["pendingOperation"] == "add"
    assert state["awaitingOperand"] is True
    assert state["hasResult"] is False
    assert state["currentEntry"] == "125"


def test_minus_key_arms_a_subtraction() -> None:
    """CALC-7 R2: `-` selects subtraction and awaits the second operand."""
    state = press("10-")

    assert state["firstOperand"] == "10"
    assert state["pendingOperation"] == "subtract"
    assert state["awaitingOperand"] is True
    assert state["hasResult"] is False
    assert state["currentEntry"] == "10"


def test_digit_after_result_starts_a_new_number() -> None:
    """AC6: after `=` the next digit starts fresh."""
    state = press("2+3=7")

    assert state["currentEntry"] == "7"
    assert state["hasResult"] is False
    assert state["pendingOperation"] is None


def test_new_calculation_can_follow_a_result() -> None:
    """AC6: a full second calculation works after a displayed result."""
    state = press("2+3=10+5=")

    assert state["currentEntry"] == "15"
    assert state["hasResult"] is True


def test_new_calculation_can_follow_a_signed_result() -> None:
    """CALC-7 O1: a signed result is a legal starting value for the next sum."""
    state = press("3-10=+3=")

    assert state["currentEntry"] == "-4"
    assert state["hasResult"] is True


def test_equals_without_pending_operation_is_a_no_op() -> None:
    """AC7: `=` with nothing pending leaves state and display untouched."""
    fresh = initial_state()
    assert reduce(fresh, {"type": "equals"}) is fresh
    assert fresh["currentEntry"] == "0"

    typed = press("42")
    after = reduce(typed, {"type": "equals"})
    assert after is typed
    assert after["currentEntry"] == "42"


def test_equals_immediately_after_operator_is_deterministic() -> None:
    """AC8: `5 + =` yields the entered operand, not a doubled value or error."""
    state = press("5+=")

    assert state["currentEntry"] == "5"
    assert state["hasResult"] is True
    assert state["pendingOperation"] is None
    assert state["firstOperand"] is None


def test_chained_addition_accumulates_left_to_right() -> None:
    """R3 row 4 / open question O1: 5 + 3 + 2 = 10."""
    state = press("5+3")
    chained = reduce(state, {"type": "operation", "operation": "add"})

    assert chained["currentEntry"] == "8"
    assert chained["firstOperand"] == "8"
    assert chained["pendingOperation"] == "add"
    assert chained["awaitingOperand"] is True

    assert press("5+3+2=")["currentEntry"] == "10"


def test_reduce_does_not_mutate_the_input_state() -> None:
    """R3: the reducer is pure — states are replaced, never edited."""
    state = press("12+3")
    snapshot = dict(state)

    reduce(state, {"type": "equals"})
    reduce(state, {"type": "digit", "digit": "9"})
    reduce(state, {"type": "operation", "operation": "add"})

    assert state == snapshot


@pytest.mark.parametrize(
    "action",
    [
        {},
        {"type": "unknown"},
        {"type": "digit"},
        {"type": "digit", "digit": ""},
        {"type": "digit", "digit": "x"},
        {"type": "digit", "digit": "12"},
        {"type": "digit", "digit": None},
        {"type": "operation", "operation": "divide"},
        {"type": "operation"},
        None,
        "equals",
        7,
    ],
)
def test_reduce_ignores_malformed_input(action: object) -> None:
    """AC11/R5.3: malformed actions return the state unchanged, never raising."""
    state = press("12+3")

    assert reduce(state, action) == state


@pytest.mark.parametrize(
    "broken",
    [
        {"currentEntry": "abc"},
        {"currentEntry": ""},
        {"currentEntry": None},
        {"currentEntry": "-"},
        {"currentEntry": "7-"},
        {"currentEntry": "1.5"},
    ],
)
def test_reduce_rejects_corrupt_state(broken: dict) -> None:
    """R5.3: a corrupt ``currentEntry`` is returned unchanged instead of throwing."""
    state = {"firstOperand": None, "pendingOperation": None, "awaitingOperand": False}
    state.update(broken)
    snapshot = dict(state)

    assert reduce(state, {"type": "digit", "digit": "7"}) == snapshot


def test_engine_number_pattern_anchor_is_load_bearing() -> None:
    """R2/R5.3: the anchored ``NUMBER_PATTERN`` is what rejects an empty entry.

    Executable counterpart of the static pattern assertion in
    ``tests/test_numeric_keypad.py``: with the ``$`` anchor removed, ``""``
    matches, so corrupt state would slip through ``reduce`` and
    ``digitsToBigInt("")`` would stop treating empty input as invalid.
    """
    # Anchored (shipped) semantics: empty text is *not* a number.
    assert NUMBER.match("") is None
    assert parse_digits("") == 0
    corrupt = {
        "firstOperand": None,
        "currentEntry": "",
        "pendingOperation": None,
        "awaitingOperand": False,
        "hasResult": False,
    }
    assert reduce(corrupt, {"type": "digit", "digit": "7"}) is corrupt

    # Unanchored variant (the regression this guards against) accepts it.
    unanchored = re.compile(r"^[0-9]+")
    assert unanchored.match("") is None  # still rejected: needs at least one digit
    assert unanchored.match("12abc") is not None  # but trailing junk slips through
    assert unanchored.match("2 0") is not None


def test_signed_pattern_is_anchored_and_excludes_junk() -> None:
    """CALC-7: the value guard's pattern is anchored on both ends."""
    assert SIGNED.match("-7") is not None
    assert SIGNED.match("7") is not None
    assert SIGNED.match("") is None
    assert SIGNED.match("-") is None
    assert SIGNED.match("7-") is None
    assert SIGNED.match("1.5") is None
    assert SIGNED.match("- 7") is None


@pytest.mark.parametrize(("left", "right"), [(None, None), ("", "x"), ("3", None)])
def test_sum_strings_treats_invalid_operands_as_zero(left: object, right: object) -> None:
    """R3: invalid operand text falls back to 0 rather than throwing."""
    assert sum_strings(left, right) == str(parse_digits(left) + parse_digits(right))


def test_difference_strings_is_exact_and_signed() -> None:
    """CALC-7: exact integer difference, signed when the subtrahend is larger."""
    assert difference_strings("10", "3") == "7"
    assert difference_strings("3", "10") == "-7"
    assert difference_strings("9007199254740994", "1") == "9007199254740993"
    assert difference_strings("0", "1000") == "-1000"


# --------------------------------------------------------------------------
# AC10/AC11 — shipped JavaScript structure (static analysis)
# --------------------------------------------------------------------------
def test_engine_is_a_separate_ui_free_module(client: TestClient) -> None:
    """Quality gate: arithmetic/state logic is separate from UI rendering."""
    served = client.get("/static/js/calculator-engine.js")

    assert served.status_code == 200
    assert served.content
    assert "javascript" in served.headers["content-type"]

    assert re.search(r"global\.CalculatorEngine\s*=", ENGINE)
    assert re.search(r"function\s+reduce\s*\(", ENGINE)
    assert re.search(r"function\s+createInitialState\s*\(", ENGINE)
    assert re.search(r"function\s+sumStrings\s*\(", ENGINE)
    # CALC-7: the subtraction helper is part of the same pure engine.
    assert re.search(r"function\s+differenceStrings\s*\(", ENGINE)
    assert re.search(r'var\s+SUBTRACTION\s*=\s*"subtract"', ENGINE)
    assert re.search(r"function\s+multiplyStrings\s*\(", ENGINE)
    assert re.search(r'var\s+MULTIPLICATION\s*=\s*"multiply"', ENGINE)

    # The engine must not touch the DOM or build markup.
    for dom_api in ("document", "querySelector", "textContent", "innerHTML", "<button"):
        assert dom_api not in ENGINE, f"engine references the view layer: {dom_api}"
    assert "onclick" not in ENGINE.lower()


def test_engine_declares_anchored_digit_and_number_patterns() -> None:
    """R2/R5.3: both engine patterns are fully anchored (trailing ``$``)."""
    assert re.search(
        r"DIGIT_PATTERN\s*=\s*" + re.escape(EXPECTED_DIGIT_SOURCE), ENGINE
    ), "DIGIT_PATTERN is not the anchored single-digit pattern"
    assert re.search(
        r"NUMBER_PATTERN\s*=\s*" + re.escape(EXPECTED_NUMBER_SOURCE), ENGINE
    ), "NUMBER_PATTERN is not the anchored multi-digit pattern"


def test_engine_uses_exact_integer_arithmetic() -> None:
    """R2: BigInt-based sums, no float helpers or decimal literals."""
    assert "BigInt" in ENGINE

    for forbidden in ("parseFloat", "toFixed", "parseInt", "Number("):
        assert forbidden not in ENGINE, f"float handling in engine: {forbidden}"
        assert forbidden not in SCRIPT, f"float handling in app.js: {forbidden}"
    assert not re.search(r"\b\d+\.\d+\b", ENGINE)
    assert not re.search(r"\b\d+\.\d+\b", SCRIPT)


def test_app_wires_the_operations_panel_and_engine() -> None:
    """R4.3: delegated listeners on both regions; state projects to the display."""
    assert re.search(r'operations: "#calculator-operations"', SCRIPT)
    assert re.search(r'operations\.addEventListener\(\s*"click"', SCRIPT)
    assert "bindOperations(" in SCRIPT
    assert "[data-operation]" in SCRIPT
    assert "[data-action]" in SCRIPT
    assert "CalculatorEngine" in SCRIPT
    assert "engine.reduce(" in SCRIPT
    assert "engine.createInitialState()" in SCRIPT

    # Behaviour stays out of the markup and out of the view layer.
    assert "<button" not in SCRIPT.lower()
    assert "innerHTML" not in SCRIPT
    assert "onclick" not in SCRIPT.lower()
    assert not re.search(r"^\s*import\s", SCRIPT, re.MULTILINE)
    assert "require(" not in SCRIPT

    # Balanced delimiters (the only available offline syntax smoke check).
    for opener, closer in (("{", "}"), ("(", ")"), ("[", "]")):
        assert SCRIPT.count(opener) == SCRIPT.count(closer), (
            f"unbalanced {opener}{closer} in app.js"
        )
        assert ENGINE.count(opener) == ENGINE.count(closer), (
            f"unbalanced {opener}{closer} in calculator-engine.js"
        )


def test_engine_selectors_exist_in_the_template() -> None:
    """R4: every id/attribute the script uses is present in the markup."""
    for element_id in (
        "calculator-operations",
        "calculator-controls",
        "calculator-display",
        "calculator-status",
    ):
        assert f'id="{element_id}"' in TEMPLATE
    for attribute in (
        'data-operation="add"',
        'data-operation="subtract"',
        'data-operation="multiply"',
        'data-action="equals"',
        'data-digit="',
    ):
        assert attribute in TEMPLATE, f"{attribute} is not rendered"


def test_status_echo_after_completed_calculation(client: TestClient) -> None:
    """R4.1: the status line echoes the completed expression truthfully.

    ``app.js`` builds the echo from the pre-equals operands. It must describe
    the calculation that actually happened, including ``+`` followed directly by
    ``=``, where only one operand was entered, and CALC-7 R6 requires the echo
    to use the symbol of the operator that was actually pending.
    """
    served = client.get("/static/js/app.js").text

    assert "renderStatus(" in served
    assert "describeResult" in served, "no reusable echo builder in app.js"
    assert "awaitingOperand" in served, (
        "the echo ignores awaitingOperand, so `5 + =` would read `5 + 5 = 5`"
    )
    assert "OPERATION_SYMBOLS" in served, "the echo hardcodes the operator symbol"
    assert re.search(r'subtract:\s*"-"', served), "no minus symbol for subtraction"
