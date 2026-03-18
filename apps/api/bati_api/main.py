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
from .routes.routes import router
from .services.container_service import remove_bati_container

app = FastAPI(title="BATI Web MVP")
app.include_router(router)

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