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

app = FastAPI(title="BATI Web MVP")
app.include_router(router)

@app.get("/health")
def health():
    return {"status": "ok"}