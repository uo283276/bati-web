"""
Workspace service.

Purpose
-------
Provide a single place for:
- resolving absolute workspace paths
- creating the required folder structure
- returning canonical locations for projects, runs and BATI working folders
- managing symlinks to external folders for projects

Why this file exists
--------------------
The workspace is the persistent backbone of the application.
If path logic is scattered across routes or runner code, the application becomes
dependent on the current working directory and difficult to evolve safely.

Design note
-----------
The workspace service now supports per-project workspace roots selected by users.
Each project stores its own root and tracks external folder mounts via symlinks.
"""

from __future__ import annotations

import hashlib
import ntpath
import os
import re
from dataclasses import dataclass
from typing import Optional

from ..settings import get_settings
from .host_mounts import (
    find_by_container_path,
    find_by_display_path,
    join_path,
    running_in_docker,
)


@dataclass(frozen=True)
class WorkspacePaths:
    root: str
    projects: str


# In-memory registry: maps (workspace_root, external_folder_path) → UUID
# Used to ensure consistent UUID generation for the same external folder
_EXTERNAL_MOUNT_REGISTRY: dict[tuple[str, str], str] = {}
WINDOWS_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]|^\\\\")


def _is_windows_path(path: str) -> bool:
    return bool(WINDOWS_PATH_RE.match(path or ""))


def _norm_config_path(path: str) -> str:
    return ntpath.normpath(path) if _is_windows_path(path) else os.path.abspath(path)


def _basename(path: str) -> str:
    return ntpath.basename(path) if _is_windows_path(path) else os.path.basename(path)


def _dirname(path: str) -> str:
    return ntpath.dirname(path) if _is_windows_path(path) else os.path.dirname(path)


def _relpath(path: str, root: str) -> str:
    if _is_windows_path(path) or _is_windows_path(root):
        return ntpath.relpath(ntpath.normpath(path), ntpath.normpath(root))
    return os.path.relpath(os.path.abspath(path), os.path.abspath(root))


def _join_path(root: str, rel_path: str) -> str:
    if _is_windows_path(root):
        return ntpath.normpath(ntpath.join(root, rel_path))
    return os.path.abspath(os.path.join(root, rel_path))


def _is_relative_to(path: str, root: str) -> tuple[bool, str]:
    try:
        rel = _relpath(path, root)
    except ValueError:
        return False, ".."
    return rel == "." or not rel.startswith(".."), rel


def _generate_uuid_for_path(absolute_path: str) -> str:
    """
    Generate a stable 8-character UUID for an external folder path.
    Same absolute path always produces same UUID (within a session).
    """
    path_normalized = _norm_config_path(absolute_path)
    hash_digest = hashlib.md5(path_normalized.encode()).hexdigest()
    return hash_digest[:8]


def get_or_create_external_mount_uuid(
    workspace_root: str, external_folder_path: str
) -> str:
    """
    Register an external folder and return its stable UUID.
    If already registered, returns existing UUID.
    """
    workspace_abs = _norm_config_path(workspace_root)
    external_abs = _norm_config_path(external_folder_path)

    key = (workspace_abs, external_abs)

    if key not in _EXTERNAL_MOUNT_REGISTRY:
        _EXTERNAL_MOUNT_REGISTRY[key] = _generate_uuid_for_path(external_abs)
    
    return _EXTERNAL_MOUNT_REGISTRY[key]


def create_symlink_in_project(
    project_folder: str, symlink_name: str, target_path: str
) -> str:
    """
    Create a symlink inside a project folder pointing to an external target.
    
    Args:
        project_folder: Absolute path to {workspace_root}/projects/{project_name}/
        symlink_name: Name of symlink (e.g. 'prots_abc123')
        target_path: Absolute path to target folder
    
    Returns:
        The BATI-visible path (e.g., 'projects/myproject/prots_abc123/')
    """
    os.makedirs(project_folder, exist_ok=True)
    
    symlink_path = os.path.join(project_folder, symlink_name)
    
    # Remove existing symlink if present
    if os.path.islink(symlink_path):
        os.unlink(symlink_path)
    
    # Create symlink
    os.symlink(target_path, symlink_path)
    
    # PROJECTS_DIR is mounted into BATI as /home/test/workspace/projects, so
    # external links are always referenced through that stable container path.
    project_name = os.path.basename(os.path.normpath(project_folder))
    rel_normalized = f"projects/{project_name}/{symlink_name}"
    if not rel_normalized.endswith("/"):
        rel_normalized += "/"
    
    return rel_normalized


def get_workspace_paths() -> WorkspacePaths:
    s = get_settings()
    root = os.path.abspath(s.workspace_dir)

    return WorkspacePaths(
        root=root,
        projects=os.path.abspath(s.projects_dir),
    )


def ensure_workspace_structure() -> WorkspacePaths:
    paths = get_workspace_paths()
    os.makedirs(paths.projects, exist_ok=True)
    return paths


def to_docker_host_path(path: str) -> str:
    """
    Translate a path visible inside bati-web to the Docker daemon's bind source.

    Outside Docker (no mount table) this is the identity.
    """
    mount, rel = find_by_container_path(path)
    if mount is not None and not mount.is_volume:
        return join_path(mount.bind_source, rel)
    return _norm_config_path(path)


def bind_mount_spec(path: str) -> tuple[str, str]:
    """
    Return ``(mount_type, source)`` to mount ``path`` into a BATI container.

    ``path`` may be a user-visible host path or a path inside bati-web.
    """
    container_path = to_container_accessible_path(path)
    mount, rel = find_by_container_path(container_path)
    if mount is None:
        if running_in_docker():
            raise RuntimeError(
                f"{path} is not inside any folder shared with BATI Web. Add the "
                "folder that contains it as DATA_1..DATA_5 in your .env file and "
                "restart BATI Web (docker compose up -d)."
            )
        return "bind", _norm_config_path(path)
    if mount.is_volume:
        if rel != ".":
            raise RuntimeError(
                f"{path} is inside the Docker volume {mount.volume_name}; only the "
                "whole volume can be shared with BATI tool containers."
            )
        return "volume", mount.volume_name or mount.bind_source
    return "bind", join_path(mount.bind_source, rel)


def to_container_accessible_path(path: str) -> str:
    """Translate a user-facing host path into the path visible to bati-web."""
    if path and not _is_windows_path(path):
        mount, _ = find_by_container_path(path)
        if mount is not None:
            return os.path.normpath(os.path.abspath(path))

    mount, rel = find_by_display_path(path)
    if mount is not None:
        return join_path(mount.container_path, rel)
    return _norm_config_path(path)


def to_user_visible_path(path: str) -> str:
    """Translate a path inside bati-web back to the host path shown in the UI."""
    mount, rel = find_by_container_path(path)
    if mount is not None and not mount.is_volume:
        return join_path(mount.display_path, rel)
    return os.path.abspath(path)


def _resolve_user_visible_symlink_target(accessible_path: str) -> str | None:
    """Return a symlink target in the same path language shown to the user."""
    if not os.path.islink(accessible_path):
        return None

    link_target = os.readlink(accessible_path)
    if os.path.isabs(link_target) or _is_windows_path(link_target):
        return _norm_config_path(link_target)

    visible_link_path = to_user_visible_path(accessible_path)
    return _join_path(_dirname(visible_link_path), link_target)


def normalize_path(path: str, is_dir: bool = False) -> str:
    """
    Simple path normalization (backwards compatible).
    Convert an absolute host path to a workspace-relative path with forward slashes.
    Appends a trailing slash for directories.
    
    Note: This function does NOT handle external paths with symlinks.
    For project creation with external file support, use normalize_path_for_project().
    """
    if not path:
        return ""
    
    settings = get_settings()
    workspace_abs = os.path.abspath(settings.workspace_dir)
    target_abs = os.path.abspath(path)
    
    out_path = path
    try:
        # Check if target is inside workspace
        rel = os.path.relpath(target_abs, workspace_abs)
        if rel == ".":
            out_path = ""
        elif not rel.startswith(".."):
            out_path = rel
    except ValueError:
        pass
        
    out_path = out_path.replace("\\", "/")
    if is_dir and not out_path.endswith("/"):
        out_path += "/"
        
    return out_path


def normalize_path_for_project(
    path: str,
    workspace_root: str,
    project_folder: str,
    is_dir: bool = False,
) -> tuple[str, Optional[tuple[str, str]]]:
    """
    Normalize a path for project creation with external file support.
    
    Converts a host path to either:
    - A workspace-relative path (if inside workspace_root)
    - A symlink path (if external, with symlink created in project_folder)
    
    Args:
        path: The input path (absolute or relative)
        workspace_root: The user-selected workspace root (absolute path)
        project_folder: The project folder path (absolute): {workspace_root}/projects/{project_name}/
        is_dir: If True, ensures returned path ends with /
    
    Returns:
        (normalized_path, external_link_info)
        - normalized_path: The path as it should appear in .gt file
        - external_link_info: If path was external and symlink created, returns
                             tuple (symlink_name, real_absolute_path). Otherwise None.
    
    Raises:
        FileNotFoundError: If the path doesn't exist
        ValueError: If workspace_root or project_folder don't exist
    """
    if not path:
        return "", None
    
    workspace_root = _norm_config_path(workspace_root)
    workspace_root_accessible = to_container_accessible_path(workspace_root)
    workspace_root_real_accessible = os.path.realpath(workspace_root_accessible)
    project_folder_abs = os.path.abspath(project_folder)
    target_abs = _norm_config_path(path)
    target_accessible = to_container_accessible_path(path)
    target_exists = os.path.exists(target_accessible)
    target_lexists = os.path.lexists(target_accessible)
    symlink_target_abs = _resolve_user_visible_symlink_target(target_accessible)
    real_target_accessible = os.path.realpath(target_accessible) if target_exists else target_accessible
    real_target_abs = symlink_target_abs or to_user_visible_path(real_target_accessible)

    if not target_exists and not target_lexists:
        raise FileNotFoundError(f"Path does not exist: {path}")
    if target_lexists and not target_exists:
        raise ValueError(
            f"Path is a broken or inaccessible symlink: {path}. "
            "On Windows, select the real file or folder inside the mounted BATI workspace instead."
        )

    if not os.path.isdir(workspace_root_accessible):
        raise ValueError(f"workspace_root does not exist: {workspace_root}")
    
    # Check if target is inside workspace_root. If the selected path is a
    # symlink that resolves outside the workspace, keep the workspace-relative
    # path in the .gt file and mount the real target over that path inside the
    # BATI container. That keeps outputs such as makeblastdb indexes next to
    # the user's selected project file path.
    try:
        rel = os.path.relpath(target_accessible, workspace_root_accessible)
        real_rel_path = to_container_accessible_path(real_target_abs)
        real_rel = os.path.relpath(real_rel_path, workspace_root_real_accessible)
        target_inside_workspace = rel == "." or not rel.startswith("..")
        real_target_inside_workspace = real_rel == "." or not real_rel.startswith("..")
        if target_inside_workspace:
            normalized = "" if rel == "." else rel.replace("\\", "/")
            if is_dir and not normalized.endswith("/"):
                normalized += "/"
            if real_target_inside_workspace:
                return normalized, None
            return normalized, (normalized.rstrip("/"), real_target_abs)
    except ValueError:
        pass
    
    # Path is OUTSIDE workspace_root - create symlink
    os.makedirs(project_folder_abs, exist_ok=True)
    
    # For a file (typically the genome), link and mount its whole folder rather
    # than the file alone: BLAST indexes (.nin, .nsq, ...) live next to the
    # genome, and TBEX must reuse/write them there instead of rebuilding them
    # inside the projects folder.
    file_name = ""
    if not is_dir and os.path.isfile(real_target_accessible):
        file_name = _basename(real_target_abs)
        real_target_abs = _dirname(real_target_abs)
        real_target_accessible = os.path.dirname(real_target_accessible)
        target_abs = real_target_abs

    # Generate UUID and symlink name
    uuid = get_or_create_external_mount_uuid(workspace_root, real_target_abs)
    folder_name = _basename(target_abs.rstrip("/\\"))
    symlink_name = f"{folder_name}_{uuid}"

    # Create symlink in project folder
    symlink_rel_path = create_symlink_in_project(project_folder_abs, symlink_name, real_target_accessible)

    if file_name:
        normalized = f"{symlink_rel_path.rstrip('/')}/{file_name}"
    else:
        normalized = symlink_rel_path if is_dir else symlink_rel_path.rstrip("/")
    external_link_info = (symlink_rel_path.rstrip("/"), real_target_abs)

    return normalized, external_link_info


def resolve_path(path_value: str, workspace_root: Optional[str] = None) -> str:
    """
    Resolve a workspace-relative path back into an absolute host path.
    If the path is already absolute, it returns the normalized absolute path.
    
    Args:
        path_value: A relative path (e.g., from .gt file) or absolute path
        workspace_root: The workspace root to resolve relative to. If None, uses global WORKSPACE_DIR.
    """
    if not path_value:
        return ""
    
    if workspace_root is None:
        settings = get_settings()
        workspace_root = os.path.abspath(settings.workspace_dir)
    else:
        workspace_root = to_container_accessible_path(workspace_root)
        
    if os.path.isabs(path_value):
        return os.path.normpath(to_container_accessible_path(path_value))

    clean_rel = path_value.replace("\\", "/").lstrip("/")
    if clean_rel == "projects" or clean_rel.startswith("projects/"):
        paths = get_workspace_paths()
        suffix = clean_rel.removeprefix("projects").lstrip("/")
        projects_path = os.path.normpath(os.path.join(paths.projects, suffix))
        if os.path.lexists(projects_path):
            return os.path.realpath(projects_path)

    return os.path.normpath(os.path.join(workspace_root, path_value))


def get_all_external_mounts(workspace_root: str) -> dict[str, str]:
    """
    Get all external mounts registered for a specific workspace root.
    
    Returns:
        dict mapping UUID → absolute path
    """
    workspace_abs = _norm_config_path(workspace_root)
    result = {}
    
    for (ws_root, ext_path), uuid in _EXTERNAL_MOUNT_REGISTRY.items():
        if ws_root == workspace_abs:
            result[uuid] = ext_path
    
    return result


def cleanup_external_mount_symlinks(project_folder: str) -> None:
    """
    Remove all symlinks in a project folder.
    Call this when a project is deleted.
    """
    if not os.path.isdir(project_folder):
        return
    
    for entry in os.listdir(project_folder):
        entry_path = os.path.join(project_folder, entry)
        if os.path.islink(entry_path):
            os.unlink(entry_path)
    
    # Remove project folder if now empty
    try:
        if not os.listdir(project_folder):
            os.rmdir(project_folder)
    except OSError:
        pass  # Folder not empty or other error


def to_container_path(
    rel_path: str,
    workspace_root: Optional[str] = None,
    external_mounts: Optional[dict[str, str]] = None,
) -> str:
    """
    Convert a workspace-relative path to its absolute path inside the Docker container.
    
    Docker setup:
    - workspace_root is mounted at /home/test/workspace
    - external folders are mounted at /home/test/external/{uuid}/
    
    Args:
        rel_path: Path relative to workspace_root (may be a symlink like 'projects/myproj/prots_abc123/')
        workspace_root: The workspace root (absolute). If None, uses global WORKSPACE_DIR.
        external_mounts: dict mapping UUID → absolute path (for resolving external mounts)
    
    Returns:
        Absolute path inside container
    """
    if not rel_path:
        return ""
    
    if workspace_root is None:
        settings = get_settings()
        workspace_root = os.path.abspath(settings.workspace_dir)
    else:
        workspace_root = to_container_accessible_path(workspace_root)
    
    # Clean up the path
    clean_rel = rel_path.replace("\\", "/").lstrip("/")
    external_key = clean_rel.rstrip("/")
    if external_mounts and external_key in external_mounts:
        return f"/home/test/workspace/{clean_rel}"
    
    # Check if this path contains a symlink to an external folder
    # Symlinks are in pattern: projects/{project_name}/{symlink_name}_{uuid}/
    # We need to check if it's a symlink and resolve it
    
    # First, try to resolve it as a regular workspace path
    host_path = os.path.join(workspace_root, clean_rel)
    
    # If it's a symlink, resolve to the target and find matching external mount
    if os.path.islink(host_path):
        target = os.path.realpath(host_path)
        if external_mounts:
            for uuid, ext_path in external_mounts.items():
                if target.startswith(os.path.normpath(ext_path)):
                    # This is an external mount - use container path
                    relative_within_external = os.path.relpath(target, ext_path)
                    return f"/home/test/external/{uuid}/{relative_within_external}".replace("\\", "/")
    
    # Regular workspace path
    return f"/home/test/workspace/{clean_rel}"
