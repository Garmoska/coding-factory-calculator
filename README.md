# coding-factory-calculator

A demo Calculator single-page web application built via Jira tickets by Code Factory.

Stack: **Python 3.12+**, **FastAPI**, **Uvicorn**, **Jinja2**, **HTML5 / CSS3**, and
**vanilla JavaScript** (no frontend build step).

## Project layout

```
app/
  main.py              # FastAPI app factory + module-level `app` object
  config.py            # Paths anchored to the module (templates, static assets)
  routes/
    pages.py           # Page routes (renders the Jinja2 template)
  templates/
    index.html         # Jinja2 template for the main Calculator page
  static/
    css/style.css      # HTML5/CSS3 layout for the Calculator window
    js/calculator-engine.js # Pure calculation state + arithmetic (no DOM)
    js/app.js          # Window wiring: keys -> engine state -> display
tests/
  conftest.py          # TestClient fixture exercising real startup/shutdown
  test_app.py          # App startup + main page tests
  test_static_assets.py# Static CSS/JS serving tests
  test_addition_operation.py # Addition workflow, operations panel and `=` key
  test_subtraction_operation.py # Subtraction workflow (CALC-7)
  test_multiplication_operation.py # Multiplication workflow (`×`)
pytest.ini             # pytest configuration
requirements.txt       # Pinned runtime and test dependencies
```

Backend modules live under `app/`; frontend templates under `app/templates/`; static
assets under `app/static/`. The route layer contains no inline HTML, and arithmetic
logic is kept separate from UI rendering (`calculator-engine.js` vs `app.js`).

## Prerequisites

- Python **3.12 or newer** (`python --version`)

## Setup

Create and activate a virtual environment, then install dependencies:

```bash
python -m venv .venv
```

macOS / Linux:

```bash
source .venv/bin/activate
```

Windows (PowerShell):

```powershell
.venv\Scripts\Activate.ps1
```

Install the dependencies:

```bash
pip install -r requirements.txt
```

## Run the application

Run these commands from the repository root so `app.main:app` resolves:

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000/> in a browser. The page shows a window titled
**Calculator** with a display, a ten-key numeric keypad and an operations panel.

## Using the calculator

- Enter the first number with the numeric keypad.
- Press `+` (addition), `-` (subtraction) or `×` (multiplication) to select the operation.
- Enter the second number — the first digit replaces the previous display value.
- Press `=` to calculate; the sum, difference or product replaces the display value.
- Pressing a numeric key after a result starts a new number; pressing an
  operator after a result continues from the displayed value.
- `=` with no pending operation leaves the display unchanged; an operator
  immediately followed by `=` keeps the entered operand as the result.
- Chained operators evaluate left to right, like the Windows Calculator:
  `5 + 3 × 2 = 16` and `5 + 3 - 2 = 6` (the pending operation is applied when
  the next operator is pressed).

Only integer addition, subtraction and multiplication are implemented so far.
Results are exact for arbitrarily large integers (BigInt-backed arithmetic, no
floating-point rounding). A negative difference is shown signed
(`3 - 10 = -7`); operands are still entered as plain digits, and there is no
decimal-point key yet.

## Run the tests

```bash
pytest
```

The suite verifies that the app is constructible and starts, that `GET /` returns
`200` with `text/html` containing the `Calculator` title, that the referenced CSS
and JavaScript assets are served, and that the addition and subtraction workflows,
their edge cases and the calculator's interaction sequences behave as specified.

## Current scope

Implemented: the runnable skeleton, the numeric keypad and the addition,
subtraction and multiplication operations with an operations panel (`+`, `-`,
`×`) and an `=` key. Division, a decimal point, sign toggle, clear/backspace and
physical-keyboard input are not implemented yet; the operations panel is reserved
for those future operators, and the HTML exposes stable ids (`#calculator`,
`#calculator-display`, `#calculator-controls`, `#calculator-operations`) so later
tickets can attach behavior without restructuring the project.
