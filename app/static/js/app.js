/**
 * Calculator — frontend entry point.
 *
 * Bootstraps the single-page application shell only. Calculator arithmetic and
 * control behaviour are intentionally out of scope for this ticket; later
 * tickets attach their modules to the elements exposed here.
 */
(function () {
  "use strict";

  /** Stable element ids shared with templates/index.html and future modules. */
  var SELECTORS = {
    window: "#calculator",
    display: "#calculator-display",
    controls: "#calculator-controls"
  };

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
   * Initialise the app shell. Safe to call before or after DOM parsing.
   */
  function init() {
    var elements = getElements();

    if (!elements.window) {
      return;
    }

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
