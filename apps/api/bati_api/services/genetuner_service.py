"""
GeneTuner service.

Purpose
-------
Choose which accepted gene to edit, run the patched GeneTuner in ``--webout``
mode (it answers every key with a JSON description of the gene model), and
keep drafts and completion in the workflow state.

Why this file exists
--------------------
The page talks JSON with GeneTuner through ``bati_runner``; validating those
answers and deciding which gene comes next is application logic.

In a multi-genome project the chooser also lists the ready genes of the
other genomes (``ready_genes_by_genome``), so the user can keep editing
without going back to the home page.

Main entry points
-----------------
``choose_gene``, ``ready_genes_by_genome``, ``start``, ``send_action``,
``autosave``, ``close``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

from .bati_runner import send_genetuner_action, start_genetuner_session, stop_genetuner_session
from .multigenome_service import group_genomes
from .project_service import load_project_metadata
from .project_state_service import (
    get_project_state,
    mark_genetuner_completed,
    mark_genetuner_started,
    save_genetuner_draft,
)
from .run_service import log_project_error


class GeneTunerError(RuntimeError):
    """GeneTuner did not produce usable output (message is user-facing)."""


@dataclass(frozen=True)
class GeneChoice:
    """Which gene to open, or the list to choose from when it is ambiguous."""

    gene: Optional[str] = None
    candidates: list[dict[str, Any]] = field(default_factory=list)

    @property
    def needs_user_choice(self) -> bool:
        return self.gene is None and len(self.candidates) > 1


def ready_genes(project_name: str) -> list[dict[str, Any]]:
    """Genes accepted in BSniffer and not yet completed in GeneTuner."""
    genes = get_project_state(project_name).get("genes", {})
    return [
        {
            "name": name,
            "has_draft": bool(info.get("genetuner_draft")),
            "is_started": bool(info.get("genetuner_started")),
        }
        for name, info in genes.items()
        if isinstance(info, dict) and info.get("ready_for_genetuner") and not info.get("genetuner_completed")
    ]


def choose_gene(project_name: str, requested: str | None = None) -> GeneChoice:
    """Pick the gene to open: the requested one, else a draft, else the only one."""
    candidates = ready_genes(project_name)
    names = [c["name"] for c in candidates]

    if requested and requested in names:
        return GeneChoice(gene=requested, candidates=candidates)
    draft = next((c["name"] for c in candidates if c["has_draft"]), None)
    if draft:
        return GeneChoice(gene=draft, candidates=candidates)
    if len(candidates) == 1:
        return GeneChoice(gene=names[0], candidates=candidates)
    return GeneChoice(gene=None, candidates=candidates)


def ready_genes_by_genome(project_name: str) -> list[dict[str, Any]]:
    """Ready genes per genome for the chooser: this project, or every genome of its group.

    Each item: ``label`` (None for a single-genome project), ``project``,
    ``gt_filename``, ``current`` and ``genes`` (as ``ready_genes``).
    """
    genomes = group_genomes(project_name) or [
        {"label": None, "project": project_name, "gt_filename": f"{project_name}.gt", "current": True}
    ]
    sections = []
    for genome in genomes:
        try:
            genes = ready_genes(genome["project"])
        except Exception as exc:
            log_project_error(genome["project"], context="genetuner.ready_genes", error=exc)
            genes = []
        sections.append({**genome, "genes": genes})
    return sections


def _parse(project_name: str, raw: str, context: str, details: dict) -> dict[str, Any]:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        log_project_error(project_name, context=context, error=exc, details={**details, "response": raw[-4000:]})
        raise


def start(project_name: str, gt_filename: str, gene: str) -> tuple[str, dict[str, Any]]:
    """Open GeneTuner on a gene; return ``(session_id, gene model)``."""
    session_id, raw = start_genetuner_session(
        project_name=project_name,
        gt_filename=gt_filename,
        gene=gene,
        project_metadata=load_project_metadata(project_name),
    )
    details = {"gene": gene, "session_id": session_id}
    try:
        payload = _parse(project_name, raw, "genetuner.initial_json", details)
    except json.JSONDecodeError:
        stop_genetuner_session(session_id)
        raise GeneTunerError(
            "GeneTuner did not return valid initial JSON. Check the BATI container logs "
            "for the underlying GeneTuner/BLAST error."
        )

    if not payload.get("full_seq"):
        stop_genetuner_session(session_id)
        contig = payload.get("contig", {}).get("chr", "unknown contig") if isinstance(payload, dict) else "unknown contig"
        log_project_error(
            project_name,
            context="genetuner.sequence_missing",
            message="GeneTuner did not return full sequence data.",
            details={**details, "contig": contig},
        )
        raise GeneTunerError(
            f"GeneTuner could not load sequence data for {contig}. Check that the FASTA header "
            "used by the TBN file is present in the selected reference genome."
        )

    mark_genetuner_started(project_name, gene)
    return session_id, payload


def send_action(project_name: str, session_id: str, action: str) -> dict[str, Any]:
    """Send one GeneTuner key/command and return the new gene model."""
    raw = send_genetuner_action(session_id, action)
    try:
        return _parse(project_name, raw, "genetuner.action_json", {"session_id": session_id, "action": action})
    except json.JSONDecodeError:
        raise GeneTunerError("GeneTuner returned invalid JSON after action.")


def autosave(project_name: str, gene: str, exon_state: str) -> None:
    """Store the page's exon state as a draft to resume later."""
    try:
        draft = json.loads(exon_state)
    except json.JSONDecodeError as exc:
        log_project_error(project_name, context="genetuner.autosave_json", error=exc, details={"gene": gene})
        draft = {"raw": exon_state}
    save_genetuner_draft(project_name, gene, draft)


def close(project_name: str, session_id: str, gene: str | None, completed: bool) -> None:
    """Stop GeneTuner; mark the gene completed if the user said so."""
    stop_genetuner_session(session_id)
    if gene and completed:
        mark_genetuner_completed(project_name, gene)
