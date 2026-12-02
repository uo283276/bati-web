"""
Run log viewer: ``/projects/<name>/runs/<run_id>`` shows the metadata,
stdout and stderr stored for one BATI command run.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from ..services.run_service import read_run_logs
from .common import http_error

router = APIRouter()


@router.get("/projects/{project_name}/runs/{run_id}", response_class=PlainTextResponse)
def view_run(project_name: str, run_id: str):
    """Plain-text view of a run's logs."""
    logs = read_run_logs(project_name, run_id)
    if not (logs["meta"] or logs["stdout"] or logs["stderr"]):
        raise http_error(FileNotFoundError("Run not found"))
    return PlainTextResponse(
        f"RUN {run_id}\n\nMETA:\n{logs['meta']}\n\nSTDOUT:\n{logs['stdout']}\n\nSTDERR:\n{logs['stderr']}"
    )
