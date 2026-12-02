"""
File browser service.

Purpose
-------
List folders for the "Browse..." dialog of the new-project form, limited to
the host folders shared with BATI Web.

Why this file exists
--------------------
The browser works with host paths (what the user sees and stores) while
reading the disk through the paths visible to this process; in Docker those
differ. Keeping that translation here leaves the HTTP route trivial.

Main entry point
----------------
``list_directory(path)``: with no path and several shared folders, a virtual
listing of those folders; otherwise the folder's entries, directories first.

Errors: ``PermissionError`` outside the shared folders or when the folder
cannot be read, ``FileNotFoundError`` if it does not exist,
``NotADirectoryError`` for files.
"""

from __future__ import annotations

import os

from ..infrastructure.host_mounts import browse_roots
from ..infrastructure.paths import (
    normalize_path,
    to_container_accessible_path,
    to_user_visible_path,
)
from ..settings import get_settings


def _is_relative_to(path: str, root: str) -> bool:
    try:
        common = os.path.commonpath([os.path.abspath(path), os.path.abspath(root)])
    except ValueError:
        return False
    return common == os.path.abspath(root)


def _browse_roots() -> list[str]:
    """
    Folders (as seen by this process) that the file browser may show.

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


def list_directory(path: str | None) -> dict:
    """Return the listing of ``path`` (a host path) for the browse dialog."""
    roots = _browse_roots()

    if not path:
        if len(roots) > 1:
            return _roots_listing(roots)
        path = roots[0]

    path = os.path.abspath(to_container_accessible_path(path))
    root = next((r for r in roots if _is_relative_to(path, r)), None)

    if root is None:
        raise PermissionError("Cannot browse outside the folders shared with BATI Web")
    if not os.path.exists(path):
        raise FileNotFoundError("Path does not exist")
    if not os.path.isdir(path):
        raise NotADirectoryError("Path is not a directory")

    try:
        entries = os.listdir(path)
    except PermissionError as exc:
        raise PermissionError("Permission denied to browse this directory") from exc

    items = []
    for entry in entries:
        if entry.startswith("."):  # hidden files
            continue
        full_path = os.path.join(path, entry)
        is_dir = os.path.isdir(full_path)
        items.append({
            "name": entry,
            "path": to_user_visible_path(full_path),
            "rel_path": normalize_path(full_path, is_dir=is_dir),
            "is_dir": is_dir,
        })

    # Directories first, then alphabetically.
    items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))

    if path == root:
        # At a shared folder's top: go back to the list of shared folders, if any.
        parent = "" if len(roots) > 1 else None
    else:
        parent = to_user_visible_path(os.path.dirname(path))

    return {
        "current_path": to_user_visible_path(path),
        "current_rel_path": normalize_path(path, is_dir=True),
        "parent_path": parent,
        "items": items,
        "is_in_workspace": True,
    }
