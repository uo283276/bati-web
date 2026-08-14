from __future__ import annotations

import threading

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from ..services.bati_runner import run_shell, run_tbex_load
from ..services.container_service import ensure_docker_available
from ..services.project_service import get_project_metadata
from ..services.run_service import log_project_error

router = APIRouter()

# In-memory registry of running TBEX jobs: run_id -> {"status", "returncode", "stdout", "stderr"}
_tbex_jobs: dict[str, dict] = {}


def _project_name_from_gt_filename(gt_filename: str) -> str:
    if not gt_filename.endswith(".gt") or "/" in gt_filename or "\\" in gt_filename:
        raise HTTPException(status_code=400, detail="Invalid project filename")
    return gt_filename[:-3]


def _run_tbex_background(project_name: str, gt_filename: str, job_id: str) -> None:
    """Run TBEX in background thread and record result in _tbex_jobs."""
    try:
        # Load project metadata to pass to runner
        try:
            project_metadata = get_project_metadata(project_name)
        except (FileNotFoundError, Exception):
            project_metadata = None
        
        r = run_tbex_load(project_name, gt_filename, project_metadata=project_metadata)
        _tbex_jobs[job_id] = {
            "status": "success" if r.returncode == 0 else "error",
            "run_id": r.run_id,
            "returncode": r.returncode,
            "stdout": r.stdout,
            "stderr": r.stderr,
        }
    except Exception as e:
        log_project_error(project_name, context="tbex.background", error=e)
        _tbex_jobs[job_id] = {
            "status": "error",
            "run_id": job_id,
            "returncode": -1,
            "stdout": "",
            "stderr": str(e),
        }


@router.post("/docker-test")
def docker_test():
    try:
        ensure_docker_available()
    except Exception as exc:
        return PlainTextResponse(
            f"Docker test failed.\n\n{exc}",
            status_code=500,
        )

    return PlainTextResponse("Docker is available to BATI Web.")


@router.post("/bati-test")
def bati_test():
    project_name = "test"
    # For bati-test, try to load metadata but continue if not available
    try:
        project_metadata = get_project_metadata(project_name)
    except Exception:
        project_metadata = None
    
    r = run_shell(project_name, "bati_test", "echo BATI_OK && ls -la", timeout_s=120, project_metadata=project_metadata)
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
    """Start TBEX in a background thread and return a job_id immediately."""
    try:
        project_name = _project_name_from_gt_filename(gt_filename)
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Use the gt_filename (without extension) as the stable job key so we can
    # avoid launching two jobs for the same project simultaneously.
    job_id = project_name
    existing = _tbex_jobs.get(job_id)
    if existing and existing.get("status") == "running":
        return {"status": "running", "job_id": job_id, "message": "TBEX already running for this project."}

    # Mark as running immediately
    _tbex_jobs[job_id] = {"status": "running", "job_id": job_id}

    t = threading.Thread(target=_run_tbex_background, args=(project_name, gt_filename, job_id), daemon=True)
    t.start()

    return {"status": "running", "job_id": job_id, "message": "TBEX started in background. Poll /projects/{gt_filename}/tbex-status for result."}


@router.get("/projects/{gt_filename}/tbex-status")
def tbex_status(gt_filename: str):
    """Poll for the result of a previously started TBEX background job."""
    project_name = _project_name_from_gt_filename(gt_filename)
    job = _tbex_jobs.get(project_name)

    if job is None:
        return {"status": "not_started"}

    status = job.get("status", "running")
    if status == "running":
        return {"status": "running", "job_id": project_name}

    # Completed — return result and clear the job
    _tbex_jobs.pop(project_name, None)
    if status == "success":
        return {
            "status": "success",
            "run_id": job.get("run_id"),
            "message": f"TBEX finished successfully (run_id={job.get('run_id')}).",
        }
    else:
        return {
            "status": "error",
            "run_id": job.get("run_id"),
            "message": f"TBEX failed. Check run logs.",
            "stderr": job.get("stderr", ""),
        }
