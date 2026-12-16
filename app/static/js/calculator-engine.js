/**
 * Calculator — arithmetic engine.
 *
 * Pure calculation state and arithmetic for the frontend. Nothing in this file
 * touches the DOM, so the behaviour can be unit-tested (and mirrored) without a
 * browser. Values are carried as plain decimal digit strings and calculated
 * with BigInt, which keeps large integer operands exact (no IEEE-754 rounding).
 * A subtraction result may be negative, so result text can carry a leading
 * "-" sign; operands are always entered as unsigned digits.
 */
(function (global) {
  "use strict";

  /** Arithmetic operations the panel can select. */
  var ADDITION = "add";
  var SUBTRACTION = "subtract";
  var MULTIPLICATION = "multiply";

  // Both patterns are fully anchored: the trailing `$` is what rejects the
  // empty string, so corrupt state is refused by `reduce` and `digitsToBigInt`
  // never treats "" as a number. `tests/test_numeric_keypad.py` pins the anchors.
  var DIGIT_PATTERN = /^[0-9]$/;
  var NUMBER_PATTERN = /^[0-9]+$/;
  // A signed value is what the state may hold: a subtraction can legitimately
  // produce "-7" (open question O1 of CALC-7), and that result has to be able
  // to start the next calculation, so `reduce` accepts a value as either
  // unsigned digits or a signed integer. Entered operands still have to match
  // `NUMBER_PATTERN`: `appendDigit` replaces a signed value with the digit
  // instead of extending it, so no "-72" can ever be typed.
  var SIGNED_PATTERN = /^-?[0-9]+$/;
  var ZERO = BigInt(0);
  var TEN = BigInt(10);

  /**
   * Convert decimal text to an exact integer.
   *
   * @param {string} text Candidate value text (optionally negative).
   * @returns {BigInt} The value, or 0 when the text is not a valid integer.
   */
  function digitsToBigInt(text) {
    if (typeof text !== "string" || !SIGNED_PATTERN.test(text)) {
      return ZERO;
    }

    var negative = text.charAt(0) === "-";
    var start = negative ? 1 : 0;
    var value = ZERO;
    for (var index = start; index < text.length; index += 1) {
      value = value * TEN + BigInt(text.charCodeAt(index) - 48);
    }

    return negative ? -value : value;
  }

  /**
   * Sum two decimal digit strings.
   *
   * @param {string} left Left operand text.
   * @param {string} right Right operand text.
   * @returns {string} The exact sum as decimal digits.
   */
  function sumStrings(left, right) {
    return String(digitsToBigInt(left) + digitsToBigInt(right));
  }

  /**
   * Subtract one decimal digit string from another.
   *
   * @param {string} left Minuend text.
   * @param {string} right Subtrahend text.
   * @returns {string} The exact difference, with a leading "-" when negative.
   */
  function differenceStrings(left, right) {
    return String(digitsToBigInt(left) - digitsToBigInt(right));
  }

  /**
   * Multiply two decimal digit strings.
   *
   * @param {string} left Left operand text.
   * @param {string} right Right operand text.
   * @returns {string} The exact product as decimal digits.
   */
  function multiplyStrings(left, right) {
    return String(digitsToBigInt(left) * digitsToBigInt(right));
  }

  /**
   * Apply one arithmetic operation to two operand texts.
   *
   * Unknown operation names fall back to addition, the first operation the
   * calculator supported, so a corrupt `pendingOperation` never throws.
   *
   * @param {string} operation Operation name ("add", "subtract" or "multiply").
   * @param {string} left Left operand text.
   * @param {string} right Right operand text.
   * @returns {string} The exact result as decimal digits.
   */
  function calculate(operation, left, right) {
    if (operation === SUBTRACTION) {
      return differenceStrings(left, right);
    }

    if (operation === MULTIPLICATION) {
      return multiplyStrings(left, right);
    }

    return sumStrings(left, right);
  }

  /**
   * The state the calculator starts in.
   *
   * @returns {{firstOperand: (string|null), currentEntry: string,
   *   pendingOperation: (string|null), awaitingOperand: boolean,
   *   hasResult: boolean}} A fresh state object.
   */
  function createInitialState() {
    return {
      firstOperand: null,
      currentEntry: "0",
      pendingOperation: null,
      awaitingOperand: false,
      hasResult: false
    };
  }

  /**
   * Compute the display value that follows a digit press.
   *
   * Rules:
   * - the display starts at "0";
   * - a digit press appends to the current value ("1" then "2" gives "12");
   * - a digit press replaces a lone leading "0" ("0" then "7" gives "7", while
   *   "0" then "0" stays "0") — internal zeros are kept ("105" stays "105");
   * - a digit press replaces a signed result ("-7" then "2" gives "2") because
   *   a fresh operand is always unsigned.
   *
   * @param {string} current Current display text.
   * @param {string} digit Digit character pressed ("0"-"9").
   * @returns {string} The next display text, or the unchanged current value
   *   when either argument is not a valid digit/number string.
   */
  function appendDigit(current, digit) {
    if (typeof digit !== "string" || !DIGIT_PATTERN.test(digit)) {
      return current;
    }

    if (typeof current !== "string" || !NUMBER_PATTERN.test(current)) {
      return digit;
    }

    return current === "0" ? digit : current + digit;
  }

  /**
   * Apply one digit press.
   *
   * The first digit after an operator (or after a result) replaces the display;
   * otherwise the digit appends to the number being entered.
   *
   * @param {object} state Current state.
   * @param {string} digit Digit character ("0"-"9").
   * @returns {object} The next state.
   */
  function applyDigit(state, digit) {
    if (state.awaitingOperand || state.hasResult) {
      return {
        firstOperand: state.firstOperand,
        currentEntry: digit,
        pendingOperation: state.pendingOperation,
        awaitingOperand: false,
        hasResult: false
      };
    }

    return {
      firstOperand: state.firstOperand,
      currentEntry: appendDigit(state.currentEntry, digit),
      pendingOperation: state.pendingOperation,
      awaitingOperand: false,
      hasResult: false
    };
  }

  /**
   * Apply one operator press.
   *
   * When an operator is already pending the calculation is accumulated
   * left-to-right with that *pending* operator, then the newly pressed
   * operator takes over for the next operand: `5 + 3 + 2 = 10`,
   * `5 + 3 - 2 = 6` and `5 + 3 × 2 = 16` (the pending operation is applied
   * when the next operator is pressed, matching the Windows Calculator's
   * immediate-execution model).
   *
   * @param {object} state Current state.
   * @param {string} operation Operation name pressed ("add", "subtract" or "multiply").
   * @returns {object} The next state.
   */
  function applyOperation(state, operation) {
    if (state.pendingOperation) {
      // Equals straight after an operator left no second operand (5 + - 3):
      // the first operand is carried over unchanged instead of being combined
      // with itself.
      var accumulated = state.awaitingOperand
        ? state.firstOperand
        : calculate(state.pendingOperation, state.firstOperand, state.currentEntry);

      return {
        firstOperand: accumulated,
        currentEntry: accumulated,
        pendingOperation: operation,
        awaitingOperand: true,
        hasResult: false
      };
    }

    return {
      firstOperand: state.currentEntry,
      currentEntry: state.currentEntry,
      pendingOperation: operation,
      awaitingOperand: true,
      hasResult: false
    };
  }

  /**
   * Compute the result shown by an equals press.
   *
   * @param {object} state State with a pending operation and a first operand.
   * @returns {string} The result text.
   */
  function evaluatePending(state) {
    // Equals straight after an operator (5 + =, 5 - =) completes a no-op: the
    // entered operand is the result, matching the Windows Calculator and spec O2.
    if (state.awaitingOperand) {
      return state.firstOperand;
    }

    return calculate(
      state.pendingOperation,
      state.firstOperand,
      state.currentEntry
    );
  }

  /**
   * Apply an equals press.
   *
   * With no pending operation the state is returned unchanged, so the display is
   * untouched and no unexpected result appears.
   *
   * @param {object} state Current state.
   * @returns {object} The next state.
   */
  function applyEquals(state) {
    if (!state.pendingOperation) {
      return state;
    }

    return {
      firstOperand: null,
      currentEntry: evaluatePending(state),
      pendingOperation: null,
      awaitingOperand: false,
      hasResult: true
    };
  }

  /**
   * Apply one UI action, returning the next state without mutating the input.
   *
   * Malformed input (unknown type, missing/invalid digit, unknown operation,
   * corrupt state) never throws and leaves the state unchanged.
   *
   * @param {object} state Current state.
   * @param {{type: string, digit: (string|undefined),
   *   operation: (string|undefined)}} input Action to apply.
   * @returns {object} The next state (the same object when input is invalid).
   */
  function reduce(state, input) {
    if (!state || typeof state !== "object") {
      return state;
    }

    if (!input || typeof input !== "object") {
      return state;
    }

    if (
      typeof state.currentEntry !== "string" ||
      !SIGNED_PATTERN.test(state.currentEntry)
    ) {
      return state;
    }

    if (input.type === "digit") {
      if (typeof input.digit !== "string" || !DIGIT_PATTERN.test(input.digit)) {
        return state;
      }
      return applyDigit(state, input.digit);
    }

    if (
      input.type === "operation" &&
      (input.operation === ADDITION ||
        input.operation === SUBTRACTION ||
        input.operation === MULTIPLICATION)
    ) {
      return applyOperation(state, input.operation);
    }

    if (input.type === "equals") {
      return applyEquals(state);
    }

    return state;
  }

  global.CalculatorEngine = {
    ADDITION: ADDITION,
    SUBTRACTION: SUBTRACTION,
    MULTIPLICATION: MULTIPLICATION,
    appendDigit: appendDigit,
    digitsToBigInt: digitsToBigInt,
    sumStrings: sumStrings,
    differenceStrings: differenceStrings,
    multiplyStrings: multiplyStrings,
    createInitialState: createInitialState,
    reduce: reduce
  };
})(typeof window === "undefined" ? this : window);
