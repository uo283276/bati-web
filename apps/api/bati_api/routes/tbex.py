"""
TBEX endpoints: start the background run and poll its status.

Logic in ``services.tbex_service``.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..services.tbex_service import get_tbex_job_status, start_tbex_job
from .common import project_name_from_gt_filename

router = APIRouter()


@router.post("/projects/{gt_filename}/tbex-load")
def tbex_load(gt_filename: str):
    """Start TBEX in a background thread and return immediately."""
    return start_tbex_job(project_name_from_gt_filename(gt_filename), gt_filename)


@router.get("/projects/{gt_filename}/tbex-status")
def tbex_status(gt_filename: str):
    """Poll the result of the project's TBEX job."""
    return get_tbex_job_status(project_name_from_gt_filename(gt_filename))
