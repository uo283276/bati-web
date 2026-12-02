"""
Folder listing for the "Browse..." dialog (``/api/fs/list``).

Logic in ``services.file_browser_service``.
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from ..services import file_browser_service
from .common import http_error

router = APIRouter()


@router.get("/list")
def list_directory(path: str | None = Query(None, description="Host path to browse")):
    """List a shared folder; with no path, the list of shared folders."""
    try:
        return file_browser_service.list_directory(path)
    except OSError as exc:
        raise http_error(exc)
