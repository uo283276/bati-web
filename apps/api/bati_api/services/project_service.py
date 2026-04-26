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
import os
import re
import shutil
from datetime import datetime, timezone
from dataclasses import dataclass

from .workspace_service import (
    ensure_workspace_structure,
    normalize_path_for_project,
    cleanup_external_mount_symlinks,
    resolve_path
)

PROJECT_REGISTRY_FILENAME = "index.json"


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


def validate_workspace_root(workspace_root: str) -> str:
    """Validate that workspace_root is an absolute path and exists."""
    path = os.path.abspath(workspace_root)
    if not os.path.isdir(path):
        raise ValueError(f"workspace_root must be an existing directory: {workspace_root}")
    return path


def get_project_registry_path() -> str:
    """Return the workspace-root registry that maps project names to real paths."""
    paths = ensure_workspace_structure()
    return os.path.join(paths.root, PROJECT_REGISTRY_FILENAME)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_project_registry() -> dict:
    path = get_project_registry_path()
    if not os.path.exists(path):
        registry = {"version": 1, "projects": {}}
        _write_project_registry(registry)
        return registry

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError:
        return {"version": 1, "projects": {}}

    if not isinstance(data, dict):
        return {"version": 1, "projects": {}}

    projects = data.get("projects")
    if not isinstance(projects, dict):
        data["projects"] = {}

    data.setdefault("version", 1)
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
        "workspace_root": os.path.abspath(workspace_root),
        "gt_path": os.path.abspath(gt_path),
        "metadata_path": os.path.abspath(metadata_path),
        "state_path": os.path.abspath(state_path),
        "created_at": created_at or now,
        "updated_at": now,
    }


def _register_project(record: dict[str, str]) -> None:
    registry = _read_project_registry()
    projects = registry.setdefault("projects", {})
    existing = projects.get(record["name"])
    if isinstance(existing, dict) and existing.get("created_at") and not record.get("created_at"):
        record["created_at"] = existing["created_at"]
    projects[record["name"]] = record
    _write_project_registry(registry)


def _remove_project_from_registry(project_name: str) -> None:
    name = validate_project_name(project_name)
    registry = _read_project_registry()
    projects = registry.setdefault("projects", {})
    projects.pop(name, None)
    _write_project_registry(registry)


def get_project_record(project_name: str) -> dict[str, str] | None:
    """Return registry data for a project, migrating legacy files if needed."""
    name = validate_project_name(project_name)
    registry = _read_project_registry()
    record = registry.get("projects", {}).get(name)
    if isinstance(record, dict) and record.get("gt_path"):
        return record

    return _migrate_legacy_project_to_registry(name)


def list_gt_projects() -> list[str]:
    """
    List known projects as `.gt` filenames.

    The default workspace's `index.json` registry owns discovery.
    Legacy `.gt` or metadata files are migrated into that registry on read.
    """
    project_names: set[str] = set()
    registry = _read_project_registry()

    for name, record in registry.get("projects", {}).items():
        if isinstance(record, dict) and record.get("gt_path") and os.path.exists(record["gt_path"]):
            project_names.add(validate_project_name(name))

    paths = ensure_workspace_structure()
    for filename in os.listdir(paths.projects):
        if filename == PROJECT_REGISTRY_FILENAME:
            continue
        if filename.endswith(".gt"):
            record = _migrate_legacy_project_to_registry(filename[:-3])
            if record:
                project_names.add(record["name"])
        elif filename.endswith(".json") and not filename.endswith(".state.json"):
            record = _migrate_legacy_project_to_registry(filename[:-5])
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
    """Register projects created before the workspace-level `index.json` existed."""
    name = validate_project_name(project_name)
    paths = ensure_workspace_structure()
    metadata = _load_legacy_index_metadata(name) or {}

    workspace_root = metadata.get("workspace_root")
    if isinstance(workspace_root, str) and workspace_root:
        workspace_root = os.path.abspath(workspace_root)
    else:
        workspace_root = paths.root

    actual_projects_dir = os.path.join(workspace_root, "projects")
    actual_gt = os.path.join(actual_projects_dir, f"{name}.gt")

    indexed_gt = os.path.join(paths.projects, f"{name}.gt")
    if not os.path.exists(actual_gt) and os.path.lexists(indexed_gt):
        actual_gt = os.path.realpath(indexed_gt)
        actual_projects_dir = os.path.dirname(actual_gt)
        workspace_root = os.path.dirname(actual_projects_dir)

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
            actual_path = os.path.join(os.path.abspath(workspace_root), "projects", f"{name}.gt")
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


def _ensure_initial_project_state(project_name: str) -> str:
    """Create the workflow-state file at project creation time if needed."""
    name = validate_project_name(project_name)
    state_path = get_project_state_file_path(name)

    if not os.path.exists(state_path):
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump({"project_name": name, "genes": {}}, f, indent=2)
            f.write("\n")

    return state_path


def create_gt_project(data: ProjectCreateInput) -> dict:
    """
    Create a new .gt project file with workspace root support.
    
    Returns:
        Dictionary with keys: gt_path, json_path, workspace_root, external_links
    """
    name = validate_project_name(data.project_name)
    workspace_root = validate_workspace_root(data.workspace_root)
    
    if get_project_record(name):
        raise FileExistsError(f"Project {name} already exists in project registry.")
    
    # Compute actual .gt path location (in user's workspace_root)
    gt_path_actual = os.path.join(workspace_root, "projects", f"{name}.gt")
    os.makedirs(os.path.dirname(gt_path_actual), exist_ok=True)
    
    if os.path.exists(gt_path_actual):
        raise FileExistsError(f"Project {name} already exists at {workspace_root}")
    meta_path_actual = os.path.join(workspace_root, "projects", f"{name}.json")
    if os.path.exists(meta_path_actual):
        raise FileExistsError(f"Project {name} metadata already exists at {workspace_root}")
    state_path_actual = os.path.join(workspace_root, "projects", f"{name}.state.json")
    if os.path.exists(state_path_actual):
        raise FileExistsError(f"Project {name} workflow state already exists at {workspace_root}")
    
    # Project folder for symlinks
    project_folder = os.path.join(workspace_root, "projects", name)
    
    # Normalize paths with symlink support
    # Returns: (normalized_path, external_link_info) where external_link_info = (symlink_name, real_path)
    res_path, res_external = normalize_path_for_project(
        data.results_path, workspace_root, project_folder, is_dir=True
    )
    tbn_path, tbn_external = normalize_path_for_project(
        data.tbn_path, workspace_root, project_folder, is_dir=True
    )
    prots_path, prots_external = normalize_path_for_project(
        data.prots_path, workspace_root, project_folder, is_dir=True
    )
    nucs_path, nucs_external = normalize_path_for_project(
        data.nucs_path, workspace_root, project_folder, is_dir=True
    ) if data.nucs_path else ("", None)
    db_path, db_external = normalize_path_for_project(
        data.dbpath, workspace_root, project_folder, is_dir=False
    )
    
    # Collect external links
    external_links = {}
    for symlink_info in [res_external, tbn_external, prots_external, nucs_external, db_external]:
        if symlink_info:
            symlink_name, real_path = symlink_info
            external_links[symlink_name] = real_path
    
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

    state_path_actual = os.path.join(workspace_root, "projects", f"{name}.state.json")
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
        gt_path_actual = os.path.join(workspace_root, "projects", f"{project_name}.gt")
        if os.path.exists(gt_path_actual):
            os.unlink(gt_path_actual)

        # Clean up symlinks in project folder
        project_folder = os.path.join(workspace_root, "projects", project_name)
        cleanup_external_mount_symlinks(project_folder)

    if workspace_root:
        project_folder = os.path.join(workspace_root, "projects", project_name)
        cleanup_external_mount_symlinks(project_folder)
    
    _remove_project_from_registry(project_name)

    # Clean up old discovery files from pre-registry versions.
    paths = ensure_workspace_structure()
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
