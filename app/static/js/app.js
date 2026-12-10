/**
 * Calculator — frontend entry point.
 *
 * Bootstraps the single-page application shell and wires the numeric keypad to
 * the display. Only integer digit entry is implemented in this ticket; the
 * arithmetic operations arrive with later tickets.
 */
(function () {
  "use strict";

  /** Stable element ids shared with templates/index.html and future modules. */
  var SELECTORS = {
    window: "#calculator",
    display: "#calculator-display",
    controls: "#calculator-controls"
  };

  /** Digit keys are found by attribute so no extra element ids are required. */
  var DIGIT_KEY_SELECTOR = "[data-digit]";

  /** The display value used before the user has entered anything. */
  var INITIAL_DISPLAY = "0";

  var DIGIT_PATTERN = /^[0-9]$/;
  var NUMBER_PATTERN = /^[0-9]+$/;

  /**
   * Collect the app shell elements.
   *
   * @returns {{window: HTMLElement|null, display: HTMLElement|null, controls: HTMLElement|null}}
   */
  function getElements() {
    return {
      window: document.querySelector(SELECTORS.window),
      display: document.querySelector(SELECTORS.display),
      controls: document.querySelector(SELECTORS.controls)
    };
  }

  /**
   * Compute the display value that follows a digit press.
   *
   * Rules (spec R5):
   * - the display starts at "0";
   * - a digit press appends to the current value ("1" then "2" gives "12");
   * - a digit press replaces a lone leading "0" ("0" then "7" gives "7", while
   *   "0" then "0" stays "0") — internal zeros are kept ("105" stays "105");
   * - values are integers only, so the result always matches /^[0-9]+$/.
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
   * Handle a click on a keypad button, forwarding digits to the display.
   *
   * @param {Event} event Click event from a keypad button.
   * @param {HTMLElement|null} display Display element to update.
   */
  function onKeypadClick(event, display) {
    var key = event.target.closest(DIGIT_KEY_SELECTOR);

    if (!key || !display) {
      return;
    }

    renderDisplay(display, appendDigit(display.textContent.trim(), key.dataset.digit));
  }

  /**
   * Attach the digit-entry behaviour to the keypad.
   *
   * @param {HTMLElement|null} controls Keypad container.
   * @param {HTMLElement|null} display Display element to update.
   */
  function bindKeypad(controls, display) {
    if (!controls || !display) {
      return;
    }

    // Delegated so keystrokes work for every `[data-digit]` button at once.
    controls.addEventListener("click", function (event) {
      onKeypadClick(event, display);
    });
  }

  /**
   * Initialise the app shell and the numeric keypad. Safe to call before or
   * after DOM parsing.
   */
  function init() {
    var elements = getElements();

    if (!elements.window) {
      return;
    }

    renderDisplay(elements.display, INITIAL_DISPLAY);
    bindKeypad(elements.controls, elements.display);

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
