/**
 * Minimal DOM harness used by `tests/test_subtraction_dom_wiring.py`.
 *
 * It is test-only scaffolding: a fake `document`/`window` just large enough to
 * let the shipped `app.js` bootstrap and to let a test dispatch synthetic click
 * events on the real `<button>` elements parsed from the served page.
 *
 * Supported selectors: `#id`, `tag`, `[attr]`, `[attr="value"]` and a
 * space-separated descendant chain of those. Anything richer is not needed by
 * the calculator wiring and is intentionally unsupported.
 *
 * The harness does not reimplement any calculator logic. Every state transition
 * and every arithmetic result comes from the shipped scripts
 * (`calculator-engine.js`, then `app.js`).
 */
(function () {
  "use strict";

  /** A minimal element with the accessors the shipped code relies on. */
  function createElement(tagName, attributes) {
    var element = {
      tagName: String(tagName || "").toUpperCase(),
      attributes: Object.assign({}, attributes || {}),
      dataset: {},
      className: "",
      textContent: "",
      listeners: {},
      parentNode: null,
      children: [],
      addEventListener: function (type, handler) {
        (this.listeners[type] = this.listeners[type] || []).push(handler);
      },
      dispatchEvent: function (event) {
        var handlers = this.listeners[event.type] || [];
        handlers.forEach(function (handler) {
          handler(event);
        });
        return true;
      },
      getAttribute: function (name) {
        return Object.prototype.hasOwnProperty.call(this.attributes, name)
          ? this.attributes[name]
          : null;
      },
      setAttribute: function (name, value) {
        this.attributes[name] = String(value);
      },
      /** Ancestor-or-self resolution of a single compound selector. */
      closest: function (selector) {
        var node = this;
        while (node) {
          if (matchesCompound(node, selector.trim())) {
            return node;
          }
          node = node.parentNode;
        }
        return null;
      },
      /** Descendant lookup for a space-separated selector chain. */
      querySelector: function (selector) {
        var parts = selector.trim().split(/\s+/);
        if (parts.length > 1) {
          var scopes = this.querySelectorAll(parts[0]);
          for (var index = 0; index < scopes.length; index += 1) {
            var found = scopes[index].querySelector(parts.slice(1).join(" "));
            if (found) {
              return found;
            }
          }
          return null;
        }
        return this.querySelectorAll(selector)[0] || null;
      },
      /** All descendants matching one compound selector. */
      querySelectorAll: function (selector) {
        var results = [];
        var stack = this.children.slice();
        while (stack.length) {
          var node = stack.shift();
          if (matchesCompound(node, selector.trim())) {
            results.push(node);
          }
          stack = stack.concat(node.children);
        }
        return results;
      }
    };

    // `data-*` attributes are projected into `dataset` the way the DOM does.
    Object.keys(element.attributes).forEach(function (name) {
      if (name.indexOf("data-") === 0) {
        var key = name
          .slice("data-".length)
          .replace(/-([a-z])/g, function (_, letter) {
            return letter.toUpperCase();
          });
        element.dataset[key] = element.attributes[name];
      }
    });

    element.className = element.attributes.class || "";
    return element;
  }

  /**
   * Match one compound selector: `#id`, `tag`, `[attr]` or `[attr="value"]`.
   * A tag name is optional, so `[data-digit="7"]` works without one.
   */
  function matchesCompound(node, selector) {
    var parts = selector.match(/(#[-\w]+)|(\.[-\w]+)|(\[[^\]]+\])|([a-zA-Z][-\w]*)/g);
    if (!parts) {
      return false;
    }
    return parts.every(function (part) {
      if (part.charAt(0) === "#") {
        return node.getAttribute("id") === part.slice(1);
      }
      if (part.charAt(0) === ".") {
        return node.className.split(/\s+/).indexOf(part.slice(1)) !== -1;
      }
      if (part.charAt(0) === "[") {
        var inner = part.slice(1, -1);
        var equals = inner.indexOf("=");
        if (equals === -1) {
          return node.getAttribute(inner.trim()) !== null;
        }
        var name = inner.slice(0, equals).trim();
        var value = inner.slice(equals + 1).trim();
        if (
          (value.charAt(0) === '"' && value.charAt(value.length - 1) === '"') ||
          (value.charAt(0) === "'" && value.charAt(value.length - 1) === "'")
        ) {
          value = value.slice(1, -1);
        }
        return node.getAttribute(name) === value;
      }
      return node.tagName === part.toUpperCase();
    });
  }

  /**
   * Parse a small subset of HTML into the element tree the tests need:
   * elements, attributes, text. Good enough for the calculator template.
   */
  function parse(html) {
    var root = createElement("#fragment", {});
    var stack = [root];
    var pattern = /<(\/?)([a-zA-Z][a-zA-Z0-9]*)((?:\s+[^<>]*?)?)(\/?)>|([^<]+)/g;
    var match;

    while ((match = pattern.exec(html)) !== null) {
      var current = stack[stack.length - 1];

      if (match[5] !== undefined) {
        current.textContent += match[5];
        continue;
      }

      var tag = match[2].toLowerCase();
      if (match[1] === "/") {
        // Closing tag: pop back to the matching open element.
        while (
          stack.length > 1 &&
          stack[stack.length - 1].tagName !== tag.toUpperCase()
        ) {
          stack.pop();
        }
        if (stack.length > 1) {
          stack.pop();
        }
        continue;
      }

      var attributes = {};
      var attributePattern = /([^\s=/]+)(?:\s*=\s*"([^"]*)")?/g;
      var attributeMatch;
      while ((attributeMatch = attributePattern.exec(match[3] || "")) !== null) {
        attributes[attributeMatch[1].toLowerCase()] =
          attributeMatch[2] === undefined ? "" : attributeMatch[2];
      }

      var element = createElement(tag, attributes);
      element.parentNode = current;
      current.children.push(element);

      var voidTags = ["meta", "link", "br", "hr", "img", "input", "source"];
      if (match[4] !== "/" && voidTags.indexOf(tag) === -1) {
        stack.push(element);
      }
    }

    return root;
  }

  /**
   * Build a browser-ish global: `document` resolves selectors through the
   * parsed page, `window` is the global the engine publishes onto.
   */
  function createBrowser(html) {
    var tree = parse(html);
    var documentListeners = {};
    var body = createElement("body", {});
    body.children.push(tree);
    tree.parentNode = body;

    var documentObject = {
      readyState: "complete",
      body: body,
      querySelector: function (selector) {
        return tree.querySelector(selector);
      },
      querySelectorAll: function (selector) {
        return tree.querySelectorAll(selector);
      },
      addEventListener: function (type, handler) {
        (documentListeners[type] = documentListeners[type] || []).push(handler);
      }
    };

    var windowObject = {
      document: documentObject,
      CustomEvent: function CustomEvent(type, init) {
        this.type = type;
        this.detail = init && init.detail;
        this.bubbles = Boolean(init && init.bubbles);
      }
    };
    windowObject.window = windowObject;

    return { window: windowObject, document: documentObject, tree: tree };
  }

  /** Dispatch a synthetic click on a resolved element, as a browser would. */
  function click(element) {
    var event = { type: "click", target: element, bubbles: true };
    var node = element;
    while (node) {
      var handlers = (node.listeners && node.listeners.click) || [];
      handlers.forEach(function (handler) {
        handler(event);
      });
      node = node.parentNode;
    }
  }

  module.exports = { parse: parse, createBrowser: createBrowser, click: click };
})();
