from __future__ import annotations

import json
import os
import time
from typing import Any

from .gt_service import read_gt
from .project_service import get_project_metadata, validate_project_name
from .workspace_service import get_workspace_paths, resolve_path


# -----------------------------
# Internal helpers
# -----------------------------

def get_project_state_path(project_name: str) -> str:
    """Return the workflow-state JSON path for a project."""
    # Keep workflow state separate from project metadata.
    base_name = validate_project_name(project_name)
    projects_dir = get_workspace_paths().projects
    return os.path.join(projects_dir, f"{base_name}.state.json")


def _get_workspace_root(project_name: str) -> str | None:
    try:
        metadata = get_project_metadata(project_name)
    except FileNotFoundError:
        return None

    workspace_root = metadata.get("workspace_root")
    if not isinstance(workspace_root, str) or not workspace_root:
        return None

    return workspace_root


def _ensure_project_state(project_name: str) -> dict[str, Any]:
    """
    Ensure the JSON exists. If not, create a minimal structure.
    """
    path = get_project_state_path(project_name)

    if not os.path.exists(path):
        data = {
            "project_name": project_name,
            "genes": {}
        }
        _write_project_state(project_name, data)
        return data

    return _read_project_state(project_name)


def _read_project_state(project_name: str) -> dict[str, Any]:
    path = get_project_state_path(project_name)

    if not os.path.exists(path):
        return _ensure_project_state(project_name)

    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_project_state(project_name: str, data: dict[str, Any]) -> None:
    path = get_project_state_path(project_name)
    os.makedirs(os.path.dirname(path), exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# -----------------------------
# Public API
# -----------------------------

def get_project_state(project_name: str) -> dict[str, Any]:
    return _read_project_state(project_name)


def mark_genetuner_started(project_name: str, gene_name: str) -> None:
    """Record that GeneTuner has been opened for a gene."""
    data = _ensure_project_state(project_name)
    gene = data.setdefault("genes", {}).get(gene_name)
    if isinstance(gene, dict):
        gene["genetuner_started"] = True
        _write_project_state(project_name, data)


def mark_genetuner_completed(project_name: str, gene_name: str) -> None:
    """Record GeneTuner completion and remove any autosaved draft."""
    data = _ensure_project_state(project_name)
    gene = data.setdefault("genes", {}).get(gene_name)
    if isinstance(gene, dict):
        gene["genetuner_completed"] = True
        gene.pop("genetuner_draft", None)
        _write_project_state(project_name, data)


def record_bsniffer_acceptance(
    project_name: str,
    gene_name: str,
    *,
    selected_combination: int | None,
    combination_hits: list[int] | None,
    raw_score: str | int | None,
    contig_tbn: str | None,
) -> None:
    """
    Persist that a gene has been accepted in BSniffer.
    """

    data = _ensure_project_state(project_name)

    gt = read_gt(project_name)
    basepath = gt.get("basepath")
    if not basepath:
        raise ValueError("Project .gt does not define 'basepath'")

    gene_dir = resolve_path(os.path.join(basepath, gene_name), workspace_root=_get_workspace_root(project_name))

    gene_entry = {
        "status": "accepted",
        "selected_combination": selected_combination,
        "combination_hits": combination_hits or [],
        "raw_score": raw_score,
        "contig_tbn": contig_tbn,
        "gene_dir": gene_dir,
        "info_path": os.path.join(gene_dir, "info.txt"),
        "xml_path": os.path.join(gene_dir, f"{gene_name}.xml"),
        "seq_path": os.path.join(gene_dir, f"{gene_name}.seq"),
        "ready_for_genetuner": True,
        "genetuner_started": False,
        "genetuner_completed": False,
    }

    data.setdefault("genes", {})
    data["genes"][gene_name] = gene_entry

    _write_project_state(project_name, data)


def mark_gene_skipped(project_name: str, gene_name: str) -> None:
    data = _ensure_project_state(project_name)

    data.setdefault("genes", {})
    gene_entry = data["genes"].get(gene_name, {})
    if not isinstance(gene_entry, dict):
        gene_entry = {}

    gene_entry["status"] = "skipped"
    gene_entry["ready_for_genetuner"] = False

    data["genes"][gene_name] = gene_entry

    _write_project_state(project_name, data)


def mark_gene_no_hits(project_name: str, gene_name: str) -> None:
    data = _ensure_project_state(project_name)

    data.setdefault("genes", {})
    gene_entry = data["genes"].get(gene_name, {})
    if not isinstance(gene_entry, dict):
        gene_entry = {}

    gene_entry["status"] = "no_hits"
    gene_entry["ready_for_genetuner"] = False

    data["genes"][gene_name] = gene_entry

    _write_project_state(project_name, data)


def get_all_bsniffer_genes(project_name: str) -> list[dict[str, Any]]:
    """
    Returns a list of all genes for the project to display in BSniffer,
    including their name and status ('pending', 'accepted', 'skipped').  
    """
    from .gt_service import get_tbn_dir
    import glob
    data = _ensure_project_state(project_name)
    genes_state = data.get("genes", {})
    tbn_dir = get_tbn_dir(project_name)
    
    gene_list = []
    if os.path.exists(tbn_dir):
        for tbn_file in glob.glob(os.path.join(tbn_dir, "*.tbn")):
            basename = os.path.basename(tbn_file)
            gene_name = basename[:-4]
            state = genes_state.get(gene_name, {})
            status = state.get("status", "pending")
            
            gene_list.append({
                "name": gene_name,
                "status": status,
                "genetuner_completed": bool(state.get("genetuner_completed")),
                "genetuner_draft": bool(state.get("genetuner_draft")),
                "genetuner_started": bool(state.get("genetuner_started")),
            })
            
    # Sort alphabetically for easier navigation
    gene_list.sort(key=lambda x: x["name"])
    return gene_list


def list_genes_ready_for_genetuner(project_name: str) -> list[str]:
    data = _ensure_project_state(project_name)

    genes = data.get("genes", {})
    return [
        g for g, v in genes.items()
        if v.get("ready_for_genetuner")
    ]
def save_genetuner_draft(project_name: str, gene_name: str, draft_state: dict[str, Any]) -> None:
    """Persist a GeneTuner draft so the user can resume later."""
    data = _ensure_project_state(project_name)
    data.setdefault("genes", {})

    gene = data["genes"].get(gene_name)
    if not gene or not isinstance(gene, dict):
        return

    gene["genetuner_draft"] = draft_state
    _write_project_state(project_name, data)


def clear_genetuner_draft(project_name: str, gene_name: str) -> None:
    """Remove the draft after marking the gene as complete."""
    data = _ensure_project_state(project_name)
    gene = data.get("genes", {}).get(gene_name)
    if gene and isinstance(gene, dict):
        gene.pop("genetuner_draft", None)
        _write_project_state(project_name, data)


# ---------------------------------
# BGmix State Management
# ---------------------------------

def mark_bgmix_started(project_name: str) -> None:
    """Record that BGmix execution has started."""
    data = _ensure_project_state(project_name)
    
    data["bgmix_started"] = True
    data["bgmix_completed"] = False
    data["bgmix_start_time"] = time.time()
    
    _write_project_state(project_name, data)


def record_bgmix_completion(
    project_name: str,
    *,
    status: str = "completed",
    summary_file_path: str | None = None,
    stdout: str = "",
    stderr: str = "",
) -> None:
    """
    Record that BGmix execution has completed.
    
    Args:
        project_name: The project name
        status: Completion status ('completed', 'error', 'partial')
        summary_file_path: Path to the generated blast_summary.html
        stdout: BGmix stdout output
        stderr: BGmix stderr output
    """
    data = _ensure_project_state(project_name)
    
    data["bgmix_completed"] = True
    data["bgmix_completion_time"] = time.time()
    data["bgmix_status"] = status
    data["bgmix_summary_path"] = summary_file_path
    data["bgmix_stdout"] = stdout
    data["bgmix_stderr"] = stderr
    
    _write_project_state(project_name, data)


def get_bgmix_state(project_name: str) -> dict[str, Any]:
    """
    Get the current BGmix state for a project.
    
    Returns:
        Dictionary with keys: started, completed, status, summary_path, start_time, completion_time
    """
    data = _ensure_project_state(project_name)
    
    return {
        "started": data.get("bgmix_started", False),
        "completed": data.get("bgmix_completed", False),
        "status": data.get("bgmix_status", "unknown"),
        "summary_path": data.get("bgmix_summary_path"),
        "start_time": data.get("bgmix_start_time"),
        "completion_time": data.get("bgmix_completion_time"),
        "stdout": data.get("bgmix_stdout", ""),
        "stderr": data.get("bgmix_stderr", ""),
    }


def is_project_ready_for_bgmix(project_name: str) -> bool:
    """
    Check if a project is ready to run BGmix.
    
    A project is ready if at least one gene has been accepted through BSniffer.
    """
    data = _ensure_project_state(project_name)
    genes = data.get("genes", {})
    
    # Check if at least one gene has "accepted" status
    for gene_info in genes.values():
        if isinstance(gene_info, dict) and gene_info.get("status") == "accepted":
            return True
    
    return False
