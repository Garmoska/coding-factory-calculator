"""Page (HTML) routes for the Calculator single-page application."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.config import APP_TITLE, TEMPLATES_DIR

router = APIRouter()

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@router.get("/", response_class=HTMLResponse, name="index")
async def index(request: Request) -> HTMLResponse:
    """Render the main Calculator window.

    The response is produced from a Jinja2 template (never an inline HTML
    string) so that markup can evolve independently of the route layer.
    """
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"app_title": APP_TITLE},
    )
