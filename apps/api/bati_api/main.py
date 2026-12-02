"""
FastAPI application entry point.

Purpose
-------
Create the app, serve the static front-end files and register the routers.

Layers (each one only imports the ones below it)
------------------------------------------------
- ``routes/``          presentation: HTTP endpoints and Jinja pages
- ``services/``        application logic: projects, genes, workflow steps
- ``infrastructure/``  Docker, host paths and the Ensembl API
- ``settings.py``      configuration from environment variables

Front-end files live outside the package: ``templates/`` (Jinja pages),
``scripts/`` (browser JavaScript) and ``icons/``.
"""

import os

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .routes import (
    bgmix_router,
    bsniffer_router,
    file_browser_router,
    genetuner_router,
    home_router,
    projects_router,
    runs_router,
    system_router,
    tbex_router,
)

# Newer Docker Desktop CLIs print "What's next: Try Docker Debug..." after an
# interactive `docker exec`; it would end up in the tools' output shown to the
# user. Every docker command started by this process inherits this setting.
os.environ.setdefault("DOCKER_CLI_HINTS", "false")

app = FastAPI(title="BATI Web")

# Browser behaviour lives in plain JS files so templates stay focused on
# markup and server-rendered data.
app.mount("/scripts", StaticFiles(directory="scripts"), name="scripts")
app.mount("/icons", StaticFiles(directory="icons"), name="icons")

app.include_router(home_router)
app.include_router(projects_router)
app.include_router(tbex_router)
app.include_router(bsniffer_router)
app.include_router(genetuner_router)
app.include_router(bgmix_router)
app.include_router(runs_router)
app.include_router(system_router)
app.include_router(file_browser_router, prefix="/api/fs")
