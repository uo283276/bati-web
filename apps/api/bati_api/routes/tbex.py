from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from ..services.bati_runner import run_shell, run_tbex_load

router = APIRouter()


def _project_name_from_gt_filename(gt_filename: str) -> str:
    if not gt_filename.endswith(".gt") or "/" in gt_filename or "\\" in gt_filename:
        raise HTTPException(status_code=400, detail="Invalid project filename")
    return gt_filename[:-3]


@router.post("/bati-test")
def bati_test():
    project_name = "test"
    r = run_shell(project_name, "bati_test", "echo BATI_OK && ls -la", timeout_s=120)
    if r.returncode != 0:
        return PlainTextResponse(
            f"BATI test failed (run_id={r.run_id}).\n\nSTDERR:\n{r.stderr}\n\nSee /projects/{project_name}/runs/{r.run_id} for logs.",
            status_code=500,
        )
    return PlainTextResponse(
        f"BATI_OK (run_id={r.run_id}).\nSee /projects/{project_name}/runs/{r.run_id} for logs.\n\n{r.stdout}"
    )


@router.post("/projects/{gt_filename}/tbex-load")
def tbex_load(gt_filename: str):
    try:
        project_name = _project_name_from_gt_filename(gt_filename)
        r = run_tbex_load(project_name, gt_filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"TBEX execution error: {e}")

    if r.returncode != 0:
        return PlainTextResponse(
            f"TBEX failed (run_id={r.run_id}).\n\nSTDERR:\n{r.stderr}\n\nSee /projects/{project_name}/runs/{r.run_id} for logs.",
            status_code=500,
        )

    return PlainTextResponse(
        f"TBEX load done (run_id={r.run_id}).\nSee /projects/{project_name}/runs/{r.run_id} for logs.\n\n{r.stdout}"
    )