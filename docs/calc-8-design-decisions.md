# CALC-8 — Design decision record: multiplication (`×`)

Canonical location: `docs/calc-8-design-decisions.md`. This is the only copy of
the record; it is cited by that path from
`tests/test_multiplication_engine_execution.py` and
`tests/test_calc8_exploratory_edge_cases.py`.

Scope: the `×` multiplication operation added to the calculator by CALC-8.
This record is the single agreed source for two questions the ticket leaves
undefined; the shipped code and the tests in `tests/test_multiplication_operation.py`
encode exactly these decisions.

## Context

* The engine (`app/static/js/calculator-engine.js`) carries operands as plain
  decimal digit strings (`NUMBER_PATTERN = /^[0-9]+$/`) and computes with
  `BigInt`. There is no sign, no decimal point and no `.` key in the keypad
  (`app/templates/index.html`).
* CALC-5/6 guard tests pin that design:
  `tests/test_numeric_keypad.py::test_script_keeps_integer_only_arithmetic`
  forbids `parseFloat`, `toFixed`, `parseInt`, `Number(` and decimal numeric
  literals in either script, and
  `test_numeric_keypad.py::test_append_digit_result_is_always_an_integer`
  requires every display value to match `^[0-9]+$`.
* CALC-8's acceptance criteria ask that "the operation works with both integer
  and decimal numbers" — a requirement the current numeric model cannot satisfy
  without breaking the guards above.
* CALC-8 introduces a second operator next to `+`, so chained input such as
  `5 + 3 × 2 =` needs a defined precedence rule.

## Decision 1 — numbering model: integer-only, decimal entry out of scope

**Decision.** CALC-8 implements multiplication on the existing integer-only
numeric model and does not add decimal entry. Multiplication is exact for
arbitrarily large integers (BigInt), like addition.

**Why.** Adding decimal operands would require extensions across the parser
(`NUMBER_PATTERN`), the helpers (`appendDigit`, `digitsToBigInt`), a new `.` key
in the template/UI, plus a rewrite of the guard tests that forbid float helpers
and decimal literals. Those guard tests are the repository's declared numeric
model; rewriting them inside a feature ticket would silently narrow a prior
ticket's accepted design.

**What the decimal criterion means in practice.**
* A `.` cannot be entered: the keypad has ten digit keys and no decimal key.
  `tests/test_multiplication_operation.py::test_decimal_operands_follow_the_existing_integer_only_convention`
  asserts `'"."' not in TEMPLATE` and that no `data-` attribute carries a dot.
* A corrupt non-integer entry (e.g. `currentEntry = "1.5"`) is refused by
  `reduce`'s `NUMBER_PATTERN` guard rather than multiplied; the state is
  returned unchanged.
* Whole-number products of decimal quantities still work as integer math:
  `125 × 75 = 9375` stands for `1.25 × 0.75` scaled by 10^4.

**Consequence for follow-up work.** True decimal support is a separate ticket
that changes the numeric model coherently (parser, helpers, UI key, guard
tests). CALC-8 does not take that scope.

## Decision 2 — chained operations: left-to-right immediate execution

**Decision.** Mixed chained input evaluates **left to right**, applying the
*pending* operator when the next operator is pressed and then arming the newly
pressed operator — the Windows Calculator "immediate execution" model. There is
no operator-precedence (BODMAS) reordering.

**Worked examples (asserted by tests):**
* `5 + 3 × 2 = 16` — `+` is applied when `×` is pressed (5 + 3 = 8), then 8 × 2 = 16.
  (`test_mixed_chain_evaluates_left_to_right`)
* `5 × 3 + 2 = 17` — `×` is applied when `+` is pressed (5 × 3 = 15), then 15 + 2 = 17.
  (same test)
* `5 × 3 × 2 = 30` — chained multiplication accumulates left to right.
  (`test_chained_multiplication_accumulates_left_to_right`)
* `3 × 4 = × 5 = 60`, `3 × 4 = + 5 = 17` — an operator pressed straight after `=`
  continues from the displayed result. (`test_result_can_be_used_as_the_first_operand_of_the_next_operation`)

**Implementation point.** `applyOperation` in `calculator-engine.js` dispatches
through `calculate(operation, left, right)`, so the pending operator (not a
hard-coded `+`) is applied. `evaluatePending` likewise dispatches on
`state.pendingOperation`. `app.js`'s `describeResult` reads
`before.pendingOperation` so the status echo uses `×` for a multiplication
(`12 × 3 = 36`), not a hard-coded `+`.

## Tests that encode these decisions

| Decision | Tests |
|---|---|
| Integer-only model kept | `test_numeric_keypad.py::test_script_keeps_integer_only_arithmetic`, `::test_append_digit_result_is_always_an_integer`, `test_multiplication_operation.py::test_engine_stays_integer_only_and_ui_free`, `::test_decimal_operands_follow_the_existing_integer_only_convention` |
| Left-to-right precedence | `test_multiplication_operation.py::test_mixed_chain_evaluates_left_to_right`, `::test_chained_multiplication_accumulates_left_to_right`, `::test_result_can_be_used_as_the_first_operand_of_the_next_operation` |
| Operator echo | `test_multiplication_operation.py::test_app_js_echoes_the_pending_operator_symbol` |

## Exact-count assertions updated for the third operator key

Adding `×` between `+` and `=` changed these exact counts; each is updated with
a comment naming CALC-8, and no assertion was deleted or weakened:

* `tests/test_numeric_keypad.py` — `EXPECTED_OPERATION_ORDER = ["+", "×", "="]`,
  button total `== 13` (10 digits + 3 operation keys).
* `tests/test_addition_operation.py` — `EXPECTED_OPERATION_ORDER = ["+", "×", "="]`,
  `len(tags) == 3`, `data-operation="multiply"` assertion on the middle tag.
* `tests/test_addition_ui_wiring.py` — key mapping set is
  `{0..9} | {"+", "×", "="}`, with `mapping["×"] == "operation:multiply"`.
