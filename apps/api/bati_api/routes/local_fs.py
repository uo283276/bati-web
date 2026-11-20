import os

from fastapi import APIRouter, HTTPException, Query

from ..settings import get_settings
from ..services.host_mounts import browse_roots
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


def _browse_roots() -> list[str]:
    """
    Folders (as seen inside bati-web) that the file browser may show.

    In Docker these are the host folders shared with BATI Web (DATA_1..DATA_5
    or the legacy single HOST_WORKSPACE); when running locally it is
    WORKSPACE_DIR.
    """
    roots = [os.path.abspath(m.container_path) for m in browse_roots()]
    return roots or [os.path.abspath(to_container_accessible_path(get_settings().workspace_dir))]


def _roots_listing(roots: list[str]) -> dict:
    """Virtual top level shown when several host folders are shared."""
    items = []
    for root in roots:
        visible = to_user_visible_path(root)
        items.append({"name": visible, "path": visible, "rel_path": "", "is_dir": True})
    return {
        "current_path": "",
        "current_rel_path": "",
        "parent_path": None,
        "items": items,
        "is_in_workspace": False,
    }


@router.get("/list")
def list_directory(path: str | None = Query(None, description="Path to browse")):
    """List a browsable host/container directory without mounting it into BATI."""
    roots = _browse_roots()

    if not path:
        if len(roots) > 1:
            return _roots_listing(roots)
        path = roots[0]

    path = os.path.abspath(to_container_accessible_path(path))
    root = next((r for r in roots if _is_relative_to(path, r)), None)

    if root is None:
        raise HTTPException(status_code=403, detail="Cannot browse outside the folders shared with BATI Web")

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
    if path == root:
        # At a shared folder's top: go back to the list of shared folders, if any.
        visible_parent = "" if len(roots) > 1 else None
    else:
        visible_parent = to_user_visible_path(parent_dir)

    return {
        "current_path": visible_path,
        "current_rel_path": normalize_path(path, is_dir=True),
        "parent_path": visible_parent,
        "items": items,
        "is_in_workspace": True,
    }
