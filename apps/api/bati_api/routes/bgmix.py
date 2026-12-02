"""
BGmix pages and endpoints.

The page starts a background BGmix run, polls its live output and finally
shows (or downloads) ``blast_summary.html``. All logic is in
``services.bgmix_service``.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from ..services import bgmix_service
from ..services.project_state_service import get_bgmix_state
from .common import http_error, project_name_from_gt_filename, templates

router = APIRouter()


@router.get("/projects/{gt_filename}/bgmix/start", response_class=HTMLResponse)
def bgmix_start(request: Request, gt_filename: str):
    """BGmix page: run button, live output and the last result."""
    project_name = project_name_from_gt_filename(gt_filename)
    return templates.TemplateResponse(
        "bgmix_view.html",
        {
            "request": request,
            "project_name": project_name,
            "gt_filename": gt_filename,
            "bgmix_state": get_bgmix_state(project_name),
        },
    )


@router.post("/projects/{gt_filename}/bgmix/run")
def bgmix_run(gt_filename: str) -> JSONResponse:
    """Start BGmix in the background."""
    project_name = project_name_from_gt_filename(gt_filename)
    try:
        session_id, initial_transcript = bgmix_service.start_bgmix_job(project_name, gt_filename)
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="bgmix.start", prefix="Failed to start BGmix: ")
    return JSONResponse({"session_id": session_id, "initial_transcript": initial_transcript, "status": "started"})


@router.get("/projects/{gt_filename}/bgmix/output/{session_id}")
def bgmix_output(gt_filename: str, session_id: str, timeout_s: float = Query(0.5)) -> JSONResponse:
    """Poll the live output of a running BGmix job."""
    project_name = project_name_from_gt_filename(gt_filename)
    try:
        return JSONResponse(bgmix_service.get_bgmix_job_output(session_id, timeout_s=timeout_s))
    except KeyError:
        raise http_error(KeyError("Session not found"))
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="bgmix.output", details={"session_id": session_id})


@router.get("/projects/{gt_filename}/bgmix/result")
def bgmix_result(gt_filename: str) -> JSONResponse:
    """The latest ``blast_summary.html`` as HTML text."""
    project_name = project_name_from_gt_filename(gt_filename)
    try:
        result = bgmix_service.read_bgmix_result(project_name)
    except FileNotFoundError as exc:
        return JSONResponse({"status": "not_found", "message": str(exc)}, status_code=404)
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="bgmix.result")
    return JSONResponse({"status": "success", **result})


@router.get("/projects/{gt_filename}/bgmix/download")
def bgmix_download(gt_filename: str):
    """Download the latest ``blast_summary.html``."""
    project_name = project_name_from_gt_filename(gt_filename)
    summary_path = bgmix_service.find_blast_summary_path(project_name)
    if not summary_path:
        raise http_error(FileNotFoundError(f"{bgmix_service.SUMMARY_FILENAME} not found"))
    return FileResponse(summary_path, filename=f"blast_summary_{project_name}.html", media_type="text/html")
