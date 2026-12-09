"""Filesystem paths and shared settings for the Calculator application.

All paths are anchored to this module's location so that templates and static
assets resolve identically regardless of the process working directory
(e.g. when run from the repository root via Uvicorn or from ``pytest``).
"""

from pathlib import Path
from types import SimpleNamespace

#: Repository root (``app/`` lives directly beneath it).
BASE_DIR: Path = Path(__file__).resolve().parent.parent

#: Package directory containing the backend Python modules.
APP_DIR: Path = Path(__file__).resolve().parent

#: Directory holding Jinja2 HTML templates.
TEMPLATES_DIR: Path = APP_DIR / "templates"

#: Directory holding frontend assets (CSS, JavaScript) served statically.
STATIC_DIR: Path = APP_DIR / "static"

#: URL prefix under which :data:`STATIC_DIR` is mounted.
STATIC_URL_PATH: str = "/static"

#: Human-readable application name, used as the page/window title.
APP_TITLE: str = "Calculator"

#: Settings shared with the Jinja2 template context.
settings = SimpleNamespace(
    app_title=APP_TITLE,
    static_url_path=STATIC_URL_PATH,
)
