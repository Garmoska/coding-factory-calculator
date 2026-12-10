"""FastAPI application factory for the Calculator web application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import APP_TITLE, STATIC_DIR, STATIC_URL_PATH
from app.routes.pages import router as pages_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Lifecycle hook: no external resources yet, keep it minimal/extensible."""
    yield


def create_app() -> FastAPI:
    """Build and configure a FastAPI application instance.

    Returns:
        A FastAPI app with static assets mounted and page routes registered.

    Raises:
        RuntimeError: If the static assets directory is missing, which would
            otherwise surface later as confusing 404s for CSS/JS files.
    """
    if not STATIC_DIR.is_dir():
        raise RuntimeError(f"Static assets directory not found: {STATIC_DIR}")

    application = FastAPI(
        title=APP_TITLE,
        version="0.1.0",
        description="Single-page Calculator web application.",
        lifespan=lifespan,
    )

    # Mounted before routes are added; ``/static`` cannot shadow the ``/`` route.
    application.mount(
        STATIC_URL_PATH,
        StaticFiles(directory=str(STATIC_DIR)),
        name="static",
    )
    application.include_router(pages_router)

    return application


app = create_app()
