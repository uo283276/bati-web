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
- store lightweight side metadata (workspace root, external links)
- manage external file symlinks for projects
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

from .workspace_service import (
    ensure_workspace_structure,
    normalize_path_for_project,
    cleanup_external_mount_symlinks,
    resolve_path
)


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


def list_gt_projects() -> list[str]:
    """
    List known projects as `.gt` filenames.

    The default workspace's `projects/` directory acts as the discovery index:
    legacy projects may have a real `.gt` there, while newer per-workspace
    projects have a metadata JSON pointing at their selected workspace root.
    """
    paths = ensure_workspace_structure()
    project_names: set[str] = set()

    for filename in os.listdir(paths.projects):
        if filename.endswith(".gt"):
            project_names.add(filename[:-3])
        elif filename.endswith(".json") and not filename.endswith(".state.json"):
            # Newer projects may only have metadata in the discovery workspace;
            # the real `.gt` can live under the user's selected workspace root.
            project_names.add(filename[:-5])

    return [f"{name}.gt" for name in sorted(project_names)]


def get_project_gt_path(project_name: str) -> str:
    """Return the real `.gt` path for a project, honoring per-project roots."""
    name = validate_project_name(project_name)

    try:
        metadata = get_project_metadata(name)
    except (FileNotFoundError, json.JSONDecodeError):
        metadata = {}

    workspace_root = metadata.get("workspace_root")
    if isinstance(workspace_root, str) and workspace_root:
        # Prefer the configured workspace root even if the file is missing so
        # downstream errors point at the path the user actually selected.
        return os.path.join(os.path.abspath(workspace_root), "projects", f"{name}.gt")

    paths = ensure_workspace_structure()
    return os.path.join(paths.projects, f"{name}.gt")


def get_project_metadata_path(project_name: str) -> str:
    """Get path to project metadata `.json` file in the discovery workspace."""
    name = validate_project_name(project_name)
    paths = ensure_workspace_structure()
    return os.path.join(paths.projects, f"{name}.json")


def get_project_metadata(project_name: str) -> dict:
    """
    Load project metadata (workspace root, external links, etc).
    """
    meta_path = get_project_metadata_path(project_name)
    if not os.path.exists(meta_path):
        raise FileNotFoundError(f"Project metadata not found: {meta_path}")
    
    with open(meta_path, "r", encoding="utf-8") as f:
        return json.load(f)


def create_gt_project(data: ProjectCreateInput) -> dict:
    """
    Create a new .gt project file with workspace root support.
    
    Returns:
        Dictionary with keys: gt_path, json_path, workspace_root, external_links
    """
    name = validate_project_name(data.project_name)
    workspace_root = validate_workspace_root(data.workspace_root)
    
    # Ensure global projects directory for metadata (for listing)
    # Projects created with workspace_root store their .gt in {workspace_root}/projects/
    # But we also store metadata in the global workspace for discovery
    paths = ensure_workspace_structure()
    
    gt_path_global = os.path.join(paths.projects, f"{name}.gt")
    if os.path.exists(gt_path_global):
        raise FileExistsError(f"Project {name} already exists in global workspace.")
    meta_path_global = os.path.join(paths.projects, f"{name}.json")
    if os.path.exists(meta_path_global):
        raise FileExistsError(f"Project {name} already exists in project index.")
    
    # Compute actual .gt path location (in user's workspace_root)
    gt_path_actual = os.path.join(workspace_root, "projects", f"{name}.gt")
    os.makedirs(os.path.dirname(gt_path_actual), exist_ok=True)
    
    if os.path.exists(gt_path_actual):
        raise FileExistsError(f"Project {name} already exists at {workspace_root}")
    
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
    
    # Store metadata in both global workspace (for discovery) and workspace_root
    meta = {
        "project_name": name,
        "workspace_root": workspace_root,
        "results_path": res_path,
        "external_links": external_links,
    }
    
    # Save to global workspace for project discovery
    with open(meta_path_global, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")
    
    # Also save to workspace_root for backup/consistency
    meta_path_actual = os.path.join(workspace_root, "projects", f"{name}.json")
    with open(meta_path_actual, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")
    
    return {
        "gt_path": gt_path_actual,
        "json_path": meta_path_global,
        "workspace_root": workspace_root,
        "external_links": external_links,
    }


def delete_gt_project(project_name: str) -> None:
    """
    Delete a project and clean up its resources.
    """
    project_name = validate_project_name(project_name)
    # Load metadata to find workspace_root
    try:
        metadata = get_project_metadata(project_name)
        workspace_root = metadata.get("workspace_root")
    except (FileNotFoundError, json.JSONDecodeError):
        workspace_root = None
    
    # Clean up .gt file in actual workspace_root
    if workspace_root:
        gt_path_actual = os.path.join(workspace_root, "projects", f"{project_name}.gt")
        if os.path.exists(gt_path_actual):
            os.unlink(gt_path_actual)
        
        # Clean up metadata in workspace_root
        meta_path_actual = os.path.join(workspace_root, "projects", f"{project_name}.json")
        if os.path.exists(meta_path_actual):
            os.unlink(meta_path_actual)
        
        # Clean up symlinks in project folder
        project_folder = os.path.join(workspace_root, "projects", project_name)
        cleanup_external_mount_symlinks(project_folder)
    
    # Clean up metadata in global workspace
    paths = ensure_workspace_structure()
    meta_path_global = os.path.join(paths.projects, f"{project_name}.json")
    if os.path.exists(meta_path_global):
        os.unlink(meta_path_global)
    
    gt_path_global = os.path.join(paths.projects, f"{project_name}.gt")
    if os.path.exists(gt_path_global):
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

    # Save back to global and local (workspace_root)
    paths = ensure_workspace_structure()
    meta_path_global = os.path.join(paths.projects, f"{project_name}.json")
    with open(meta_path_global, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
        f.write("\n")

    if workspace_root:
        meta_path_actual = os.path.join(workspace_root, "projects", f"{project_name}.json")
        os.makedirs(os.path.dirname(meta_path_actual), exist_ok=True)
        with open(meta_path_actual, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)
            f.write("\n")

    return new_gene_name
