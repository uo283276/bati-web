import os

from fastapi import APIRouter, HTTPException, Query

from ..settings import get_settings
from ..services.workspace_service import (
    normalize_path,
    to_container_accessible_path,
    to_user_visible_path,
)

router = APIRouter()


def _is_relative_to(path: str, root: str) -> bool:
    try:
        common = os.path.commonpath([os.path.abspath(path), os.path.abspath(root)])
    except ValueError:
        return False
    return common == os.path.abspath(root)


@router.get("/list")
def list_directory(path: str | None = Query(None, description="Path to browse")):
    """List a browsable host/container directory without mounting it into BATI."""
    settings = get_settings()

    # Default to the configured browsable root.
    if not path:
        path = settings.workspace_dir

    browse_root = os.path.abspath(to_container_accessible_path(settings.workspace_dir))
    path = os.path.abspath(to_container_accessible_path(path))

    if not _is_relative_to(path, browse_root):
        raise HTTPException(status_code=403, detail="Cannot browse outside the configured workspace")

    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Path does not exist")
    if not os.path.isdir(path):
        raise HTTPException(status_code=400, detail="Path is not a directory")

    items = []
    try:
        entries = os.listdir(path)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied to browse this directory")

    for entry in entries:
        # Hide hidden files
        if entry.startswith('.'):
            continue

        full_path = os.path.join(path, entry)
        visible_path = to_user_visible_path(full_path)
        is_dir = os.path.isdir(full_path)
        rel_path = normalize_path(full_path, is_dir=is_dir)

        items.append({
            "name": entry,
            "path": visible_path,
            "rel_path": rel_path,
            "is_dir": is_dir
        })

    # Sort: directories first, then alphabetically
    items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))

    visible_path = to_user_visible_path(path)
    parent_dir = os.path.dirname(path)
    visible_parent = None
    if parent_dir != path and _is_relative_to(parent_dir, browse_root):
        visible_parent = to_user_visible_path(parent_dir)

    # Calculate if the path is inside the workspace for relative determination (informational)
    is_in_workspace = _is_relative_to(path, browse_root)

    current_rel_path = normalize_path(path, is_dir=True)

    return {
        "current_path": visible_path,
        "current_rel_path": current_rel_path,
        "parent_path": visible_parent,
        "items": items,
        "is_in_workspace": is_in_workspace
    }
