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
from .routes import (
    home_router,
    projects_router,
    tbex_router,
    bsniffer_router,
    runs_router,
    genetuner_router,

)
from .services.container_service import remove_bati_container

app = FastAPI(title="BATI Web MVP")

app.include_router(home_router)
app.include_router(projects_router)
app.include_router(tbex_router)
app.include_router(bsniffer_router)
app.include_router(runs_router)
app.include_router(genetuner_router)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.on_event("startup")
def startup_cleanup() -> None:
    # Solo para desarrollo: evita arrastrar contenedores/sesiones rotas entre reinicios
    try:
        remove_bati_container()
    except Exception:
        pass




