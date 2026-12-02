"""
System check endpoints ("Docker test", "BATI test") and ``/health``.

Logic in ``services.system_checks``.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from ..services.system_checks import CHECK_PROJECT, check_docker, run_bati_check

router = APIRouter()


@router.get("/health")
def health():
    """Liveness probe."""
    return {"status": "ok"}


@router.post("/docker-test")
def docker_test():
    """Check that Docker is reachable from BATI Web."""
    try:
        check_docker()
    except Exception as exc:
        return PlainTextResponse(f"Docker test failed.\n\n{exc}", status_code=500)
    return PlainTextResponse("Docker is available to BATI Web.")


@router.post("/bati-test")
def bati_test():
    """Run a trivial command inside a BATI container."""
    r = run_bati_check()
    logs = f"See /projects/{CHECK_PROJECT}/runs/{r.run_id} for logs."
    if r.returncode != 0:
        return PlainTextResponse(
            f"BATI test failed (run_id={r.run_id}).\n\nSTDERR:\n{r.stderr}\n\n{logs}",
            status_code=500,
        )
    return PlainTextResponse(f"BATI_OK (run_id={r.run_id}).\n{logs}\n\n{r.stdout}")
