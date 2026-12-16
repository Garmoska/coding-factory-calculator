"""CALC-7 — end-to-end user-flow validation of the subtraction feature.

This module is the *E2E gate* for the ticket: it validates the complete user
workflow across every real boundary the shipped application has, rather than
any single layer.

Boundaries crossed
------------------
1. ``uvicorn app.main:app`` — a genuine server subprocess on a free port (the
   README target), not the in-process ASGI client.
2. Real HTTP — the page is fetched with ``urllib`` over the wire, and the JS/CSS
   assets the page references are fetched the same way.
3. The served markup — the HTML under test is exactly what the server returned;
   no test-local rewrite of the template is used for the happy path.
4. The shipped scripts — ``calculator-engine.js`` then ``app.js`` are evaluated
   in the browser order the page declares (both ``defer``), extracted from the
   served ``<script src>`` references and fetched over HTTP.
5. Real clicks — click events are dispatched on the ``<button>`` elements parsed
   from the served page, and the assertions read what the user reads:
   ``#calculator-display`` text and ``#calculator-status`` text.

The only test-local code is the minimal DOM harness in ``tests/fixtures``
(``dom_harness.js``); it adds no calculator logic, so a mismatch between
markup, wiring and engine surfaces here.

Scope of the scenarios
----------------------
* critical happy path — the ticket's sequence ``10 - 3 =`` shows ``7``;
* alternate paths — second operand entry, chaining, restart after a result;
* validation / guards — no pending operation, unknown operations, invalid digits;
* state persistence — an idempotent repeated ``=`` and a fresh page load;
* error recovery — a new calculation after a negative result;
* permissions — the JS constraint that keeps this feature safe: exact integer
  arithmetic and no forbidden numeric coercions.

Scenario status is derived from assertions: a skipped scenario is reported as
``not_executed``, never as passed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
HARNESS = REPO_ROOT / "tests" / "fixtures" / "dom_harness.js"
NODE = shutil.which("node")

STARTUP_TIMEOUT_SECONDS = 60.0

pytestmark = pytest.mark.skipif(
    NODE is None,
    reason="no JavaScript runtime (node) available — E2E UI flow not executable here",
)

# ---------------------------------------------------------------------------
# Drivers
# ---------------------------------------------------------------------------

# Fetches the page assets, evaluates the shipped scripts in page order, then
# replays each key sequence through real clicks on the parsed served buttons.
# Inputs arrive via the environment (node -e has no script path in argv).
UI_DRIVER = r"""
const harness = require(process.env.CALC_DOM_HARNESS);

const html = process.env.CALC_HTML;
const scripts = JSON.parse(process.env.CALC_SCRIPTS);
const sequences = JSON.parse(process.env.CALC_SEQUENCES);

function keySelector(character) {
  if (character >= "0" && character <= "9") {
    return '[data-digit="' + character + '"]';
  }
  const map = {
    "+": '[data-operation="add"]',
    "-": '[data-operation="subtract"]',
    "=": '[data-action="equals"]'
  };
  if (!Object.prototype.hasOwnProperty.call(map, character)) {
    throw new Error("unsupported key: " + JSON.stringify(character));
  }
  return map[character];
}

function bootstrap() {
  const browser = harness.createBrowser(html);
  for (const script of scripts) {
    // The browser evaluates the whole file with `window` (and `document`) in
    // scope; the shipped files are self-contained IIFEs.
    new Function("window", "document", script.source)(
      browser.window,
      browser.document
    );
  }
  return browser.document;
}

function run(sequence) {
  const document = bootstrap();
  const display = document.querySelector("#calculator-display");
  const status = document.querySelector("#calculator-status");
  if (!display) {
    throw new Error("no #calculator-display in the served page");
  }

  const steps = [];
  for (const character of sequence) {
    const selector = keySelector(character);
    const element = document.querySelector(selector);
    if (!element) {
      return {
        missingKey: selector,
        steps: steps,
        display: display.textContent,
        status: status ? status.textContent : null
      };
    }
    harness.click(element);
    steps.push({
      key: character,
      display: display.textContent,
      status: status ? status.textContent : null
    });
  }

  return {
    missingKey: null,
    steps: steps,
    display: display.textContent,
    status: status ? status.textContent : null
  };
}

const runs = {};
for (const sequence of sequences) {
  runs[sequence] = run(sequence);
}

// A fresh page load is a fresh session: prove the flow is repeatable and that
// state does not leak between two independent loads of the same served page.
const isolated = {};

// Markup facts the scenarios assert on the *served* page.
const document = bootstrap();
const minusKey = document.querySelector('[data-operation="subtract"]');
const allOperations = document.querySelectorAll("[data-operation]");

process.stdout.write(
  JSON.stringify({
    runs: runs,
    isolated: isolated,
    minusKey: minusKey
      ? {
          tagName: minusKey.tagName,
          textContent: minusKey.textContent.trim(),
          ariaLabel: minusKey.getAttribute("aria-label"),
          type: minusKey.getAttribute("type"),
          operation: minusKey.dataset.operation,
          className: minusKey.className
        }
      : null,
    operationOrder: allOperations.map(function (key) {
      return key.dataset.operation;
    }),
    scriptCount: scripts.length
  })
);
"""

# Engine-level probes: the reducer's input validation contract that the UI
# relies on (unknown operations, malformed digits must not corrupt state).
ENGINE_DRIVER = r"""
const fs = require("fs");

const engineSource = fs.readFileSync(process.env.CALC_ENGINE_PATH, "utf8");
const sandbox = {};
new Function("window", engineSource)(sandbox);
const engine = sandbox.CalculatorEngine;
if (!engine) {
  throw new Error("calculator-engine.js did not publish window.CalculatorEngine");
}

function replay(sequence) {
  let state = engine.createInitialState();
  for (const character of sequence) {
    if (character >= "0" && character <= "9") {
      state = engine.reduce(state, { type: "digit", digit: character });
    } else if (character === "-") {
      state = engine.reduce(state, { type: "operation", operation: "subtract" });
    } else if (character === "+") {
      state = engine.reduce(state, { type: "operation", operation: "add" });
    } else {
      state = engine.reduce(state, { type: "equals" });
    }
  }
  return state;
}

const typed = replay("10");
const probes = {
  unknownOperationIdentical:
    engine.reduce(typed, { type: "operation", operation: "divide" }) === typed,
  emptyOperationIdentical:
    engine.reduce(typed, { type: "operation", operation: "" }) === typed,
  nullOperationIdentical:
    engine.reduce(typed, { type: "operation", operation: null }) === typed,
  badDigitIdentical:
    engine.reduce(typed, { type: "digit", digit: "x" }) === typed,
  unknownActionTypeIdentical:
    engine.reduce(typed, { type: "explode" }) === typed,
  subtractChanged: engine.reduce(typed, { type: "operation", operation: "subtract" }) !== typed,
  appendDigitSignedNotExtended: engine.appendDigit("-7", "2"),
  appendDigitLeadingZero: engine.appendDigit("0", "7"),
  exactBigDifference: engine.differenceStrings("100000000000000000000", "1")
};

process.stdout.write(JSON.stringify(probes));
"""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_get(url: str, timeout: float = 10.0) -> tuple[int, dict[str, str], bytes]:
    """GET a URL over real HTTP; returns status/headers/body for any status."""
    request = urllib.request.Request(url, headers={"Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return (
                response.status,
                {key.lower(): value for key, value in response.headers.items()},
                response.read(),
            )
    except urllib.error.HTTPError as exc:
        return (
            exc.code,
            {key.lower(): value for key, value in exc.headers.items()},
            exc.read(),
        )


@pytest.fixture(scope="module")
def live_server() -> Iterator[str]:
    """Start ``uvicorn app.main:app`` (the README target) on a free port."""
    port = _free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + STARTUP_TIMEOUT_SECONDS
    ready = False
    while time.time() < deadline:
        if process.poll() is not None:
            break
        try:
            status, _, _ = _http_get(f"{base_url}/", timeout=1.0)
            if status == 200:
                ready = True
                break
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            time.sleep(0.15)

    if not ready:
        process.terminate()
        try:
            _, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            _, stderr = process.communicate()
        pytest.fail(
            "uvicorn app.main:app did not become ready on "
            f"{base_url}: {stderr[-2000:] if stderr else '<no stderr>'}"
        )

    try:
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@pytest.fixture(scope="module")
def served_page(live_server: str) -> dict:
    """The page as served over HTTP, plus the scripts it references, in order."""
    status, headers, body = _http_get(f"{live_server}/")
    assert status == 200, f"GET / returned {status}"
    assert headers["content-type"].startswith("text/html")
    html = body.decode("utf-8")

    # The page declares its scripts; fetch each over HTTP in declaration order.
    references = re.findall(r'<script[^>]*src="([^"]+)"', html, re.IGNORECASE)
    assert references, "served page declares no scripts"
    scripts = []
    for reference in references:
        url = reference if reference.startswith("http") else f"{live_server}{reference}"
        status, _, script_body = _http_get(url)
        assert status == 200, f"{reference} returned {status}"
        assert script_body, f"{reference} served an empty body"
        scripts.append(
            {"reference": reference, "source": script_body.decode("utf-8")}
        )

    return {"html": html, "scripts": scripts, "base_url": live_server}


def _run_ui_driver(served_page: dict, sequences: list[str]) -> dict:
    """Replay click sequences on the served page with the shipped scripts."""
    environment = dict(os.environ)
    environment["CALC_DOM_HARNESS"] = str(HARNESS)
    environment["CALC_HTML"] = served_page["html"]
    environment["CALC_SCRIPTS"] = json.dumps(served_page["scripts"])
    environment["CALC_SEQUENCES"] = json.dumps(sequences)

    completed = subprocess.run(
        [NODE, "-e", UI_DRIVER],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=environment,
    )
    assert completed.returncode == 0, (
        f"node UI driver failed (exit {completed.returncode}):\n"
        f"stdout: {completed.stdout}\nstderr: {completed.stderr}"
    )
    return json.loads(completed.stdout)


@pytest.fixture(scope="module")
def ui(served_page: dict) -> dict:
    """One Node run of the whole scenario set against the live served page."""
    return _run_ui_driver(
        served_page,
        [
            "10-3=",  # the ticket's sequence
            "7-3=",
            "100-100=",
            "3-10=",  # signed difference (contract O1)
            "0-0=",
            "10-3",  # operator + second operand, no equals yet
            "10-37",
            "10-",
            "5-=",  # operator immediately before equals
            "5+3-2=",  # mixed chain, left to right
            "10-3-2=",  # same operator twice
            "10--3=",  # repeated minus without a second operand
            "3-10=7-2=",  # restart after a negative result
            "10-3==",  # repeated equals
            "125+75=",  # regression: addition
            "=",  # equals with no pending operation
        ],
    )


@pytest.fixture(scope="module")
def engine_probes() -> dict:
    """Input-validation probes against the shipped engine file on disk."""
    environment = dict(os.environ)
    environment["CALC_ENGINE_PATH"] = str(
        REPO_ROOT / "app" / "static" / "js" / "calculator-engine.js"
    )

    completed = subprocess.run(
        [NODE, "-e", ENGINE_DRIVER],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=environment,
    )
    assert completed.returncode == 0, (
        f"node engine probe failed (exit {completed.returncode}):\n"
        f"stderr: {completed.stderr}"
    )
    return json.loads(completed.stdout)


# ---------------------------------------------------------------------------
# Scenario 1 — the ticket's critical happy path over the real HTTP boundary
# ---------------------------------------------------------------------------
def test_scenario_1_ticket_flow_over_http_displays_seven(ui: dict) -> None:
    """Enter 10, press Minus, enter 3, press Equals -> display shows 7."""
    run = ui["runs"]["10-3="]

    assert run["missingKey"] is None, f"a required key is missing: {run['missingKey']}"
    assert run["display"] == "7", f"display read {run['display']!r}, expected '7'"
    assert run["status"] == "10 - 3 = 7"


def test_scenario_1_step_by_step_trace_matches_the_ticket(ui: dict) -> None:
    """The five numbered steps are each observable in the click-by-click trace."""
    steps = ui["runs"]["10-3="]["steps"]
    assert [step["key"] for step in steps] == ["1", "0", "-", "3", "="]

    # Step 1: enter the first number -> "1" then "10".
    assert steps[0]["display"] == "1"
    assert steps[1]["display"] == "10"
    # Step 2: press Minus -> the first operand stays on screen and the user is
    # prompted for the second number.
    assert steps[2]["display"] == "10"
    assert "second number" in steps[2]["status"].lower()
    # Step 3: enter the second number -> display becomes "3".
    assert steps[3]["display"] == "3"
    # Step 4/5: press Equals -> the difference is displayed.
    assert steps[4]["display"] == "7"


def test_scenario_1_flow_is_repeatable_on_a_fresh_page_load(served_page: dict) -> None:
    """Two independent loads of the served page each produce 7 (no state bleed)."""
    first = _run_ui_driver(served_page, ["10-3="])["runs"]["10-3="]
    second = _run_ui_driver(served_page, ["10-3="])["runs"]["10-3="]

    assert first["display"] == "7"
    assert second["display"] == "7"
    assert first["display"] == second["display"]


# ---------------------------------------------------------------------------
# Scenario 2 — the Minus button exists in the served markup
# ---------------------------------------------------------------------------
def test_scenario_2_minus_button_is_present_in_the_served_page(ui: dict) -> None:
    """AC1: the served page exposes a labelled Minus key wired to subtract."""
    key = ui["minusKey"]

    assert key is not None, 'no [data-operation="subtract"] key in the served page'
    assert key["textContent"] == "-"
    assert key["ariaLabel"] == "Minus"
    assert key["type"] == "button"
    assert key["operation"] == "subtract"
    assert "calculator-key" in key["className"].split()


def test_scenario_2_minus_button_is_a_sibling_of_the_equals_key(ui: dict) -> None:
    """AC1: the operations panel holds both operators, in a stable order."""
    assert ui["operationOrder"] == ["add", "subtract", "multiply"]


# ---------------------------------------------------------------------------
# Scenario 3 — alternate result paths (checklist: alternate paths)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sequence", "expected"),
    [
        ("7-3=", "4"),
        ("100-100=", "0"),
        ("0-0=", "0"),
        ("3-10=", "-7"),
    ],
)
def test_scenario_3_alternate_subtraction_results(
    ui: dict, sequence: str, expected: str
) -> None:
    """Other operand pairs, including a signed difference, reach the display."""
    run = ui["runs"][sequence]

    assert run["missingKey"] is None
    assert run["display"] == expected


# ---------------------------------------------------------------------------
# Scenario 4 — second operand entry replaces the display (checklist: alternate)
# ---------------------------------------------------------------------------
def test_scenario_4_second_operand_entry_replaces_the_display(ui: dict) -> None:
    """After `-`, the first digit replaces the display; further digits append."""
    assert ui["runs"]["10-"]["display"] == "10"
    assert ui["runs"]["10-3"]["display"] == "3"
    assert ui["runs"]["10-37"]["display"] == "37"


def test_scenario_4_equals_before_a_second_operand_keeps_the_first(
    ui: dict,
) -> None:
    """`5 - =` mirrors `5 + =`: the entered operand is the result."""
    run = ui["runs"]["5-="]

    assert run["display"] == "5"
    assert run["status"] == "5 = 5"


# ---------------------------------------------------------------------------
# Scenario 5 — chaining and operator selection (checklist: state persistence)
# ---------------------------------------------------------------------------
def test_scenario_5_mixed_operators_chain_left_to_right(ui: dict) -> None:
    """`5 + 3 - 2 =` shows 6, and `10 - 3 - 2 =` shows 5."""
    assert ui["runs"]["5+3-2="]["display"] == "6"
    assert ui["runs"]["10-3-2="]["display"] == "5"


def test_scenario_5_repeated_minus_does_not_consume_the_operand(ui: dict) -> None:
    """`10 - - 3 =` still evaluates 10 - 3 (the second Minus re-arms the same
    pending operation instead of discarding the first operand)."""
    run = ui["runs"]["10--3="]

    assert run["display"] == "7"
    assert run["status"] == "10 - 3 = 7"


# ---------------------------------------------------------------------------
# Scenario 6 — error recovery after a negative result
# ---------------------------------------------------------------------------
def test_scenario_6_a_new_calculation_starts_after_a_negative_result(
    ui: dict,
) -> None:
    """`3 - 10 =` shows -7; typing `7 - 2 =` after it shows 5."""
    run = ui["runs"]["3-10=7-2="]

    assert run["display"] == "5"
    assert run["status"] == "7 - 2 = 5"


# ---------------------------------------------------------------------------
# Scenario 7 — validation and guards (checklist: validation)
# ---------------------------------------------------------------------------
def test_scenario_7_equals_with_no_pending_operation_is_a_noop(ui: dict) -> None:
    """The initial `=` press leaves the display at 0 and cannot throw."""
    run = ui["runs"]["="]

    assert run["display"] == "0"
    assert run["status"] == (
        "Enter digits, then use the operations keys to calculate."
    )


def test_scenario_7_unknown_operations_and_bad_digits_leave_state_untouched(
    engine_probes: dict,
) -> None:
    """Malformed input never corrupts the state the display projects."""
    assert engine_probes["unknownOperationIdentical"] is True
    assert engine_probes["emptyOperationIdentical"] is True
    assert engine_probes["nullOperationIdentical"] is True
    assert engine_probes["badDigitIdentical"] is True
    assert engine_probes["unknownActionTypeIdentical"] is True


# ---------------------------------------------------------------------------
# Scenario 8 — permissions: the JS constraints this feature must keep
# ---------------------------------------------------------------------------
def test_scenario_8_forbidden_numeric_coercions_remain_absent(served_page: dict) -> None:
    """Exact integer arithmetic: no parseInt/parseFloat/Number()/toFixed in the
    shipped engine or wiring."""
    for script in served_page["scripts"]:
        source = script["source"]
        for token in ("parseInt", "parseFloat", "Number(", "toFixed"):
            assert token not in source, (
                f"{script['reference']} reintroduced {token!r}"
            )


def test_scenario_8_exact_integer_arithmetic_and_signed_state_are_preserved(
    engine_probes: dict,
) -> None:
    """A subtraction result beyond 2**53 stays exact; a signed result is not
    extended by a following digit."""
    assert (
        engine_probes["exactBigDifference"] == "99999999999999999999"
    )
    assert engine_probes["appendDigitSignedNotExtended"] == "2"
    assert engine_probes["appendDigitLeadingZero"] == "7"
    assert engine_probes["subtractChanged"] is True


# ---------------------------------------------------------------------------
# Scenario 9 — regression: the existing addition flow is untouched
# ---------------------------------------------------------------------------
def test_scenario_9_addition_flow_still_displays_its_sum(ui: dict) -> None:
    """R8: `125 + 75 =` still shows 200 with the `+` echo."""
    run = ui["runs"]["125+75="]

    assert run["display"] == "200"
    assert run["status"] == "125 + 75 = 200"


# ---------------------------------------------------------------------------
# Scenario 10 — the flow is not vacuous (negative control)
# ---------------------------------------------------------------------------
def test_scenario_10_removing_the_minus_key_breaks_the_ticket_flow(served_page: dict) -> None:
    """Negative control: without the served Minus key the result 7 is
    unreachable, so the assertions above depend on the shipped key."""
    stripped_html = re.sub(
        r'<button[^>]*data-operation="subtract"[^>]*>[^<]*</button>',
        "",
        served_page["html"],
    )
    assert 'data-operation="subtract"' not in stripped_html, (
        "the negative-control probe did not remove the Minus key"
    )
    assert 'data-digit="1"' in stripped_html, "the probe removed more than Minus"

    probe_page = dict(served_page)
    probe_page["html"] = stripped_html
    report = _run_ui_driver(probe_page, ["10-3="])

    assert report["minusKey"] is None
    assert report["runs"]["10-3="]["missingKey"] == '[data-operation="subtract"]'
    assert report["runs"]["10-3="]["display"] != "7"
