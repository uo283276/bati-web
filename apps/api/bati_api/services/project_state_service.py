from __future__ import annotations

import json
import os
from typing import Any

from .gt_service import read_gt
from ..settings import get_settings


# -----------------------------
# Internal helpers
# -----------------------------

def _get_project_json_path(project_name: str) -> str:
    settings = get_settings()
    return os.path.join(settings.workspace_dir, "projects", f"{project_name}.json")


def _ensure_project_state(project_name: str) -> dict[str, Any]:
    """
    Ensure the JSON exists. If not, create a minimal structure.
    """
    path = _get_project_json_path(project_name)

    if not os.path.exists(path):
        data = {
            "project_name": project_name,
            "genes": {}
        }
        _write_project_state(project_name, data)
        return data

    return _read_project_state(project_name)


def _read_project_state(project_name: str) -> dict[str, Any]:
    path = _get_project_json_path(project_name)

    if not os.path.exists(path):
        return _ensure_project_state(project_name)

    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_project_state(project_name: str, data: dict[str, Any]) -> None:
    path = _get_project_json_path(project_name)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# -----------------------------
# Public API
# -----------------------------

def get_project_state(project_name: str) -> dict[str, Any]:
    return _read_project_state(project_name)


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

    settings = get_settings()

    gene_dir = os.path.normpath(
        os.path.join(settings.workspace_dir, basepath, gene_name)
    )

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


def list_genes_ready_for_genetuner(project_name: str) -> list[str]:
    data = _ensure_project_state(project_name)

    genes = data.get("genes", {})
    return [
        g for g, v in genes.items()
        if v.get("ready_for_genetuner")
    ]