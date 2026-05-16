"""
FastAPI application entry point.

Purpose
-------
Create the FastAPI app instance and register HTTP routes.

Why this file exists
--------------------
It keeps application startup separate from business logic and service modules.
"""

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from .routes import (
    home_router,
    projects_router,
    tbex_router,
    bsniffer_router,
    runs_router,
    genetuner_router,
    bgmix_router,
)
from .routes.local_fs import router as local_fs_router

app = FastAPI(title="BATI Web MVP")

# Browser behavior lives in plain JS files under ./scripts so templates stay
# focused on markup and server-rendered data.
app.mount("/scripts", StaticFiles(directory="scripts"), name="scripts")
app.mount("/icons", StaticFiles(directory="icons"), name="icons")

app.include_router(home_router)
app.include_router(projects_router)
app.include_router(tbex_router)
app.include_router(bsniffer_router)
app.include_router(runs_router)
app.include_router(genetuner_router)
app.include_router(bgmix_router)
app.include_router(local_fs_router, prefix="/api/fs")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.on_event("startup")
def startup_cleanup() -> None:
    # Do NOT remove the BATI container here — it is a long-lived named container
    # that persists across uvicorn reloads. Removing it causes unnecessary
    # cold-start delays on every file change during development.
    pass



