/**
 * Calculator — frontend entry point.
 *
 * Bootstraps the single-page application shell, holds the calculation state and
 * projects it into the DOM. All arithmetic and state transitions live in
 * static/js/calculator-engine.js (`window.CalculatorEngine`); this file only
 * wires keys to actions and writes the resulting state to the display.
 */
(function () {
  "use strict";

  var engine = window.CalculatorEngine;

  /** Stable element ids shared with templates/index.html and future modules. */
  var SELECTORS = {
    window: "#calculator",
    display: "#calculator-display",
    controls: "#calculator-controls",
    operations: "#calculator-operations",
    status: "#calculator-status"
  };

  /** Keys are found by attribute so no extra element ids are required. */
  var DIGIT_KEY_SELECTOR = "[data-digit]";
  var OPERATION_KEY_SELECTOR = "[data-operation]";
  var EQUALS_KEY_SELECTOR = "[data-action]";

  /** The display value used before the user has entered anything. */
  var INITIAL_DISPLAY = "0";


  /** The status line shown while the user is entering a value. */
  var IDLE_STATUS = "Enter digits, then use the operations keys to calculate.";

  /** The status line shown once an operator arms the second operand. */
  var AWAITING_OPERAND_STATUS = "Enter the second number, then press =.";

  /** The operator symbols echoed back in the status line, by operation name. */
  var OPERATION_SYMBOLS = {
    add: "+",
    subtract: "-",
    multiply: "×"
  };

  /** Mirror of `CalculatorEngine.appendDigit` (kept in sync by the tests). */
  var appendDigit = engine.appendDigit;

  /**
   * Collect the app shell elements.
   *
   * @returns {{window: HTMLElement|null, display: HTMLElement|null,
   *   controls: HTMLElement|null, operations: HTMLElement|null,
   *   status: HTMLElement|null}} The shell elements (null when absent).
   */
  function getElements() {
    return {
      window: document.querySelector(SELECTORS.window),
      display: document.querySelector(SELECTORS.display),
      controls: document.querySelector(SELECTORS.controls),
      operations: document.querySelector(SELECTORS.operations),
      status: document.querySelector(SELECTORS.status)
    };
  }

  /**
   * Render a value into the display element.
   *
   * @param {HTMLElement|null} display Display element to update.
   * @param {string} value Text to show.
   */
  function renderDisplay(display, value) {
    if (display) {
      display.textContent = value;
    }
  }

  /**
   * Render the status line. The display always carries the authoritative value;
   * the status line is a short human-readable echo of the last action.
   *
   * @param {HTMLElement|null} status Status element to update.
   * @param {string} text Message to show.
   */
  function renderStatus(status, text) {
    if (status) {
      status.textContent = text;
    }
  }

  /**
   * The symbol shown in the status echo for an operation name.
   *
   * Falls back to the addition symbol for an unknown/missing operation so the
   * echo is always a readable expression.
   *
   * @param {string|null|undefined} operation Pending operation name.
   * @returns {string} The operator symbol, e.g. `+` or `×`.
   */
  function operationSymbol(operation) {
    if (OPERATION_SYMBOLS[operation]) {
      return OPERATION_SYMBOLS[operation];
    }

    return OPERATION_SYMBOLS[engine.ADDITION];
  }

  /**
   * Describe the calculation an equals press completed.
   *
   * Only the operands the user actually entered are echoed: pressing `=` right
   * after an operator (`5 + =`) leaves `awaitingOperand` set, and echoing the
   * first operand twice would read as a wrong sum (`5 + 5 = 5`). In that case a
   * single-operand echo (`5 = 5`) is shown instead. The operator is echoed with
   * the symbol of the operation that was actually pending, so a subtraction
   * reads `10 - 3 = 7`.
   *
   * The single-operand echo is only meaningful while `firstOperand` still holds
   * a value: a state that is awaiting an operand without one (for example after
   * a completed calculation cleared `firstOperand`) must never echo the literal
   * text `null` into `#calculator-status`. Such a state falls back to the idle
   * prompt, so the status line stays valid user-visible copy.
   *
   * The operator symbol comes from the pending operation captured before the
   * equals press, so a multiplication result reads `12 × 3 = 36`.
   *
   * @param {object} before State captured before the equals press.
   * @returns {string} Human-readable echo, e.g. `125 + 75 = 200`.
   */
  function describeResult(before) {
    if (!before || !before.pendingOperation) {
      return IDLE_STATUS;
    }

    if (typeof before.firstOperand !== "string" || before.firstOperand === "") {
      return IDLE_STATUS;
    }

    if (before.awaitingOperand) {
      return before.firstOperand + " = " + before.firstOperand;
    }

    return (
      before.firstOperand +
      " " +
      operationSymbol(before.pendingOperation) +
      " " +
      before.currentEntry +
      " = " +
      before.result
    );
  }

  /**
   * Create the calculation state holder.
   *
   * State is module-scoped and is the only source of truth for the display; the
   * DOM is a projection of it (never read back into the logic).
   *
   * @returns {{get: function(): object, set: function(object): void}} Holder.
   */
  function createStateHolder() {
    var current = engine.createInitialState();

    return {
      get: function () {
        return current;
      },
      set: function (next) {
        current = next;
      }
    };
  }

  var calculatorState = createStateHolder();

  /**
   * Apply one action and re-render when the state changed.
   *
   * `reduce` returns the same object for no-op and invalid actions, so the
   * display is left untouched in those cases.
   *
   * @param {object} elements App shell elements.
   * @param {{type: string, digit: (string|undefined),
   *   operation: (string|undefined)}} input Action to apply.
   * @returns {object} The resulting state.
   */
  function applyAction(elements, input) {
    var previous = calculatorState.get();
    var next = engine.reduce(previous, input);

    if (next === previous) {
      return previous;
    }

    calculatorState.set(next);
    renderDisplay(elements.display, next.currentEntry);

    return next;
  }

  /**
   * Handle a click on a digit key.
   *
   * @param {Event} event Click event from a keypad button.
   * @param {object} elements App shell elements.
   */
  function onKeypadClick(event, elements) {
    var key = event.target.closest(DIGIT_KEY_SELECTOR);

    if (!key) {
      return;
    }

    applyAction(elements, { type: "digit", digit: key.dataset.digit });
    renderStatus(elements.status, IDLE_STATUS);
  }

  /**
   * Handle a click on an operator or equals key.
   *
   * @param {Event} event Click event from an operations-panel button.
   * @param {object} elements App shell elements.
   */
  function onOperationsClick(event, elements) {
    var equalsKey = event.target.closest(EQUALS_KEY_SELECTOR);
    var operationKey = equalsKey ? null : event.target.closest(OPERATION_KEY_SELECTOR);
    var before = calculatorState.get();
    var after;

    if (operationKey) {
      applyAction(elements, {
        type: "operation",
        operation: operationKey.dataset.operation
      });
      renderStatus(elements.status, AWAITING_OPERAND_STATUS);
      return;
    }

    if (!equalsKey) {
      return;
    }

    after = applyAction(elements, { type: "equals" });

    if (after.hasResult && before.pendingOperation) {
      renderStatus(
        elements.status,
        describeResult({
          firstOperand: before.firstOperand,
          currentEntry: before.awaitingOperand
            ? before.firstOperand
            : before.currentEntry,
          awaitingOperand: before.awaitingOperand,
          pendingOperation: before.pendingOperation,
          result: after.currentEntry
        })
      );
    }
  }

  /**
   * Attach the digit-entry behaviour to the keypad.
   *
   * @param {HTMLElement|null} controls Keypad container.
   * @param {object} elements App shell elements.
   */
  function bindKeypad(controls, elements) {
    if (!controls) {
      return;
    }

    // Delegated so keystrokes work for every `[data-digit]` button at once.
    controls.addEventListener("click", function (event) {
      onKeypadClick(event, elements);
    });
  }

  /**
   * Attach the operator/equals behaviour to the operations panel.
   *
   * @param {HTMLElement|null} operations Operations panel container.
   * @param {object} elements App shell elements.
   */
  function bindOperations(operations, elements) {
    if (!operations) {
      return;
    }

    operations.addEventListener("click", function (event) {
      onOperationsClick(event, elements);
    });
  }

  /**
   * Initialise the app shell, the numeric keypad and the operations panel.
   * Safe to call before or after DOM parsing.
   */
  function init() {
    var elements = getElements();

    if (!elements.window) {
      return;
    }

    calculatorState.set(engine.createInitialState());
    renderDisplay(elements.display, INITIAL_DISPLAY);
    renderStatus(elements.status, IDLE_STATUS);
    bindKeypad(elements.controls, elements);
    bindOperations(elements.operations, elements);

    elements.window.dataset.ready = "true";
    elements.window.dispatchEvent(
      new CustomEvent("calculator:ready", {
        bubbles: true,
        detail: { elements: elements }
      })
    );
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
