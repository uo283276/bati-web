"""
Gene service.

Purpose
-------
Rename a gene or create a numbered copy of it across the BATI inputs
(``.tbn``, protein and nucleotide files), the generated results and the
web workflow state.

Why this file exists
--------------------
Renaming touches many files written by different BATI tools; keeping it in
one place makes the rules (and their tests) easy to find.

Main entry points
-----------------
``rename_project_gene``, ``add_gene_copy``.
"""

from __future__ import annotations

import json
import os
import re
import shutil

from ..infrastructure.paths import resolve_path
from .gt_service import read_gt
from .project_registry import get_project_state_file_path
from .project_service import get_project_metadata, write_project_metadata
from .validation import validate_gene_name, validate_project_name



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
        write_project_metadata(name, metadata)

    return {
        "project_name": name,
        "old_gene_name": old_gene,
        "new_gene_name": new_gene,
        "results_dir": active_result_dir,
    }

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

    shutil.copy2(src_tbn, dst_tbn)
    shutil.copy2(src_aa, dst_aa)

    # 6. Update metadata
    duplicate_genes[root_name] = new_index
    metadata["duplicate_genes"] = duplicate_genes

    write_project_metadata(project_name, metadata)

    return new_gene_name
