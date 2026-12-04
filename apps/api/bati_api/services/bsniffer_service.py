"""
BSniffer service.

Purpose
-------
Drive BSniffer gene by gene: open the next pending gene, read what BSniffer
is showing (gene, contig, combination, score, hits), apply the user's choice
and record it in the workflow state.

Why this file exists
--------------------
BSniffer is a terminal program; ``bati_runner`` only sends keys and collects
its output. Interpreting that output and deciding what each choice means for
the project (accepted, skipped, no hits) is application logic and lives here.

In a multi-genome project the gene navigator lists the genes of every
genome, and when one genome has no pending genes left the next genome with
pending genes is opened (``next_pending_gene``).

Main entry points
-----------------
``first_pending_gene``, ``next_pending_gene``, ``open_gene``,
``session_view``, ``apply_action``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Optional

from .bati_runner import (
    get_bsniffer_session,
    refresh_bsniffer_session_output,
    send_bsniffer_action,
    start_bsniffer_session,
    stop_bsniffer_session,
)
from .gt_service import get_results_dir
from .multigenome_service import display_name, genome_of_project, group_genomes
from .project_service import load_project_metadata
from .project_state_service import (
    annotate_tbn_used_hits,
    get_all_bsniffer_genes,
    mark_gene_no_hits,
    mark_gene_skipped,
    record_bsniffer_acceptance,
)
from .run_service import log_project_error

# Web action → key sent to BSniffer's menu.
ACTION_KEYS = {
    "accept_combination": "1",
    "previous_combination": "2",
    "next_combination": "3",
    "previous_contig": "4",
    "next_contig": "5",
    "enter_manually": "6",
    "pass_gene": "pass_gene",  # handled specially by bati_runner
}
_ACCEPT_ACTIONS = ("accept_combination", "enter_manually")


@dataclass(frozen=True)
class ActionOutcome:
    """Result of a BSniffer action.

    ``finished_gene`` is set when BSniffer closed after the action (the gene
    was accepted or skipped and this session is over); ``verb`` says which.
    """

    finished_gene: Optional[str] = None
    verb: str = ""


# ── reading BSniffer's screen ────────────────────────────────────────────────

def parse_bsniffer_stdout(stdout: str) -> dict[str, Any]:
    """Extract the current gene, contig, combination, score and hits."""
    gene_match = re.findall(r"\n([^\n]+)\nContig:", stdout)
    contig_match = re.findall(r"Contig:\s*([^\n]+)", stdout)
    combination_match = re.findall(r"Combination:\s*(\d+)", stdout)
    score_match = re.findall(r"Raw score:\s*([^\n]+)", stdout)
    combo_hits_match = re.findall(r"Raw score:\s*[^\n]+\n([0-9,\s]+)", stdout)

    combination_hits: list[int] | None = None
    if combo_hits_match:
        raw_hits = combo_hits_match[-1].strip()
        combination_hits = [int(x.strip()) for x in raw_hits.split(",") if x.strip().isdigit()] if raw_hits else []

    if not gene_match:
        return {
            "gene": None,
            "gene_label": None,
            "contig": None,
            "combination": None,
            "raw_score": None,
            "combination_hits": None,
        }

    return {
        "gene": gene_match[-1].strip(),
        "gene_label": gene_match[-1].strip(),
        "contig": contig_match[-1].strip() if contig_match else None,
        "combination": int(combination_match[-1]) if combination_match else None,
        "raw_score": score_match[-1].strip() if score_match else None,
        "combination_hits": combination_hits,
    }


def gene_tbn_path(project_name: str, gene_name: str) -> str:
    """The ``.tbn`` BSniffer writes for a gene, under ``results/<gene>/``."""
    return os.path.join(get_results_dir(project_name), gene_name, f"{gene_name}.tbn")


def build_view_context(project_name: str, session_id: str, stdout: str) -> dict[str, Any] | None:
    """Everything the BSniffer page shows, or None while BSniffer is loading."""
    state = parse_bsniffer_stdout(stdout)
    gene_name = state["gene"]
    if not isinstance(gene_name, str) or not gene_name:
        return None

    tbn_path = gene_tbn_path(project_name, gene_name)
    if os.path.exists(tbn_path):
        with open(tbn_path, "r", encoding="utf-8", errors="replace") as f:
            tbn_content = annotate_tbn_used_hits(project_name, gene_name, f.read())
    else:
        tbn_content = f"TBN file not found: {tbn_path}"

    found = genome_of_project(project_name)
    genomes = [
        {**genome, "genes": genome_genes(genome["project"])}
        for genome in group_genomes(project_name)
    ]
    return {
        "project_name": project_name,
        "display_name": display_name(project_name),
        "genome_label": found[1] if found else None,
        "genomes": genomes,  # empty for a single-genome project
        "session_id": session_id,
        "gene_name": gene_name,
        "contig_name": state["contig"],
        "combination": state["combination"],
        "raw_score": state["raw_score"],
        "combination_hits": state["combination_hits"],
        "tbn_content": tbn_content,
        "all_genes": get_all_bsniffer_genes(project_name),
    }


def session_view(project_name: str, session_id: str) -> tuple[str, dict[str, Any] | None]:
    """Refresh a session's output; return ``(stdout, page context or None)``.

    Raises KeyError for an unknown session.
    """
    get_bsniffer_session(session_id)
    try:
        refresh_bsniffer_session_output(session_id, timeout_s=1.0)
    except Exception as exc:
        log_project_error(project_name, context="bsniffer.refresh", error=exc, details={"session_id": session_id})
    stdout = get_bsniffer_session(session_id).transcript
    return stdout, build_view_context(project_name, session_id, stdout)


# ── opening genes ────────────────────────────────────────────────────────────

def first_pending_gene(project_name: str) -> str | None:
    """The first gene (natural order) not yet accepted, skipped or without hits."""
    for gene in get_all_bsniffer_genes(project_name):
        if gene["status"] == "pending":
            return gene["name"]
    return None


def genome_genes(project_name: str) -> list[dict[str, Any]]:
    """Genes of one genome for the navigator (empty if they cannot be read)."""
    try:
        return get_all_bsniffer_genes(project_name)
    except Exception as exc:
        log_project_error(project_name, context="bsniffer.list_genes", error=exc)
        return []


def next_pending_gene(project_name: str) -> tuple[str, str] | None:
    """``(project, gene)`` to open next: this genome first, then the others of its group."""
    gene = first_pending_gene(project_name)
    if gene:
        return project_name, gene
    genomes = group_genomes(project_name)
    current = next((i for i, g in enumerate(genomes) if g["current"]), -1)
    # Continue with the genomes after this one, then wrap around.
    for genome in genomes[current + 1:] + genomes[:max(current, 0)]:
        if genome["current"]:
            continue
        try:
            gene = first_pending_gene(genome["project"])
        except Exception as exc:
            log_project_error(genome["project"], context="bsniffer.next_genome", error=exc)
            continue
        if gene:
            return genome["project"], gene
    return None


def open_gene(project_name: str, gt_filename: str, gene_name: str) -> str | None:
    """Start BSniffer on a gene and return the session id.

    Returns None when BSniffer reports no hits for the gene; the gene is then
    marked ``no_hits`` so the next call moves on.
    """
    try:
        session_id, _ = start_bsniffer_session(
            project_name, gt_filename, gene_name=gene_name, project_metadata=load_project_metadata(project_name)
        )
    except ValueError as exc:
        if str(exc).startswith("NO_HITS_FOUND"):
            mark_gene_no_hits(project_name, gene_name)
            return None
        raise
    return session_id


# ── applying the user's choice ───────────────────────────────────────────────

def _manual_hits(manual_combination: str) -> list[int]:
    return [int(x) for x in re.split(r"\D+", manual_combination.strip()) if x.isdigit()]


def apply_action(
    project_name: str,
    session_id: str,
    action: str,
    manual_combination: str | None = None,
) -> ActionOutcome:
    """Send a web action to BSniffer and record accept/skip decisions.

    Raises KeyError for an unknown session and ValueError for an unknown
    action or a manual entry without combination.
    """
    session = get_bsniffer_session(session_id)
    if action not in ACTION_KEYS:
        raise ValueError(f"Unsupported BSniffer action: {action}")
    if action == "enter_manually" and not manual_combination:
        raise ValueError("manual_combination is required for enter_manually action")

    # What BSniffer showed when the user chose: this is what gets recorded.
    before = parse_bsniffer_stdout(session.transcript)
    gene = before["gene"] if isinstance(before["gene"], str) and before["gene"] else None
    if action in (*_ACCEPT_ACTIONS, "pass_gene") and not gene:
        raise RuntimeError("Could not determine the current gene before the BSniffer action")

    send_bsniffer_action(
        session_id,
        ACTION_KEYS[action],
        manual_combination=manual_combination if action == "enter_manually" else None,
    )

    if action in _ACCEPT_ACTIONS:
        hits = before["combination_hits"]
        if action == "enter_manually":
            hits = _manual_hits(manual_combination or "") or hits
        record_bsniffer_acceptance(
            project_name,
            gene,
            selected_combination=before["combination"] if isinstance(before["combination"], int) else None,
            combination_hits=hits if isinstance(hits, list) else None,
            raw_score=before["raw_score"],
            contig_tbn=before["contig"] if isinstance(before["contig"], str) else None,
        )
    elif action == "pass_gene":
        mark_gene_skipped(project_name, gene)

    try:
        alive = get_bsniffer_session(session_id).process.isalive()
    except KeyError:
        alive = False
    if alive:
        return ActionOutcome()

    stop_bsniffer_session(session_id)
    if action == "pass_gene":
        return ActionOutcome(finished_gene=gene, verb="Skipped")
    if action in _ACCEPT_ACTIONS:
        return ActionOutcome(finished_gene=gene, verb="Accepted")
    return ActionOutcome()
