"""Tests for the numeric keypad markup and digit-entry implementation.

No JavaScript runtime (Node/jsdom/Playwright) is available in this project, so
``app.js`` exposes a small pure function (``appendDigit``) whose logic is
mirrored here. These tests read the real files from disk and the real rendered
page, and check:

* the rendered page carries exactly ten digit buttons in the documented grid
  order, plus the operation keys in their own panel (``+``, ``-``, ``×`` and
  ``=``);
* ``app.js`` defines the digit-append rule and wires it to the keypad;
* the mirrored reference implementation satisfies the specification's digit
  table (leading-zero replacement, accumulation, integers only).

Real browser/keypress simulation is out of scope (spec section 7, accepted
risk), so the mirror is kept deliberately literal to fail loudly if the shipped
rule changes.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = (REPO_ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")
SCRIPT = (REPO_ROOT / "app" / "static" / "js" / "app.js").read_text(encoding="utf-8")
STYLESHEET = (REPO_ROOT / "app" / "static" / "css" / "style.css").read_text(
    encoding="utf-8"
)
ENGINE = (REPO_ROOT / "app" / "static" / "js" / "calculator-engine.js").read_text(
    encoding="utf-8"
)

EXPECTED_DIGIT_ORDER = ["7", "8", "9", "4", "5", "6", "1", "2", "3", "0"]
# CALC-6 added the operations panel ("+", "="); CALC-7 added the minus key and
# CALC-8 the multiplication key, so the operators read `+ - ×` before `=`.
EXPECTED_OPERATION_ORDER = ["+", "-", "×", "="]
INTEGER_PATTERN = re.compile(r"^[0-9]+$")
DIGIT_PATTERN = re.compile(r"^[0-9]$")

# The literal, anchored regex sources the engine must declare. Both patterns
# are relocated to calculator-engine.js by CALC-6, so they are asserted there.
# The ``$`` anchor is load-bearing: without it the empty string would count as a
# valid number, corrupt state would pass ``reduce``'s guard, and
# ``digitsToBigInt("")`` would stop rejecting empty input.
EXPECTED_DIGIT_SOURCE = r"/^[0-9]$/"
EXPECTED_NUMBER_SOURCE = r"/^[0-9]+$/"

BUTTON_PATTERN = re.compile(r"<button\b[^>]*>(.*?)</button>", re.IGNORECASE | re.DOTALL)
CONTROLS_PATTERN = re.compile(
    r'<div[^>]*id="calculator-controls"[^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
OPERATIONS_PATTERN = re.compile(
    r'<div[^>]*id="calculator-operations"[^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)


def _controls_inner(html: str) -> str:
    """Return the markup inside ``#calculator-controls``."""
    match = CONTROLS_PATTERN.search(html)
    assert match is not None, "controls region not found"
    return match.group(1)


def _operations_inner(html: str) -> str:
    """Return the markup inside ``#calculator-operations``."""
    match = OPERATIONS_PATTERN.search(html)
    assert match is not None, "operations region not found"
    return match.group(1)


def _digit_labels(html: str) -> list[str]:
    """Labels of the digit buttons inside ``#calculator-controls``, in order."""
    inner = _controls_inner(html)
    return [m.group(1).strip() for m in BUTTON_PATTERN.finditer(inner)]


def append_digit(current: str, digit: str) -> str:
    """Mirror of ``appendDigit`` in ``app/static/js/calculator-engine.js``."""
    if not re.match(r"^[0-9]$", digit):
        return current
    if not INTEGER_PATTERN.match(current):
        return digit
    return digit if current == "0" else current + digit


# --------------------------------------------------------------------------
# Keypad markup on the rendered page
# --------------------------------------------------------------------------
def test_keypad_renders_ten_digit_buttons(client: TestClient) -> None:
    """R1: exactly ten digit buttons, labelled 0-9, each exactly once."""
    labels = _digit_labels(client.get("/").text)

    assert len(labels) == 10, f"expected 10 digit buttons, found {len(labels)}: {labels}"
    assert sorted(labels) == sorted(str(d) for d in range(10))


def test_keypad_document_order_is_conventional_grid(client: TestClient) -> None:
    """R3: document order is 7 8 9 / 4 5 6 / 1 2 3 / 0."""
    assert _digit_labels(client.get("/").text) == EXPECTED_DIGIT_ORDER


def test_keypad_buttons_are_non_submitting_and_accessible(client: TestClient) -> None:
    """R4: ``type="button"`` with an accessible name for every digit key."""
    inner = _controls_inner(client.get("/").text)
    buttons = re.findall(r"<button\b[^>]*>", inner, re.IGNORECASE)

    assert len(buttons) == 10
    for tag in buttons:
        assert re.search(r'type="button"', tag), f"missing type=button: {tag}"
        assert re.search(r'aria-label="Digit [0-9]"', tag), f"missing aria-label: {tag}"


def test_keypad_buttons_share_one_sizing_class(client: TestClient) -> None:
    """R4: a single shared class governs all ten buttons."""
    inner = _controls_inner(client.get("/").text)
    buttons = re.findall(r"<button\b[^>]*>", inner, re.IGNORECASE)

    classes = {
        match.group(1)
        for tag in buttons
        if (match := re.search(r'class="([^"]+)"', tag)) is not None
    }
    assert len(classes) == 1, f"digit buttons use different classes: {sorted(classes)}"

    keypad_class = classes.pop().strip()
    assert f".{keypad_class} {{" in STYLESHEET, f"{keypad_class} is not styled"


def test_no_stray_buttons_outside_keypad(client: TestClient) -> None:
    """R1: the page holds the ten digit keys plus the operation keys.

    CALC-6 (R1) added a dedicated operations panel and CALC-7/CALC-8 added the
    minus and multiplication keys, so the page total is no longer digit-only; it
    must stay exactly 10 digits + 4 operation keys, and the operation keys must
    live outside
    ``#calculator-controls``.
    """
    html = client.get("/").text
    all_buttons = BUTTON_PATTERN.findall(html)
    keypad_buttons = BUTTON_PATTERN.findall(_controls_inner(html))
    operation_buttons = [
        match.group(1).strip() for match in BUTTON_PATTERN.finditer(_operations_inner(html))
    ]

    assert len(keypad_buttons) == 10, f"keypad holds {len(keypad_buttons)} buttons"
    assert operation_buttons == EXPECTED_OPERATION_ORDER
    assert len(all_buttons) == len(keypad_buttons) + len(operation_buttons) == 14


def test_display_precedes_keypad_and_starts_at_zero(client: TestClient) -> None:
    """R2/R5a: the display is above the keypad and initialises to ``0``."""
    html = client.get("/").text

    display_at = html.index('id="calculator-display"')
    controls_at = html.index('id="calculator-controls"')
    assert display_at < controls_at, "display must appear above the keypad"

    display = re.search(
        r'<output[^>]*id="calculator-display"[^>]*>(.*?)</output>',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    assert display is not None
    assert display.group(1).strip() == "0"


def test_status_copy_does_not_promise_future_tickets(client: TestClient) -> None:
    """R9: the status line is truthful and keeps ``role="status"``."""
    html = client.get("/").text
    status = re.search(
        r'<p[^>]*id="calculator-status"[^>]*>(.*?)</p>',
        html,
        re.IGNORECASE | re.DOTALL,
    )

    assert status is not None, "no #calculator-status element"
    assert 'role="status"' in status.group(0)
    text = re.sub(r"\s+", " ", status.group(1)).strip()
    assert text, "status text is empty"
    assert "upcoming ticket" not in text.lower()


# --------------------------------------------------------------------------
# Keypad layout in the stylesheet
# --------------------------------------------------------------------------
def test_keypad_uses_four_column_grid_with_uniform_gap() -> None:
    """R3/R4: CSS Grid, four columns, one uniform gap for consistent spacing."""
    block = re.search(
        r"\.calculator-controls\s*\{(.*?)\}", STYLESHEET, re.DOTALL | re.IGNORECASE
    )
    assert block is not None, "no .calculator-controls rule in the stylesheet"

    declarations = block.group(1)
    assert re.search(r"display:\s*grid", declarations, re.IGNORECASE)
    assert re.search(r"grid-template-columns:\s*repeat\(\s*4\s*,", declarations), (
        "keypad grid is not four columns"
    )
    assert re.search(r"gap:\s*var\(--space-unit\)", declarations), (
        "keypad does not use a single uniform gap token"
    )


def test_keypad_class_declares_minimum_target_size() -> None:
    """R4/R8: digit keys have a consistent minimum touch target."""
    block = re.search(
        r"\.calculator-key\s*\{(.*?)\}", STYLESHEET, re.DOTALL | re.IGNORECASE
    )
    assert block is not None, "no .calculator-key rule in the stylesheet"

    declarations = block.group(1)
    assert re.search(r"min-height:\s*var\(--key-min-size\)", declarations)
    assert re.search(r"min-width:\s*var\(--key-min-size\)", declarations)
    assert re.search(r"--key-min-size:\s*2\.75rem", STYLESHEET), (
        "minimum key size must be at least 44px (2.75rem)"
    )


def test_keypad_has_narrow_viewport_rule() -> None:
    """R8: a narrow-viewport media query adapts the keypad."""
    media_blocks = re.findall(
        r"@media[^{]*max-width:\s*22rem[^{]*\{(.*?)\n\}", STYLESHEET, re.DOTALL
    )
    assert media_blocks, "no narrow-viewport media query"
    assert ".calculator-controls" in "".join(media_blocks)


def test_no_controls_placeholder_remains() -> None:
    """R10: the "Controls coming soon" empty-state styling is gone."""
    assert ":empty" not in STYLESHEET
    assert "Controls coming soon" not in STYLESHEET


# --------------------------------------------------------------------------
# Digit-entry logic in app.js (static analysis; no JS runtime available)
# --------------------------------------------------------------------------
def test_script_defines_digit_append_function_and_initial_value(
    client: TestClient,
) -> None:
    """R5: the append rule, the "0" seed and display rendering exist in app.js."""
    js = client.get("/static/js/app.js").text

    assert re.search(r"function\s+appendDigit\s*\(", ENGINE)
    assert re.search(r'INITIAL_DISPLAY\s*=\s*"0"', js)
    assert "textContent" in js, "app.js never updates the display text"


def test_engine_declares_anchored_digit_and_number_patterns() -> None:
    """R5d/R2/R5.3: the engine declares fully anchored digit/number patterns.

    CALC-6 relocated both patterns into ``calculator-engine.js``. Both are
    asserted literally (escaped ``$`` included) because the trailing anchor is
    what makes the ``reduce`` corrupt-state guard and ``digitsToBigInt`` reject
    the empty string; an unanchored pattern would silently accept ``""``.
    """
    assert re.search(
        r"DIGIT_PATTERN\s*=\s*" + re.escape(EXPECTED_DIGIT_SOURCE), ENGINE
    ), "DIGIT_PATTERN is not the anchored single-digit pattern"
    assert re.search(
        r"NUMBER_PATTERN\s*=\s*" + re.escape(EXPECTED_NUMBER_SOURCE), ENGINE
    ), "NUMBER_PATTERN is not the anchored multi-digit pattern"


def test_leading_zero_replacement_and_digit_accumulation_branch() -> None:
    """R5d/R5e: a lone "0" is replaced and digits accumulate."""
    assert re.search(r'current\s*===\s*"0"\s*\?', ENGINE), (
        "leading-zero replacement branch not found"
    )
    assert re.search(r"current\s*\+\s*digit", ENGINE), "digit accumulation not found"


def test_script_wires_clicks_on_controls_to_display(client: TestClient) -> None:
    """R5b/R5c: a click listener on the keypad updates the display."""
    js = client.get("/static/js/app.js").text

    assert re.search(r'controls\.addEventListener\(\s*"click"', js), (
        "no click listener bound to the keypad"
    )
    assert "bindKeypad(" in js, "keypad binding helper missing"
    assert re.search(r"bindKeypad\(\s*elements\.controls\s*,\s*elements\s*\)", js), (
        "keypad is not bound to the keypad container and the shell elements"
    )
    assert "[data-digit]" in js, "app.js does not select digit keys"


def test_script_keeps_integer_only_arithmetic() -> None:
    """R5e: integers only — no float parsing/formatting of display values."""
    for forbidden in ("parseFloat", "toFixed", "parseInt", "Number("):
        assert forbidden not in SCRIPT, f"non-integer numeric handling: {forbidden}"
        assert forbidden not in ENGINE, f"non-integer numeric handling: {forbidden}"

    # No numeric literal containing a decimal point anywhere in the script.
    assert not re.search(r"\b\d+\.\d+\b", SCRIPT), "decimal numeric literal in app.js"
    assert not re.search(r"\b\d+\.\d+\b", ENGINE), "decimal numeric literal in engine"


# --------------------------------------------------------------------------
# Mirrored logic — the specification's digit table
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("current", "digit", "expected"),
    [
        ("0", "5", "5"),  # initial 0 is replaced
        ("0", "0", "0"),  # initial 0 pressing 0 stays 0
        ("5", "3", "53"),  # consecutive digits accumulate
        ("53", "1", "531"),
        ("1", "0", "10"),  # internal zero is kept
        ("105", "7", "1057"),  # internal zeros are never stripped
        ("0", "7", "7"),
        ("9", "9", "99"),
    ],
)
def test_append_digit_specification_table(
    current: str, digit: str, expected: str
) -> None:
    """R5 table from the technical specification (AC8)."""
    assert append_digit(current, digit) == expected


@pytest.mark.parametrize(("current", "digit"), [("0", "5"), ("53", "1"), ("105", "7")])
def test_append_digit_result_is_always_an_integer(current: str, digit: str) -> None:
    """R5e: the display always holds ``^[0-9]+$`` (no separators, signs, decimals)."""
    result = append_digit(current, digit)

    assert INTEGER_PATTERN.match(result), f"non-integer display value: {result!r}"


@pytest.mark.parametrize("bad_digit", ["", "a", "12", ".", "-", " 5"])
def test_append_digit_ignores_invalid_digit(bad_digit: str) -> None:
    """Robustness: an invalid digit leaves the display unchanged."""
    assert append_digit("42", bad_digit) == "42"


@pytest.mark.parametrize("bad_current", ["", "1.5", "-3", "1,000", "abc"])
def test_append_digit_recovers_from_invalid_current(bad_current: str) -> None:
    """Robustness: a non-integer current value restarts from the pressed digit."""
    assert append_digit(bad_current, "8") == "8"
