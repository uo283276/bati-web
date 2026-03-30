from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from ..services.bati_runner import run_shell

router = APIRouter()


def _project_name_from_gt_filename(gt_filename: str) -> str:
    if not gt_filename.endswith(".gt") or "/" in gt_filename or "\\" in gt_filename:
        raise HTTPException(status_code=400, detail="Invalid project filename")
    return gt_filename[:-3]


@router.get("/projects/{gt_filename}/genetuner/webout")
def genetuner_webout(
    gt_filename: str,
    gene: str = Query(..., description="Gene or tbn file to open in GeneTuner"),
) -> JSONResponse:
    project_name = _project_name_from_gt_filename(gt_filename)

    try:
        shell_cmd = f"genetuner projects/{gt_filename} {gene} --webout"
        result = run_shell(
            project_name=project_name,
            step="genetuner_webout",
            shell_cmd=shell_cmd,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"GeneTuner execution error: {exc}") from exc

    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()

    json_start = stdout.find("{")
    if json_start == -1:
        raise HTTPException(
            status_code=500,
            detail=(
                "GeneTuner did not return JSON. "
                f"stdout was: {stdout!r}; stderr was: {stderr!r}"
            ),
        )

    try:
        payload = json.loads(stdout[json_start:])
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                "GeneTuner returned invalid JSON. "
                f"stdout was: {stdout!r}; stderr was: {stderr!r}"
            ),
        ) from exc

    return JSONResponse(content=payload)