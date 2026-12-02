"""
Helpers shared by the HTTP routes.

Services report problems with standard exceptions; ``http_error`` turns them
into the matching HTTP status so every route answers the same way:

- ``ValueError``                         → 400 Bad Request
- ``PermissionError``                    → 403 Forbidden
- ``FileNotFoundError`` / ``KeyError``   → 404 Not Found
- ``FileExistsError``                    → 409 Conflict
- anything else                          → 500 (and logged for the project)
"""

from __future__ import annotations

from fastapi import HTTPException
from fastapi.templating import Jinja2Templates

from ..services.run_service import log_project_error

# One Jinja environment for every page; templates live in ./templates.
templates = Jinja2Templates(directory="templates")

_STATUS_BY_EXCEPTION: tuple[tuple[type[BaseException], int], ...] = (
    (FileExistsError, 409),
    (FileNotFoundError, 404),
    (NotADirectoryError, 400),
    (PermissionError, 403),
    (KeyError, 404),
    (ValueError, 400),
)


def project_name_from_gt_filename(gt_filename: str) -> str:
    """Return the project name of a ``<name>.gt`` URL segment, or raise 400."""
    if not gt_filename.endswith(".gt") or "/" in gt_filename or "\\" in gt_filename:
        raise HTTPException(status_code=400, detail="Invalid project filename")
    return gt_filename[:-3]


def http_error(
    exc: Exception,
    *,
    project_name: str | None = None,
    context: str = "",
    details: dict | None = None,
    prefix: str = "",
) -> HTTPException:
    """Map a service exception to an ``HTTPException``.

    Unexpected errors (500) are also written to the project's error log so
    they can be inspected later.
    """
    if isinstance(exc, HTTPException):
        return exc
    status = next((code for kind, code in _STATUS_BY_EXCEPTION if isinstance(exc, kind)), 500)
    message = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
    if status == 500 and project_name:
        log_project_error(project_name, context=context, error=exc, details=details)
    return HTTPException(status_code=status, detail=f"{prefix}{message}")
