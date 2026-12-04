"""
Overview service.

Purpose
-------
Build the project cards of the home page: gene progress per status, notes,
and whether the summary and the BGmix result exist. A multi-genome project is
one entry with a card per genome and a table of gene copies per genome.

Why this file exists
--------------------
The home page needs a little of everything (registry, workflow state, results
folder). Gathering it here keeps the route a one-liner and makes sure one
broken project only degrades its own card, never the whole page.
"""

from __future__ import annotations

import os
from typing import Any

from .gt_service import get_results_dir
from .multigenome_service import build_copy_table, group_genomes, list_groups
from .project_registry import list_gt_projects
from .project_service import list_project_notes, load_project_metadata
from .project_state_service import get_all_bsniffer_genes, get_bgmix_state
from .run_service import log_project_error
from .tbex_service import is_tbex_running

_STATUSES = ("accepted", "skipped", "no_hits", "pending")


def _safe(project_name: str, context: str, func, default):
    """Call ``func()``; on error log it for the project and return ``default``."""
    try:
        return func()
    except Exception as exc:
        log_project_error(project_name, context=context, error=exc)
        return default


def project_overview(project_name: str) -> dict[str, Any]:
    """One home-page card."""
    genes = _safe(project_name, "home.load_genes", lambda: get_all_bsniffer_genes(project_name), [])
    notes = _safe(project_name, "home.load_notes", lambda: list_project_notes(project_name), [])
    results_dir = _safe(project_name, "home.check_summary_files", lambda: get_results_dir(project_name), None)
    bgmix_state = get_bgmix_state(project_name)

    counts = {status: sum(1 for g in genes if g.get("status") == status) for status in _STATUSES}

    def has_file(name: str) -> bool:
        return bool(results_dir) and os.path.exists(os.path.join(results_dir, name))

    return {
        "name": project_name,
        "filename": f"{project_name}.gt",
        "progress": {
            "total": len(genes),
            **counts,
            "completed": counts["accepted"] + counts["skipped"] + counts["no_hits"],
        },
        "genes": genes,
        "notes": notes,
        "bgmix_completed": bgmix_state.get("completed", False) or has_file("blast_summary.html"),
        "bgmix_started": bgmix_state.get("started", False),
        "tbex_running": is_tbex_running(project_name),
        "summary_completed": has_file("summary.txt"),
    }


def _group_overview(group: dict[str, Any]) -> dict[str, Any] | None:
    first = (group.get("genomes") or [{}])[0].get("project", "")
    genomes = []
    columns = []
    for genome in group_genomes(first) if first else []:
        card = {**project_overview(genome["project"]), "genome": genome["label"]}
        genomes.append(card)
        metadata = load_project_metadata(genome["project"]) or {}
        columns.append({
            "label": genome["label"],
            "genes": card["genes"],
            "duplicate_roots": list((metadata.get("duplicate_genes") or {}).keys()),
        })
    return {
        "kind": "group",
        "name": group["name"],
        "workspace_root": group.get("workspace_root", ""),
        "genomes": genomes,
        "copies": build_copy_table(columns),
    }


def list_home_entries() -> list[dict[str, Any]]:
    """Home page entries in name order: single-genome cards and multi-genome projects.

    Single-genome entries have ``kind == "project"``; multi-genome ones have
    ``kind == "group"``, their genome cards in ``genomes`` and the copy table
    in ``copies``.
    """
    entries: list[dict[str, Any]] = []
    in_groups: set[str] = set()
    for group in list_groups():
        in_groups.update(g.get("project", "") for g in group.get("genomes") or [])
        entries.append(_safe(group["name"], "home.load_group", lambda g=group: _group_overview(g), None)
                       or {"kind": "group", "name": group["name"], "genomes": [], "copies": build_copy_table([])})
    for filename in list_gt_projects():
        name = filename[:-3]
        if name not in in_groups:
            entries.append({"kind": "project", **project_overview(name)})
    return sorted(entries, key=lambda e: e["name"].lower())
