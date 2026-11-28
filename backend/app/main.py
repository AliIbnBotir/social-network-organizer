import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.routing import Route

from app.api import agents, posts
from app.api.routes import router
from app.config import get_settings
from app.connectors.registry import close_connectors
from app.db import init_db
from app.mcp_server import mcp_endpoint
from app.scheduler import create_scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    await init_db()

    scheduler = create_scheduler(settings)
    if settings.scheduler_enabled:
        scheduler.start()
    app.state.scheduler = scheduler
    try:
        async with mcp_endpoint.running():
            yield
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
        await close_connectors()


app = FastAPI(
    title="Social Network Organizer",
    lifespan=lifespan,
    # Under /api so the dashboard's web server passes them through; agents
    # without MCP can read the API from here.
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
)
app.include_router(router)
app.include_router(posts.router)
app.include_router(agents.router)
# Agents (Claude, Gemini, ...) connect here over MCP; see app/mcp_server.py.
app.router.routes.append(Route("/mcp", mcp_endpoint, methods=["GET", "POST", "DELETE"]))
