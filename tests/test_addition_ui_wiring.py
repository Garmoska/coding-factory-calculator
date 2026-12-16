"""CALC-6/CALC-7 — UI wiring regression tests for the arithmetic workflows.

The rest of the suite exercises the arithmetic engine through a Python mirror
of ``app/static/js/calculator-engine.js``. This module covers the *other* half
of the feature: the DOM wiring in ``app/static/js/app.js`` that turns key
presses into engine actions and engine state into the display value.

No JavaScript runtime exists in this project, so the wiring is checked
statically (structure/delegation/served-asset integrity) and by replaying the
specification's primary user-facing sequences through a small harness that
models exactly the contract ``app.js`` relies on:

    state = engine.reduce(state, {type: "operation", operation: key.dataset.operation})

Any divergence between the selectors ``app.js`` uses and the markup shipped by
``app/templates/index.html`` would silently break the workflow without failing
an arithmetic test, so both sides are cross-checked here. CALC-7 adds the minus
key (`-` / ``data-operation="subtract"``) to the same contract.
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

BUTTON_PATTERN = re.compile(r"<button\b[^>]*>(.*?)</button>", re.IGNORECASE | re.DOTALL)
BUTTON_TAG_PATTERN = re.compile(r"<button\b[^>]*>", re.IGNORECASE)
SCRIPT_TAG_PATTERN = re.compile(r"<script\b[^>]*>", re.IGNORECASE)

NUMBER = re.compile(r"^[0-9]+$")
SIGNED = re.compile(r"^-?[0-9]+$")
KEY_OPERATIONS = {"+": "add", "-": "subtract", "×": "multiply", "=": "equals"}


# --------------------------------------------------------------------------
# Engine mirror (same rules as app/static/js/calculator-engine.js)
# --------------------------------------------------------------------------
def _initial() -> dict:
    return {
        "firstOperand": None,
        "currentEntry": "0",
        "pendingOperation": None,
        "awaitingOperand": False,
        "hasResult": False,
    }


def _parse(text: object) -> int:
    if not isinstance(text, str) or not SIGNED.match(text):
        return 0
    return int(text)


def _sum(left: object, right: object) -> str:
    return str(_parse(left) + _parse(right))


def _difference(left: object, right: object) -> str:
    return str(_parse(left) - _parse(right))


def _product(left: object, right: object) -> str:
    return str(_parse(left) * _parse(right))


def _calculate(operation: str, left: object, right: object) -> str:
    if operation == "subtract":
        return _difference(left, right)
    if operation == "multiply":
        return _product(left, right)
    return _sum(left, right)


def _reduce(state: dict, action: dict) -> dict:
    kind = action.get("type")

    if kind == "digit":
        digit = action["digit"]
        if state["awaitingOperand"] or state["hasResult"]:
            entry = digit
        else:
            entry = digit if state["currentEntry"] == "0" else state["currentEntry"] + digit
        return {
            "firstOperand": state["firstOperand"],
            "currentEntry": entry,
            "pendingOperation": state["pendingOperation"],
            "awaitingOperand": False,
            "hasResult": False,
        }

    if kind == "operation":
        operation = action["operation"]
        assert operation in {"add", "subtract", "multiply"}, operation
        if state["pendingOperation"]:
            combined = (
                state["firstOperand"]
                if state["awaitingOperand"]
                else _calculate(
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

    if kind == "equals":
        if not state["pendingOperation"]:
            return state
        total = (
            state["firstOperand"]
            if state["awaitingOperand"]
            else _calculate(
                state["pendingOperation"], state["firstOperand"], state["currentEntry"]
            )
        )
        return {
            "firstOperand": None,
            "currentEntry": total,
            "pendingOperation": None,
            "awaitingOperand": False,
            "hasResult": True,
        }

    return state


def _click(state: dict, label: str) -> dict:
    """Press one on-screen key exactly as ``app.js`` does."""
    if label.isdigit():
        return _reduce(state, {"type": "digit", "digit": label})
    if label == "+":
        return _reduce(state, {"type": "operation", "operation": "add"})
    if label == "-":
        return _reduce(state, {"type": "operation", "operation": "subtract"})
    if label == "×":
        return _reduce(state, {"type": "operation", "operation": "multiply"})
    if label == "=":
        return _reduce(state, {"type": "equals"})
    raise AssertionError(f"unexpected key label: {label!r}")


def _click_all(state: dict, sequence: str) -> dict:
    """``"125+75="`` → press 1,2,5,+,7,5,= through the view contract."""
    for label in sequence:
        state = _click(state, label)
    return state


# --------------------------------------------------------------------------
# Markup contract shared with app.js
# --------------------------------------------------------------------------
def _key_labels(html: str) -> dict[str, str]:
    """Map each rendered key to the data attribute ``app.js`` dispatches on."""
    mapping: dict[str, str] = {}
    for tag, label in zip(
        BUTTON_TAG_PATTERN.findall(html),
        (m.group(1).strip() for m in BUTTON_PATTERN.finditer(html)),
    ):
        if (match := re.search(r'data-digit="([0-9])"', tag)) is not None:
            mapping[label] = f"digit:{match.group(1)}"
        elif (match := re.search(r'data-operation="([a-z]+)"', tag)) is not None:
            mapping[label] = f"operation:{match.group(1)}"
        elif (match := re.search(r'data-action="([a-z]+)"', tag)) is not None:
            mapping[label] = f"action:{match.group(1)}"
    return mapping


def test_every_rendered_key_is_dispatchable_by_app_js(client: TestClient) -> None:
    """A key without a data attribute is a dead button in the calculation flow."""
    mapping = _key_labels(client.get("/").text)

    assert set(mapping) == {str(d) for d in range(10)} | {"+", "-", "×", "="}
    assert mapping["+"] == "operation:add"
    assert mapping["-"] == "operation:subtract"
    assert mapping["×"] == "operation:multiply"
    assert mapping["="] == "action:equals"
    for digit in "0123456789":
        assert mapping[digit] == f"digit:{digit}"


def test_app_js_selector_constants_match_rendered_markup(client: TestClient) -> None:
    """The delegated selectors must exist in the served page."""
    html = client.get("/").text

    for attribute in re.findall(r'=\s*"(\[[^"]+\])"', SCRIPT):
        attribute_name = attribute.strip("[]")
        assert f"{attribute_name}=" in html, f"{attribute} is never rendered"
    for element_id in re.findall(r'"(#calculator[\w-]*)"', SCRIPT):
        assert f'id="{element_id.lstrip("#")}"' in html, f"{element_id} is missing"


def test_app_js_dispatches_real_key_attributes_not_hardcoded_values() -> None:
    """State transitions are driven by the clicked key, not a literal."""
    assert re.search(r"key\.dataset\.digit", SCRIPT), "digit read from the DOM key"
    assert re.search(r"operationKey\.dataset\.operation", SCRIPT)
    assert not re.search(r'type:\s*"operation",\s*operation:\s*"add"', SCRIPT)
    assert SCRIPT.count("engine.reduce(") == 1, "one funnel for every action"


def test_engine_is_loaded_before_app_js() -> None:
    """app.js reads window.CalculatorEngine at load time, so order matters."""
    script_tags = SCRIPT_TAG_PATTERN.findall(TEMPLATE)
    engine_tags = [tag for tag in script_tags if "calculator-engine.js" in tag]
    app_tags = [tag for tag in script_tags if 'js/app.js' in tag]

    assert len(engine_tags) == 1, f"expected one engine tag, got {engine_tags}"
    assert len(app_tags) == 1, f"expected one app tag, got {app_tags}"
    assert TEMPLATE.index(engine_tags[0]) < TEMPLATE.index(app_tags[0])
    for tag in (engine_tags[0], app_tags[0]):
        assert re.search(r"\bdefer\b", tag), f"script is not deferred: {tag}"


def test_both_scripts_are_served_and_parse_balanced(client: TestClient) -> None:
    """Guard against a broken bundle: both assets serve and delimiters balance."""
    for path in ("/static/js/calculator-engine.js", "/static/js/app.js"):
        response = client.get(path)
        assert response.status_code == 200, path
        text = response.text
        for opener, closer in (("{", "}"), ("(", ")"), ("[", "]")):
            assert text.count(opener) == text.count(closer), f"{path}: {opener}{closer}"

    # No module syntax that the plain ``<script src>`` wiring could not run.
    for text in (ENGINE, SCRIPT):
        assert "export default" not in text
        assert not re.search(r"^\s*(import|export)\s", text, re.MULTILINE)


def test_display_is_written_from_engine_state() -> None:
    """R4.1: the result lives in the display, projected from state.currentEntry."""
    assert re.search(
        r"renderDisplay\(elements\.display,\s*next\.currentEntry\)", SCRIPT
    ), "the display must be written from state.currentEntry"


def test_noop_actions_do_not_repaint_the_display() -> None:
    """R5.1: `=` with nothing pending leaves the display untouched."""
    assert re.search(r"if\s*\(next === previous\)\s*\{", SCRIPT), (
        "app.js must skip rendering when reduce() returns the same state"
    )
    initial = _initial()
    assert _click(initial, "=") is initial


# --------------------------------------------------------------------------
# End-to-end interaction sequences (markup keys -> engine state -> display)
# --------------------------------------------------------------------------
def test_ticket_example_through_the_view_contract(client: TestClient) -> None:
    """AC3: 125 + 75 = 200, as a user would click it."""
    mapping = _key_labels(client.get("/").text)
    state = _initial()

    for label in "125+75=":
        assert label in mapping, f"key {label!r} is not on the page"
        state = _click(state, label)

    assert state["currentEntry"] == "200"
    assert state["hasResult"] is True


def test_subtraction_example_through_the_view_contract(client: TestClient) -> None:
    """CALC-7 AC2: 10 - 3 = 7, as a user would click it."""
    mapping = _key_labels(client.get("/").text)
    state = _initial()

    for label in "10-3=":
        assert label in mapping, f"key {label!r} is not on the page"
        state = _click(state, label)

    assert state["currentEntry"] == "7"
    assert state["hasResult"] is True


@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("125+75=", "200"),
        ("1+1=", "2"),
        ("7+0=", "7"),
        ("0+7=", "7"),
        ("12+34=", "46"),
        ("999+1=", "1000"),
        ("1+2+3+4=", "10"),
        ("50+50=10+5=", "15"),
        ("2+3=7", "7"),
        ("42=", "42"),
        ("5+=", "5"),
        ("=", "0"),
        ("9007199254740993+1=", "9007199254740994"),
        # CALC-7 — subtraction, including a negative result, a chained mixed
        # sequence and exact large integers.
        ("10-3=", "7"),
        ("3-10=", "-7"),
        ("5-5=", "0"),
        ("5-=", "5"),
        ("5+3-2=", "6"),
        ("100-25-25=", "50"),
        ("9007199254740994-1=", "9007199254740993"),
        ("3-10=+7=", "0"),
    ],
)
def test_display_value_after_each_sequence(
    client: TestClient, sequence: str, expected: str
) -> None:
    """AC3-AC9: the value the display would show after the clicks."""
    available = set(_key_labels(client.get("/").text))

    assert set(sequence) <= available, f"missing keys: {set(sequence) - available}"
    assert _click_all(_initial(), sequence)["currentEntry"] == expected


def test_digit_after_equals_clears_the_result_flag(client: TestClient) -> None:
    """AC6: the display restarts, and a following `+ ... =` uses the new number."""
    assert set("2+3=7") <= set(_key_labels(client.get("/").text))

    state = _click_all(_initial(), "2+3=")
    state = _click(state, "4")
    assert state["hasResult"] is False
    assert state["pendingOperation"] is None

    state = _click(state, "+")
    state = _click(state, "1")
    state = _click(state, "=")
    assert state["currentEntry"] == "5"


def test_digit_after_negative_result_starts_an_unsigned_entry(client: TestClient) -> None:
    """CALC-7: operands stay unsigned, so a digit after `-7` starts fresh."""
    available = set(_key_labels(client.get("/").text))
    assert set("3-10=2") <= available

    state = _click_all(_initial(), "3-10=")
    assert state["currentEntry"] == "-7"

    state = _click(state, "2")
    assert state["currentEntry"] == "2"
    assert state["hasResult"] is False

    state = _click_all(state, "-5=")
    assert state["currentEntry"] == "-3"


def test_incomplete_operation_never_raises(client: TestClient) -> None:
    """AC8: every prefix of a calculation is a legal, error-free state."""
    mapping = set(_key_labels(client.get("/").text))
    sequence = "125+75="

    state = _initial()
    for label in sequence:
        assert label in mapping
        state = _click(state, label)
        assert NUMBER.match(state["currentEntry"]), (
            f"display not an integer after {label!r}: {state['currentEntry']!r}"
        )


def test_incomplete_subtraction_never_raises(client: TestClient) -> None:
    """CALC-7 AC8: every prefix of a subtraction is a legal signed integer."""
    mapping = set(_key_labels(client.get("/").text))

    state = _initial()
    for label in "3-10=":
        assert label in mapping
        state = _click(state, label)
        assert SIGNED.match(state["currentEntry"]), (
            f"display not an integer after {label!r}: {state['currentEntry']!r}"
        )


def test_no_alert_or_unhandled_error_path_in_the_view_layer() -> None:
    """R5.4: failures must not surface as dialogs or swallowed console errors."""
    for text in (SCRIPT, ENGINE):
        assert "alert(" not in text
        assert "confirm(" not in text
        assert "console.error" not in text


# --------------------------------------------------------------------------
# Preserved CALC-5 behaviour (regression)
# --------------------------------------------------------------------------
def test_calculator_ready_event_still_contract_compatible() -> None:
    """R4.4: the existing event contract survives the CALC-6/CALC-7 changes."""
    assert '"calculator:ready"' in SCRIPT
    assert re.search(r'dataset\.ready\s*=\s*"true"', SCRIPT)
    assert re.search(r"detail:\s*\{\s*elements:\s*elements\s*\}", SCRIPT)


def test_digit_entry_regression_via_pure_engine(client: TestClient) -> None:
    """CALC-5 behaviour intact: leading zero replaced, internals kept."""
    engine = client.get("/static/js/calculator-engine.js").text

    assert re.search(r"function\s+appendDigit\s*\(", engine)
    assert _click_all(_initial(), "007")["currentEntry"] == "7"
    assert _click_all(_initial(), "105")["currentEntry"] == "105"
    assert _click_all(_initial(), "000")["currentEntry"] == "0"
