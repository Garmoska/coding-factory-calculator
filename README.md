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
    js/app.js          # Vanilla JS bootstrap (features arrive in later tickets)
tests/
  conftest.py          # TestClient fixture exercising real startup/shutdown
  test_app.py          # App startup + main page tests
  test_static_assets.py# Static CSS/JS serving tests
pytest.ini             # pytest configuration
requirements.txt       # Pinned runtime and test dependencies
```

Backend modules live under `app/`; frontend templates under `app/templates/`; static
assets under `app/static/`. The route layer contains no inline HTML.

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
**Calculator** with an empty display area and a region reserved for future controls.

## Run the tests

```bash
pytest
```

The suite verifies that the app is constructible and starts, that `GET /` returns
`200` with `text/html` containing the `Calculator` title, and that the referenced
CSS and JavaScript assets are served by the app.

## Current scope

This ticket delivers the runnable skeleton only. Calculator arithmetic, buttons, and
API endpoints are intentionally not implemented yet; the HTML exposes stable ids
(`#calculator`, `#calculator-display`, `#calculator-controls`) so later tickets can
attach behavior without restructuring the project.
