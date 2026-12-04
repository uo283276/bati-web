"""
Project registry.

Purpose
-------
Know which projects exist and where each project's files live: the ``.gt``
file, the metadata sidecar (``<name>.json``) and the workflow state
(``<name>.state.json``), all inside ``PROJECTS_DIR``.

Why this file exists
--------------------
``index.json`` is the single source of truth for project discovery. It stores
paths in a portable form (relative to the projects folder), so the same
projects folder works in local mode, in Docker and on another machine. This
module also migrates older layouts:

- registry version 1 (absolute paths written by another setup);
- projects created before the registry existed (bare ``.gt``/``.json`` files);
- external-folder symlinks that point at the other mode's paths.

It also stores the multi-genome groups (``"groups"`` in ``index.json``): a
group is a project with several genomes, and each genome is an ordinary BATI
project listed under ``"projects"`` (see ``multigenome_service``).

Main entry points
-----------------
``list_gt_projects``, ``get_project_record``, ``get_project_gt_path``,
``get_project_metadata_path``, ``get_project_state_file_path``,
``register_project``, ``remove_project_from_registry``,
``list_group_records``, ``get_group_record``, ``save_group_record``,
``find_group_of_project``.
"""

from __future__ import annotations

import json
import ntpath
import os
import shutil
from datetime import datetime, timezone

from ..infrastructure.host_mounts import is_windows_path
from ..infrastructure.paths import (
    ensure_workspace_structure,
    to_container_accessible_path,
    to_user_visible_path,
)
from .validation import validate_project_name


PROJECT_REGISTRY_FILENAME = "index.json"
REGISTRY_VERSION = 2


def get_project_registry_path() -> str:
    """Return the fixed projects-info registry that maps project names to real paths."""
    paths = ensure_workspace_structure()
    return os.path.join(paths.projects, PROJECT_REGISTRY_FILENAME)


def now_iso() -> str:
    """Current UTC time in ISO format (for ``created_at`` / ``updated_at``)."""
    return datetime.now(timezone.utc).isoformat()


# Registry records store paths in a portable form so the same projects folder
# works in local mode, in Docker and after DATA_n folders are renumbered:
# - files inside the projects folder: relative to it (normally the bare name);
# - anything else: the host path the user sees (translated on read).
_RECORD_PATH_FIELDS = ("gt_path", "metadata_path", "state_path")


def _portable_registry_path(path: str) -> str:
    projects_dir = os.path.abspath(ensure_workspace_structure().projects)
    path_abs = os.path.abspath(path)
    rel = os.path.relpath(path_abs, projects_dir)
    if rel != ".." and not rel.startswith(".." + os.sep):
        return rel.replace(os.sep, "/")
    return to_user_visible_path(path_abs)


def _resolve_registry_path(value: str) -> str:
    if os.path.isabs(value) or is_windows_path(value):
        return os.path.normpath(to_container_accessible_path(value))
    return os.path.normpath(os.path.join(ensure_workspace_structure().projects, value))


def _migrate_v1_registry_path(value: str) -> str:
    """Turn an absolute v1 path into a portable one.

    v1 stored the path as seen by whichever process wrote it (a Mac path in
    local mode, ``/workspace/...`` or ``/bati-projects/...`` in Docker). The
    sidecars always live in the projects folder, so a file of that name there
    wins; otherwise keep the (legacy, external) path in host form.
    """
    if not isinstance(value, str) or not value:
        return value
    local_copy = os.path.join(ensure_workspace_structure().projects, ntpath.basename(value))
    if os.path.exists(local_copy):
        return os.path.basename(local_copy)
    accessible = to_container_accessible_path(value)
    if os.path.exists(accessible):
        return _portable_registry_path(accessible)
    return value


def _read_project_registry() -> dict:
    path = get_project_registry_path()
    if not os.path.exists(path):
        registry = {"version": REGISTRY_VERSION, "projects": {}}
        _write_project_registry(registry)
        return registry

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError:
        return {"version": REGISTRY_VERSION, "projects": {}}

    if not isinstance(data, dict):
        return {"version": REGISTRY_VERSION, "projects": {}}

    projects = data.get("projects")
    if not isinstance(projects, dict):
        data["projects"] = {}

    if data.get("version", 1) < REGISTRY_VERSION:
        for record in data["projects"].values():
            if isinstance(record, dict):
                for field in _RECORD_PATH_FIELDS:
                    if field in record:
                        record[field] = _migrate_v1_registry_path(record[field])
        data["version"] = REGISTRY_VERSION
        _write_project_registry(data)

    return data


def _write_project_registry(registry: dict) -> None:
    path = get_project_registry_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(registry, f, indent=2)
        f.write("\n")


def make_project_record(
    *,
    name: str,
    workspace_root: str,
    gt_path: str,
    metadata_path: str,
    state_path: str,
    created_at: str | None = None,
) -> dict[str, str]:
    """Build a registry entry with paths in portable form."""
    now = now_iso()
    return {
        "name": validate_project_name(name),
        "workspace_root": to_user_visible_path(to_container_accessible_path(workspace_root)),
        "gt_path": _portable_registry_path(gt_path),
        "metadata_path": _portable_registry_path(metadata_path),
        "state_path": _portable_registry_path(state_path),
        "created_at": created_at or now,
        "updated_at": now,
    }


def _resolved_record(record: dict) -> dict:
    """Return a registry record with its paths usable by this process."""
    resolved = dict(record)
    for field in _RECORD_PATH_FIELDS:
        value = record.get(field)
        if isinstance(value, str) and value:
            resolved[field] = _resolve_registry_path(value)
    return resolved


def register_project(record: dict[str, str]) -> None:
    """Add or replace a project in ``index.json`` (keeps its original ``created_at``)."""
    registry = _read_project_registry()
    projects = registry.setdefault("projects", {})
    existing = projects.get(record["name"])
    if isinstance(existing, dict) and existing.get("created_at"):
        record["created_at"] = existing["created_at"]
    projects[record["name"]] = record
    _write_project_registry(registry)


def remove_project_from_registry(project_name: str) -> None:
    """Remove a project from ``index.json``."""
    name = validate_project_name(project_name)
    registry = _read_project_registry()
    projects = registry.setdefault("projects", {})
    projects.pop(name, None)
    _write_project_registry(registry)


def _record_gt_exists(record: dict) -> bool:
    gt_path = record.get("gt_path")
    return isinstance(gt_path, str) and bool(gt_path) and os.path.exists(_resolve_registry_path(gt_path))


_REPAIRED_LINKS: set[str] = set()


def _repair_external_links(name: str, record: dict) -> None:
    """Point a project's external-folder symlinks at this process's view of them.

    The links live in ``projects/<name>/`` and point at absolute paths, which
    differ between local mode (``/Volumes/Genomes``) and Docker
    (``/data/2``). ``external_links`` in the metadata keeps the host path, so
    the link can be rebuilt. Done once per project and process.
    """
    if name in _REPAIRED_LINKS:
        return
    _REPAIRED_LINKS.add(name)
    try:
        with open(_resolve_registry_path(record["metadata_path"]), "r", encoding="utf-8") as f:
            links = (json.load(f) or {}).get("external_links") or {}
    except (OSError, json.JSONDecodeError, AttributeError, KeyError):
        return

    projects_dir = ensure_workspace_structure().projects
    for key, host_path in links.items():
        if not (isinstance(key, str) and key.startswith("projects/") and isinstance(host_path, str)):
            continue
        link = os.path.join(projects_dir, key.removeprefix("projects/"))
        target = to_container_accessible_path(host_path)
        if not os.path.exists(target):
            continue  # folder not shared right now; leave the link alone
        if os.path.islink(link):
            if os.readlink(link) == target:
                continue
            os.unlink(link)
        elif os.path.lexists(link):
            continue
        os.makedirs(os.path.dirname(link), exist_ok=True)
        os.symlink(target, link)


def get_project_record(project_name: str) -> dict[str, str] | None:
    """Return registry data for a project (paths resolved), migrating legacy files if needed."""
    name = validate_project_name(project_name)
    registry = _read_project_registry()
    record = registry.get("projects", {}).get(name)
    if isinstance(record, dict) and record.get("gt_path"):
        if _record_gt_exists(record):
            _repair_external_links(name, record)
            return _resolved_record(record)
        remove_project_from_registry(name)

    record = _migrate_legacy_project_to_registry(name)
    return _resolved_record(record) if record else None


def list_gt_projects() -> list[str]:
    """
    List known projects as `.gt` filenames.

    The fixed projects-info directory's `index.json` registry owns discovery.
    Legacy `.gt` or metadata files are migrated into that registry on read.
    """
    project_names: set[str] = set()
    registry = _read_project_registry()

    registry_changed = False
    projects = registry.setdefault("projects", {})

    for name, record in list(projects.items()):
        if isinstance(record, dict) and _record_gt_exists(record):
            project_names.add(validate_project_name(name))
        else:
            projects.pop(name, None)
            registry_changed = True

    if registry_changed:
        _write_project_registry(registry)

    paths = ensure_workspace_structure()
    for filename in os.listdir(paths.projects):
        if filename == PROJECT_REGISTRY_FILENAME:
            continue
        if filename.endswith(".gt"):
            candidate = filename[:-3]
        elif filename.endswith(".json") and not filename.endswith(".state.json"):
            candidate = filename[:-5]
        else:
            continue
        if candidate in project_names:
            continue
        try:
            record = _migrate_legacy_project_to_registry(candidate)
        except ValueError:  # not a valid project name (stray file)
            continue
        if record:
            project_names.add(record["name"])

    return [f"{name}.gt" for name in sorted(project_names)]


def _legacy_index_metadata_path(project_name: str) -> str:
    """Return the old metadata location in the default discovery index."""
    name = validate_project_name(project_name)
    paths = ensure_workspace_structure()
    return os.path.join(paths.projects, f"{name}.json")


def _load_legacy_index_metadata(project_name: str) -> dict | None:
    path = _legacy_index_metadata_path(project_name)
    if not os.path.exists(path):
        return None

    try:
        with open(path, "r", encoding="utf-8") as f:
            metadata = json.load(f)
    except json.JSONDecodeError:
        return None

    return metadata if isinstance(metadata, dict) else None


def _migrate_legacy_project_to_registry(project_name: str) -> dict[str, str] | None:
    """Register projects created before the fixed projects-info registry existed."""
    name = validate_project_name(project_name)
    paths = ensure_workspace_structure()
    metadata = _load_legacy_index_metadata(name) or {}

    workspace_root = metadata.get("workspace_root")
    if isinstance(workspace_root, str) and workspace_root:
        workspace_root = to_user_visible_path(to_container_accessible_path(workspace_root))
    else:
        workspace_root = paths.root

    actual_projects_dir = paths.projects
    actual_gt = os.path.join(actual_projects_dir, f"{name}.gt")

    workspace_root_accessible = to_container_accessible_path(workspace_root)
    legacy_workspace_gt = os.path.join(workspace_root_accessible, "projects", f"{name}.gt")
    indexed_gt = os.path.join(paths.projects, f"{name}.gt")
    if not os.path.exists(actual_gt) and os.path.exists(legacy_workspace_gt):
        actual_gt = legacy_workspace_gt
        actual_projects_dir = os.path.dirname(actual_gt)
    elif not os.path.exists(actual_gt) and os.path.lexists(indexed_gt):
        actual_gt = os.path.realpath(indexed_gt)
        actual_projects_dir = os.path.dirname(actual_gt)

    if not os.path.exists(actual_gt):
        return None

    # Keep project-owned sidecars next to the external `.gt`; old copies may
    # remain in the discovery index, but future reads/writes use registry paths.
    try:
        os.makedirs(actual_projects_dir, exist_ok=True)
        for suffix in (".json", ".state.json"):
            old_path = os.path.join(paths.projects, f"{name}{suffix}")
            new_path = os.path.join(actual_projects_dir, f"{name}{suffix}")
            if os.path.exists(old_path) and not os.path.exists(new_path):
                shutil.copy2(old_path, new_path)
    except OSError:
        pass

    metadata_path = os.path.join(actual_projects_dir, f"{name}.json")
    state_path = os.path.join(actual_projects_dir, f"{name}.state.json")
    record = make_project_record(
        name=name,
        workspace_root=workspace_root,
        gt_path=actual_gt,
        metadata_path=metadata_path,
        state_path=state_path,
    )
    register_project(record)
    return record


# ── multi-genome groups ──────────────────────────────────────────────────────
# Stored as {"groups": {name: record}} next to "projects" in index.json. The
# record holds host paths and project names only, so it stays portable.

def list_group_records() -> dict[str, dict]:
    """All multi-genome groups by name."""
    groups = _read_project_registry().get("groups")
    if not isinstance(groups, dict):
        return {}
    return {name: rec for name, rec in groups.items() if isinstance(rec, dict)}


def get_group_record(group_name: str) -> dict | None:
    """One group's record, or None."""
    return list_group_records().get(validate_project_name(group_name))


def save_group_record(record: dict) -> None:
    """Add or replace a group in ``index.json``."""
    registry = _read_project_registry()
    groups = registry.get("groups")
    if not isinstance(groups, dict):
        groups = registry["groups"] = {}
    record["updated_at"] = now_iso()
    record.setdefault("created_at", record["updated_at"])
    groups[validate_project_name(record["name"])] = record
    _write_project_registry(registry)


def remove_group_record(group_name: str) -> None:
    """Remove a group (its genome projects are left alone)."""
    registry = _read_project_registry()
    groups = registry.get("groups")
    if isinstance(groups, dict) and groups.pop(group_name, None) is not None:
        _write_project_registry(registry)


def find_group_of_project(project_name: str) -> tuple[dict, str] | None:
    """``(group record, genome label)`` for a genome project, or None."""
    for record in list_group_records().values():
        for genome in record.get("genomes") or []:
            if isinstance(genome, dict) and genome.get("project") == project_name:
                return record, str(genome.get("label", ""))
    return None


def get_project_gt_path(project_name: str) -> str:
    """Return the real `.gt` path for a project, honoring per-project roots."""
    name = validate_project_name(project_name)

    record = get_project_record(name)
    if record:
        return record["gt_path"]

    paths = ensure_workspace_structure()
    indexed_path = os.path.join(paths.projects, f"{name}.gt")
    if os.path.lexists(indexed_path):
        return os.path.realpath(indexed_path)

    metadata = _load_legacy_index_metadata(name)
    if metadata:
        workspace_root = metadata.get("workspace_root")
        if isinstance(workspace_root, str) and workspace_root:
            workspace_root_accessible = to_container_accessible_path(workspace_root)
            actual_path = os.path.join(workspace_root_accessible, "projects", f"{name}.gt")
            if os.path.exists(actual_path):
                return actual_path

    return indexed_path


def get_project_metadata_path(project_name: str) -> str:
    """Get path to project metadata `.json` next to the real project `.gt`."""
    name = validate_project_name(project_name)
    record = get_project_record(name)
    if record:
        return record["metadata_path"]

    legacy_path = _legacy_index_metadata_path(name)
    if os.path.exists(legacy_path):
        return legacy_path

    gt_path = get_project_gt_path(name)
    return os.path.join(os.path.dirname(gt_path), f"{name}.json")


def get_project_state_file_path(project_name: str) -> str:
    """Get path to workflow state from the registry."""
    name = validate_project_name(project_name)
    record = get_project_record(name)
    if record:
        return record["state_path"]

    gt_path = get_project_gt_path(name)
    return os.path.join(os.path.dirname(gt_path), f"{name}.state.json")
