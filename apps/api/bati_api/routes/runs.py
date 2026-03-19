from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from ..services.run_service import read_run_logs

router = APIRouter()


@router.get("/projects/{project_name}/runs/{run_id}", response_class=PlainTextResponse)
def view_run(project_name: str, run_id: str):
    logs = read_run_logs(project_name, run_id)
    if logs["meta"] == "" and logs["stdout"] == "" and logs["stderr"] == "":
        raise HTTPException(status_code=404, detail="Run not found")

    return PlainTextResponse(
        f"RUN {run_id}\n\nMETA:\n{logs['meta']}\n\nSTDOUT:\n{logs['stdout']}\n\nSTDERR:\n{logs['stderr']}"
    )