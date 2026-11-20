"""Helpers shared by the HTTP routes."""

from __future__ import annotations

from fastapi import HTTPException


def project_name_from_gt_filename(gt_filename: str) -> str:
    """Return the project name of a ``<name>.gt`` URL segment, or raise 400."""
    if not gt_filename.endswith(".gt") or "/" in gt_filename or "\\" in gt_filename:
        raise HTTPException(status_code=400, detail="Invalid project filename")
    return gt_filename[:-3]
