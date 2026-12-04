"""
Project service.

Purpose
-------
Create and delete BATI projects and manage their metadata sidecar
(``<name>.json``): workspace root, external-folder links and notes.

Why this file exists
--------------------
The HTTP layer should not know how a ``.gt`` file is assembled or how user
paths become BATI-relative paths and external-folder links. Where the files
live is the registry's job (``project_registry``); renaming or copying genes
is ``gene_service``; running ``summary.pl`` is ``summary_service``.

Main entry points
-----------------
``create_gt_project``, ``delete_gt_project``, ``get_project_metadata``,
``write_project_metadata``, ``list_project_notes``, ``add_project_note``,
``delete_project_note``.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass

from ..infrastructure.paths import (
    cleanup_external_mount_symlinks,
    ensure_workspace_structure,
    normalize_path_for_project,
    to_container_accessible_path,
    to_user_visible_path,
)
from .project_registry import (
    get_project_metadata_path,
    get_group_record,
    get_project_record,
    get_project_state_file_path,
    make_project_record,
    now_iso,
    register_project,
    remove_project_from_registry,
)
from .validation import validate_project_name



@dataclass(frozen=True)
class ProjectCreateInput:
    """The fields of the new-project form (host paths)."""
    project_name: str
    workspace_root: str  # host folder the project paths are relative to
    results_path: str
    tbn_path: str
    prots_path: str
    aa_ext: str
    nucs_path: str
    nt_ext: str
    dbpath: str


def ensure_project_storage() -> None:
    """Create the default workspace and the projects folder if missing.

    Called before showing the new-project form so the file browser has a
    folder to start from on a fresh install.
    """
    ensure_workspace_structure()


def validate_workspace_root(workspace_root: str) -> str:
    """Validate that workspace_root is an absolute path and exists."""
    accessible_path = to_container_accessible_path(workspace_root)
    if not os.path.isdir(accessible_path):
        raise ValueError(f"workspace_root must be an existing directory: {workspace_root}")
    return to_user_visible_path(accessible_path)


def get_project_metadata(project_name: str) -> dict:
    """
    Load project metadata (workspace root, external links, etc).
    """
    meta_path = get_project_metadata_path(project_name)
    if not os.path.exists(meta_path):
        raise FileNotFoundError(f"Project metadata not found: {meta_path}")
    
    with open(meta_path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_project_metadata(project_name: str) -> dict | None:
    """Metadata if the project has a readable sidecar, else None.

    The BATI runner works without metadata (it then uses the default
    workspace), so callers that only pass it along use this.
    """
    try:
        return get_project_metadata(project_name)
    except (FileNotFoundError, ValueError, OSError):
        return None


def write_project_metadata(project_name: str, metadata: dict) -> None:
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
    now = now_iso()
    note = {
        "id": uuid.uuid4().hex[:12],
        "text": text,
        "created_at": now,
        "updated_at": now,
    }
    notes.append(note)
    metadata["project_notes"] = notes
    write_project_metadata(project_name, metadata)
    return note


def delete_project_note(project_name: str, note_id: str) -> None:
    """Remove a project note by id, raising KeyError if the note is unknown."""
    metadata = get_project_metadata(project_name)
    notes = list_project_notes(project_name)
    remaining = [note for note in notes if note.get("id") != note_id]
    if len(remaining) == len(notes):
        raise KeyError(f"Note not found: {note_id}")
    metadata["project_notes"] = remaining
    write_project_metadata(project_name, metadata)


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
    for label, value in (
        ("Results folder", data.results_path),
        ("tblastn folder", data.tbn_path),
        ("Protein sequences folder", data.prots_path),
        ("Database path", data.dbpath),
    ):
        if not (value or "").strip():
            raise ValueError(f"{label} is required.")
    workspace_root = validate_workspace_root(data.workspace_root)
    paths = ensure_workspace_structure()

    if get_project_record(name):
        raise FileExistsError(f"Project {name} already exists in project registry.")
    if get_group_record(name):
        raise FileExistsError(f"A multi-genome project called {name} already exists.")
    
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
    register_project(
        make_project_record(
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
    
    remove_project_from_registry(project_name)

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
