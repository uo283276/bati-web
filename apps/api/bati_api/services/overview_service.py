"""
Overview service.

Purpose
-------
Build the project cards of the home page: gene progress per status, notes,
and whether the summary and the BGmix result exist.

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
from .project_registry import list_gt_projects
from .project_service import list_project_notes
from .project_state_service import get_all_bsniffer_genes, get_bgmix_state
from .run_service import log_project_error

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
        "summary_completed": has_file("summary.txt"),
    }


def list_project_overviews() -> list[dict[str, Any]]:
    """Cards for every registered project, in name order."""
    return [project_overview(filename[:-3]) for filename in list_gt_projects()]
