"""
Project service.

Purpose
-------
Manage BATI project definitions stored as `.gt` files and small auxiliary
metadata files.

Why this file exists
--------------------
The HTTP layer should not know how project files are structured on disk or how
a `.gt` file is assembled. This service isolates project-specific filesystem
logic and makes future changes safer.

Current responsibilities
------------------------
- validate project names
- list existing `.gt` projects
- create new `.gt` project files with workspace root support
- maintain the app-level project registry
- store lightweight project metadata (workspace root, external links)
- manage external file symlinks for projects
"""

from __future__ import annotations

import json
import ntpath
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from dataclasses import dataclass

from .host_mounts import is_windows_path
from .workspace_service import (
    ensure_workspace_structure,
    normalize_path_for_project,
    cleanup_external_mount_symlinks,
    resolve_path,
    to_container_accessible_path,
    to_user_visible_path,
)

PROJECT_REGISTRY_FILENAME = "index.json"
REGISTRY_VERSION = 2


@dataclass(frozen=True)
class ProjectCreateInput:
    project_name: str
    workspace_root: str  # NEW: User-selected workspace root (required)
    results_path: str
    tbn_path: str
    prots_path: str
    aa_ext: str
    nucs_path: str
    nt_ext: str
    dbpath: str


def validate_project_name(name: str) -> str:
    name = name.strip()
    if name.endswith(".gt"):
        name = name[:-3]
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
        raise ValueError("Invalid project name. Use letters, numbers, _, ., - (max 64).")
    return name


def validate_gene_name(name: str) -> str:
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name):
        raise ValueError("Invalid gene name. Use letters, numbers, _, ., - (max 128).")
    return name


def validate_workspace_root(workspace_root: str) -> str:
    """Validate that workspace_root is an absolute path and exists."""
    accessible_path = to_container_accessible_path(workspace_root)
    if not os.path.isdir(accessible_path):
        raise ValueError(f"workspace_root must be an existing directory: {workspace_root}")
    return to_user_visible_path(accessible_path)


def get_project_registry_path() -> str:
    """Return the fixed projects-info registry that maps project names to real paths."""
    paths = ensure_workspace_structure()
    return os.path.join(paths.projects, PROJECT_REGISTRY_FILENAME)


def _now_iso() -> str:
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


def _project_record(
    *,
    name: str,
    workspace_root: str,
    gt_path: str,
    metadata_path: str,
    state_path: str,
    created_at: str | None = None,
) -> dict[str, str]:
    now = _now_iso()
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


def _register_project(record: dict[str, str]) -> None:
    registry = _read_project_registry()
    projects = registry.setdefault("projects", {})
    existing = projects.get(record["name"])
    if isinstance(existing, dict) and existing.get("created_at"):
        record["created_at"] = existing["created_at"]
    projects[record["name"]] = record
    _write_project_registry(registry)


def _remove_project_from_registry(project_name: str) -> None:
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
        _remove_project_from_registry(name)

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
    record = _project_record(
        name=name,
        workspace_root=workspace_root,
        gt_path=actual_gt,
        metadata_path=metadata_path,
        state_path=state_path,
    )
    _register_project(record)
    return record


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


def get_project_metadata(project_name: str) -> dict:
    """
    Load project metadata (workspace root, external links, etc).
    """
    meta_path = get_project_metadata_path(project_name)
    if not os.path.exists(meta_path):
        raise FileNotFoundError(f"Project metadata not found: {meta_path}")
    
    with open(meta_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_project_metadata(project_name: str, metadata: dict) -> None:
    """Persist the project sidecar JSON next to the registry-owned `.gt` file."""
    meta_path = get_project_metadata_path(project_name)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
        f.write("\n")


def list_project_notes(project_name: str) -> list[dict[str, str]]:
    """Return sanitized sticky-note metadata for the project dashboard."""
    metadata = get_project_metadata(project_name)
    notes = metadata.get("project_notes", [])
    if not isinstance(notes, list):
        return []

    clean_notes = []
    for note in notes:
        if not isinstance(note, dict):
            continue
        note_id = note.get("id")
        text = note.get("text")
        if isinstance(note_id, str) and isinstance(text, str):
            clean_notes.append({
                "id": note_id,
                "text": text,
                "created_at": str(note.get("created_at", "")),
                "updated_at": str(note.get("updated_at", "")),
            })
    return clean_notes


def add_project_note(project_name: str, text: str) -> dict[str, str]:
    """Append a short user note to the project metadata sidecar."""
    text = text.strip()
    if not text:
        raise ValueError("Note cannot be empty.")
    if len(text) > 1000:
        raise ValueError("Note is too long. Keep notes under 1000 characters.")

    metadata = get_project_metadata(project_name)
    notes = list_project_notes(project_name)
    now = _now_iso()
    note = {
        "id": uuid.uuid4().hex[:12],
        "text": text,
        "created_at": now,
        "updated_at": now,
    }
    notes.append(note)
    metadata["project_notes"] = notes
    _write_project_metadata(project_name, metadata)
    return note


def delete_project_note(project_name: str, note_id: str) -> None:
    """Remove a project note by id, raising KeyError if the note is unknown."""
    metadata = get_project_metadata(project_name)
    notes = list_project_notes(project_name)
    remaining = [note for note in notes if note.get("id") != note_id]
    if len(remaining) == len(notes):
        raise KeyError(f"Note not found: {note_id}")
    metadata["project_notes"] = remaining
    _write_project_metadata(project_name, metadata)


def _replace_gene_text(path: str, old_gene_name: str, new_gene_name: str) -> None:
    """Replace a gene label inside small BATI text outputs."""
    if not os.path.exists(path) or os.path.isdir(path):
        return

    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        return

    if new_gene_name.startswith(old_gene_name):
        suffix = re.escape(new_gene_name[len(old_gene_name):])
        updated = re.sub(
            rf"{re.escape(old_gene_name)}(?!{suffix})",
            new_gene_name,
            content,
        )
    else:
        updated = content.replace(old_gene_name, new_gene_name)
    if updated == content:
        return

    with open(path, "w", encoding="utf-8") as f:
        f.write(updated)


def _rename_if_present(src: str, dst: str) -> bool:
    if not os.path.exists(src):
        return False
    if os.path.exists(dst):
        raise FileExistsError(f"Cannot rename {src}; destination already exists: {dst}")
    os.rename(src, dst)
    return True


def _rewrite_gene_paths(value, old_gene_name: str, new_gene_name: str):
    if isinstance(value, str):
        if new_gene_name in value:
            return value
        return value.replace(old_gene_name, new_gene_name)
    if isinstance(value, list):
        return [_rewrite_gene_paths(item, old_gene_name, new_gene_name) for item in value]
    if isinstance(value, dict):
        return {
            key: _rewrite_gene_paths(item, old_gene_name, new_gene_name)
            for key, item in value.items()
        }
    return value


def _renamed_gene_filename(filename: str, old_gene_name: str, new_gene_name: str) -> str:
    if filename.startswith(new_gene_name):
        return filename
    if filename.startswith(old_gene_name):
        return f"{new_gene_name}{filename[len(old_gene_name):]}"
    return filename


def rename_project_gene(project_name: str, old_gene_name: str, new_gene_name: str) -> dict[str, str]:
    """
    Rename a gene across BATI inputs, generated outputs and web workflow state.

    The function also repairs a common manual partial rename where the result
    folder was renamed but the files inside it still use the old gene name.
    """
    name = validate_project_name(project_name)
    old_gene = validate_gene_name(old_gene_name)
    new_gene = validate_gene_name(new_gene_name)
    if old_gene == new_gene:
        raise ValueError("The new gene name is the same as the current name.")

    from .gt_service import read_gt

    gt = read_gt(name)
    metadata = get_project_metadata(name)
    workspace_root = metadata.get("workspace_root")

    tbn_dir = resolve_path(gt["tbnpath"], workspace_root=workspace_root)
    prots_dir = resolve_path(gt["ppath"], workspace_root=workspace_root)
    results_dir = resolve_path(gt["basepath"], workspace_root=workspace_root)
    aa_ext = gt.get("aa_ext", "aa")
    nt_ext = gt.get("nt_ext", "nt")
    nucs_dir = resolve_path(gt.get("npath", ""), workspace_root=workspace_root) if gt.get("npath") else ""

    old_tbn = os.path.join(tbn_dir, f"{old_gene}.tbn")
    new_tbn = os.path.join(tbn_dir, f"{new_gene}.tbn")
    old_prot = os.path.join(prots_dir, f"{old_gene}.{aa_ext}")
    new_prot = os.path.join(prots_dir, f"{new_gene}.{aa_ext}")
    old_nuc = os.path.join(nucs_dir, f"{old_gene}.{nt_ext}") if nucs_dir else ""
    new_nuc = os.path.join(nucs_dir, f"{new_gene}.{nt_ext}") if nucs_dir else ""

    old_result_dir = os.path.join(results_dir, old_gene)
    new_result_dir = os.path.join(results_dir, new_gene)

    if not any(os.path.exists(path) for path in (old_tbn, old_prot, old_result_dir, new_result_dir)):
        raise FileNotFoundError(f"Gene '{old_gene}' was not found in project '{name}'.")
    if os.path.exists(new_tbn) or os.path.exists(new_prot) or (new_nuc and os.path.exists(new_nuc)):
        raise FileExistsError(f"Gene '{new_gene}' already exists in project inputs.")
    if os.path.exists(new_result_dir) and os.path.exists(old_result_dir):
        raise FileExistsError(f"Both old and new result folders exist for '{old_gene}' and '{new_gene}'.")

    _rename_if_present(old_tbn, new_tbn)
    _rename_if_present(old_prot, new_prot)
    if old_nuc and new_nuc:
        _rename_if_present(old_nuc, new_nuc)
    if os.path.exists(old_result_dir):
        _rename_if_present(old_result_dir, new_result_dir)

    active_result_dir = new_result_dir if os.path.exists(new_result_dir) else old_result_dir
    for folder in (tbn_dir, prots_dir, nucs_dir, active_result_dir):
        if not folder or not os.path.isdir(folder):
            continue
        for root, _, filenames in os.walk(folder):
            for filename in filenames:
                old_path = os.path.join(root, filename)
                new_filename = _renamed_gene_filename(filename, old_gene, new_gene)
                new_path = os.path.join(root, new_filename)
                if new_path != old_path:
                    if os.path.exists(new_path):
                        raise FileExistsError(f"Cannot rename {old_path}; destination already exists: {new_path}")
                    os.rename(old_path, new_path)
                    old_path = new_path
                _replace_gene_text(old_path, old_gene, new_gene)

    # Rename used-hit labels in other TBN/result files so downstream BGmix
    # annotations continue to point to the renamed accepted gene.
    for folder in (tbn_dir, results_dir):
        if not os.path.isdir(folder):
            continue
        for root, _, filenames in os.walk(folder):
            for filename in filenames:
                if filename.endswith((".tbn", ".txt", ".html", ".xml", ".gff", ".seq", f".{aa_ext}")):
                    _replace_gene_text(os.path.join(root, filename), old_gene, new_gene)

    state_path = get_project_state_file_path(name)
    if os.path.exists(state_path):
        with open(state_path, "r", encoding="utf-8") as f:
            state = json.load(f)
        genes = state.setdefault("genes", {})
        if old_gene in genes:
            if new_gene in genes:
                raise FileExistsError(f"Gene '{new_gene}' already exists in project state.")
            genes[new_gene] = _rewrite_gene_paths(genes.pop(old_gene), old_gene, new_gene)
        else:
            state = _rewrite_gene_paths(state, old_gene, new_gene)
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
            f.write("\n")

    duplicate_genes = metadata.get("duplicate_genes")
    if isinstance(duplicate_genes, dict) and old_gene in duplicate_genes:
        duplicate_genes[new_gene] = duplicate_genes.pop(old_gene)
        metadata["duplicate_genes"] = duplicate_genes
        _write_project_metadata(name, metadata)

    return {
        "project_name": name,
        "old_gene_name": old_gene,
        "new_gene_name": new_gene,
        "results_dir": active_result_dir,
    }


def _ensure_initial_project_state(project_name: str) -> str:
    """Create the workflow-state file at project creation time if needed."""
    name = validate_project_name(project_name)
    state_path = get_project_state_file_path(name)

    if not os.path.exists(state_path):
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump({"project_name": name, "genes": {}}, f, indent=2)
            f.write("\n")

    return state_path


def _normalize_project_path(
    label: str,
    path: str,
    workspace_root: str,
    project_folder: str,
    *,
    is_dir: bool,
) -> tuple[str, tuple[str, str] | None]:
    try:
        return normalize_path_for_project(path, workspace_root, project_folder, is_dir=is_dir)
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc
    except FileNotFoundError as exc:
        raise ValueError(f"{label} was not found or is not mounted in BATI Web: {path}") from exc
    except PermissionError as exc:
        raise ValueError(f"{label} cannot be read by BATI Web: {path}") from exc
    except OSError as exc:
        raise ValueError(f"{label} cannot be accessed by BATI Web: {path} ({exc})") from exc


def create_gt_project(data: ProjectCreateInput) -> dict:
    """
    Create a new .gt project file with workspace root support.
    
    Returns:
        Dictionary with keys: gt_path, json_path, workspace_root, external_links
    """
    name = validate_project_name(data.project_name)
    workspace_root = validate_workspace_root(data.workspace_root)
    paths = ensure_workspace_structure()
    
    if get_project_record(name):
        raise FileExistsError(f"Project {name} already exists in project registry.")
    
    # BATI project definitions are app metadata, so they always live in the
    # fixed projects-info directory. User documents remain in workspace_root or
    # in individually mounted external locations.
    gt_path_actual = os.path.join(paths.projects, f"{name}.gt")
    os.makedirs(os.path.dirname(gt_path_actual), exist_ok=True)
    
    if os.path.exists(gt_path_actual):
        raise FileExistsError(f"Project {name} already exists in the BATI projects folder.")
    meta_path_actual = os.path.join(paths.projects, f"{name}.json")
    if os.path.exists(meta_path_actual):
        raise FileExistsError(f"Project {name} metadata already exists in the BATI projects folder.")
    state_path_actual = os.path.join(paths.projects, f"{name}.state.json")
    if os.path.exists(state_path_actual):
        raise FileExistsError(f"Project {name} workflow state already exists in the BATI projects folder.")
    
    # Project folder for symlinks
    project_folder = os.path.join(paths.projects, name)
    
    # Normalize paths with symlink support
    # Returns: (normalized_path, external_link_info) where external_link_info = (symlink_name, real_path)
    res_path, res_external = _normalize_project_path(
        "Results folder", data.results_path, workspace_root, project_folder, is_dir=True
    )
    tbn_path, tbn_external = _normalize_project_path(
        "tblastn folder", data.tbn_path, workspace_root, project_folder, is_dir=True
    )
    prots_path, prots_external = _normalize_project_path(
        "Protein sequences folder", data.prots_path, workspace_root, project_folder, is_dir=True
    )
    nucs_path, nucs_external = _normalize_project_path(
        "Nucleotide sequences folder", data.nucs_path, workspace_root, project_folder, is_dir=True
    ) if data.nucs_path else ("", None)
    db_path, db_external = _normalize_project_path(
        "Database path", data.dbpath, workspace_root, project_folder, is_dir=False
    )
    
    # Collect external links
    external_links = {}
    for symlink_info in [res_external, tbn_external, prots_external, nucs_external, db_external]:
        if symlink_info:
            mount_key, real_path = symlink_info
            external_links[mount_key] = real_path
    
    # Write .gt file
    gt_lines = [
        f"ppath={prots_path}",
        f"nt_ext={data.nt_ext}",
        f"tbnpath={tbn_path}",
        f"aa_ext={data.aa_ext}",
        f"npath={nucs_path}",
        f"dbpath={db_path}",
        f"basepath={res_path}",
    ]
    
    with open(gt_path_actual, "w", encoding="utf-8") as f:
        f.write("\n".join(gt_lines) + "\n")
    
    meta = {
        "project_name": name,
        "workspace_root": workspace_root,
        "results_path": res_path,
        "external_links": external_links,
    }
    
    with open(meta_path_actual, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")

    state_path_actual = os.path.join(paths.projects, f"{name}.state.json")
    _register_project(
        _project_record(
            name=name,
            workspace_root=workspace_root,
            gt_path=gt_path_actual,
            metadata_path=meta_path_actual,
            state_path=state_path_actual,
        )
    )
    state_path = _ensure_initial_project_state(name)
    
    return {
        "gt_path": gt_path_actual,
        "json_path": meta_path_actual,
        "state_path": state_path,
        "workspace_root": workspace_root,
        "external_links": external_links,
    }


def delete_gt_project(project_name: str) -> None:
    """
    Delete a project and clean up its resources.
    """
    project_name = validate_project_name(project_name)
    record = get_project_record(project_name)
    # Load metadata to find workspace_root
    try:
        metadata = get_project_metadata(project_name)
        workspace_root = metadata.get("workspace_root")
    except (FileNotFoundError, json.JSONDecodeError):
        workspace_root = record.get("workspace_root") if record else None
    
    # Clean up .gt file in actual workspace_root
    if record:
        gt_path_actual = record["gt_path"]
        if os.path.exists(gt_path_actual):
            os.unlink(gt_path_actual)

        for sidecar_path in (record["metadata_path"], record["state_path"]):
            if os.path.exists(sidecar_path):
                os.unlink(sidecar_path)
    elif workspace_root:
        paths = ensure_workspace_structure()
        gt_path_actual = os.path.join(paths.projects, f"{project_name}.gt")
        if os.path.exists(gt_path_actual):
            os.unlink(gt_path_actual)

        # Clean up symlinks in project folder
        project_folder = os.path.join(paths.projects, project_name)
        cleanup_external_mount_symlinks(project_folder)

    paths = ensure_workspace_structure()
    project_folder = os.path.join(paths.projects, project_name)
    cleanup_external_mount_symlinks(project_folder)
    
    _remove_project_from_registry(project_name)

    # Clean up old discovery files from pre-registry versions.
    meta_path_global = os.path.join(paths.projects, f"{project_name}.json")
    if os.path.exists(meta_path_global):
        os.unlink(meta_path_global)

    state_path_global = os.path.join(paths.projects, f"{project_name}.state.json")
    if os.path.exists(state_path_global):
        os.unlink(state_path_global)
    
    gt_path_global = os.path.join(paths.projects, f"{project_name}.gt")
    if os.path.lexists(gt_path_global):
        os.unlink(gt_path_global)

def add_gene_copy(project_name: str, original_gene_name: str) -> str:
    """
    Creates a copy of the .tbn and .aa files for a gene.
    Tracks copy count in {project_name}.json.
    Returns the name of the new gene.
    """

    # 1. Load project metadata
    metadata = get_project_metadata(project_name)
    workspace_root = metadata.get("workspace_root")

    # 2. Get paths from .gt
    from .gt_service import read_gt
    gt = read_gt(project_name)

    tbnpath_rel = gt.get("tbnpath")
    ppath_rel = gt.get("ppath")
    aa_ext = gt.get("aa_ext", "aa")

    if not tbnpath_rel or not ppath_rel:
        raise ValueError("Project .gt file missing tbnpath or ppath")

    # 3. Resolve absolute paths
    tbn_dir = resolve_path(tbnpath_rel, workspace_root=workspace_root)
    prots_dir = resolve_path(ppath_rel, workspace_root=workspace_root)

    # 4. Handle duplicates count
    duplicate_genes = metadata.get("duplicate_genes", {})
    root_name = None

    # Determine if this gene is an original or a known copy
    if original_gene_name in duplicate_genes:
        # It's an original gene already in our tracking
        root_name = original_gene_name
    else:
        # Check if it's a copy of an existing tracked gene
        for existing_root in duplicate_genes.keys():
            # A copy name must be {root_name}_{index}
            if original_gene_name.startswith(f"{existing_root}_"):
                suffix = original_gene_name[len(existing_root)+1:]
                if suffix.isdigit():
                    root_name = existing_root
                    break
        
        if not root_name:
            # It's a new original gene that wasn't in duplicate_genes yet
            root_name = original_gene_name

    # Get the last used index for this root name. Defaults to 1 (the original).
    last_index = duplicate_genes.get(root_name, 1)
    new_index = last_index + 1
    
    new_gene_name = f"{root_name}_{new_index}"

    # 5. Perform file copies
    src_tbn = os.path.join(tbn_dir, f"{original_gene_name}.tbn")
    dst_tbn = os.path.join(tbn_dir, f"{new_gene_name}.tbn")

    src_aa = os.path.join(prots_dir, f"{original_gene_name}.{aa_ext}")
    dst_aa = os.path.join(prots_dir, f"{new_gene_name}.{aa_ext}")

    if not os.path.exists(src_tbn):
        raise FileNotFoundError(f"Source .tbn not found: {src_tbn}")
    if not os.path.exists(src_aa):
        raise FileNotFoundError(f"Source .aa not found: {src_aa}")

    import shutil
    shutil.copy2(src_tbn, dst_tbn)
    shutil.copy2(src_aa, dst_aa)

    # 6. Update metadata
    duplicate_genes[root_name] = new_index
    metadata["duplicate_genes"] = duplicate_genes

    meta_path = get_project_metadata_path(project_name)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
        f.write("\n")

    return new_gene_name


def run_project_summary(project_name: str) -> dict:
    """
    Executes the summary.pl script for the given project inside the Docker container.
    """
    import subprocess
    import os
    import shutil
    import shlex
    from ..settings import get_settings
    from .gt_service import read_gt
    from .bati_runner import BATI_SUMMARY_SCRIPT, _docker_exec_base_cmd, to_container_path

    name = validate_project_name(project_name)
    timeout = get_settings().default_run_timeout_s
    gt_path = get_project_gt_path(name)

    def output_text(value) -> str:
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")
        return str(value)
    
    if not os.path.exists(gt_path):
        raise FileNotFoundError(f"Project .gt file not found: {gt_path}")

    # Read .gt to find results folder (basepath)
    gt_data = read_gt(name)
    basepath_rel = gt_data.get("basepath")
    if not basepath_rel:
        raise ValueError("Project .gt file missing basepath")

    # Resolve absolute path to results folder
    metadata = get_project_metadata(name)
    workspace_root = metadata.get("workspace_root")
    results_dir = resolve_path(basepath_rel, workspace_root=workspace_root)
    
    # Run the script inside the container
    # summary.pl expects the project file path. 
    # to_container_path expects a path relative to workspace_root.
    try:
        rel_gt = os.path.join("projects", os.path.basename(gt_path))
        container_gt_path = to_container_path(rel_gt, workspace_root)
        
        container_results_dir = to_container_path(
            basepath_rel,
            workspace_root,
            metadata.get("external_links") or None,
        )
        cmd_base = _docker_exec_base_cmd(metadata)
    except Exception as e:
        import logging
        import traceback
        logging.getLogger(__name__).error(f"Preparation error: {e}\n{traceback.format_exc()}")
        raise ValueError(f"Failed to prepare summary execution: {e}")
    
    container_results_dir = container_results_dir.rstrip("/")
    container_summary_path = f"{container_results_dir}/summary.txt"
    quoted_gt = shlex.quote(container_gt_path)
    quoted_results = shlex.quote(container_results_dir)
    quoted_summary_path = shlex.quote(container_summary_path)
    cmd = cmd_base + [
        "sh", "-lc",
        (
            f"perl {BATI_SUMMARY_SCRIPT} {quoted_gt} && "
            f"mkdir -p {quoted_results} && "
            f"mv -f summary.txt {quoted_summary_path} && "
            f"chmod 666 {quoted_summary_path}"
        ),
    ]
    
    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"Running summary command: {' '.join(cmd)}")
    
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout,
        )
        logger.info(f"Summary command completed with return code {result.returncode}")
        
        summary_txt_path = os.path.join(results_dir, "summary.txt")
        if not os.path.exists(summary_txt_path):
            ws_summary = os.path.join(workspace_root, "summary.txt")
            if os.path.exists(ws_summary):
                logger.info(f"Moving summary.txt from {ws_summary} to {summary_txt_path}")
                os.makedirs(results_dir, exist_ok=True)
                shutil.move(ws_summary, summary_txt_path)
            else:
                message = f"summary.txt was not created at {summary_txt_path}"
                logger.error(message)
                return {
                    "status": "error",
                    "message": message,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                }

        return {
            "status": "success",
            "message": "Summary created successfully",
            "stdout": result.stdout,
            "stderr": result.stderr,
            "summary_path": summary_txt_path
        }
    except subprocess.CalledProcessError as e:
        logger.error(f"Summary execution failed with exit code {e.returncode}")
        logger.error(f"Stdout: {e.stdout}")
        logger.error(f"Stderr: {e.stderr}")
        return {
            "status": "error",
            "message": f"Summary execution failed: {e.stderr}",
            "stdout": e.stdout,
            "stderr": e.stderr
        }
    except subprocess.TimeoutExpired as e:
        logger.error(f"Summary execution timed out after {timeout}s")
        return {
            "status": "error",
            "message": f"Summary execution timed out after {timeout}s",
            "stdout": output_text(e.stdout),
            "stderr": output_text(e.stderr),
        }
