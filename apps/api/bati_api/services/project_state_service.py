"""
Workflow state service (``<project>.state.json``).

Purpose
-------
Record what has happened to each gene in the web workflow: accepted in
BSniffer (with combination, score and hits), skipped, no hits, GeneTuner
started / draft / completed, and the BGmix run status.

Why this file exists
--------------------
BATI itself keeps its results as files; the web UI needs a little more (what
is pending, drafts, which hits are already used by another gene). This
module owns that JSON file and its format.

Storage format
--------------
Paths are stored like in the ``.gt`` file (``results/geneA/geneA.xml``) and
resolved when read, so the file works in local mode and in Docker. Files
written by older versions with absolute paths are converted on use.

Main entry points
-----------------
``get_project_state``, ``record_bsniffer_acceptance``, ``mark_gene_skipped``,
``mark_gene_no_hits``, ``get_all_bsniffer_genes``, ``mark_genetuner_*``,
``save_genetuner_draft``, ``mark_bgmix_started``, ``record_bgmix_completion``,
``get_bgmix_state``, ``annotate_tbn_used_hits``.
"""

from __future__ import annotations

import json
import ntpath
import os
import re
import time
from typing import Any

from .gt_service import read_gt
from .project_service import get_project_metadata
from .project_registry import get_project_state_file_path
from .validation import validate_project_name
from ..infrastructure.paths import resolve_path, to_container_accessible_path


# -----------------------------
# Internal helpers
# -----------------------------

def _natural_sort_key(value: str) -> list[tuple[int, Any]]:
    """Sort strings so numeric suffixes compare by number, not text."""
    return [
        (1, int(part)) if part.isdigit() else (0, part.lower())
        for part in re.split(r"(\d+)", value)
    ]


def get_project_state_path(project_name: str) -> str:
    """Return the workflow-state JSON path for a project."""
    base_name = validate_project_name(project_name)
    return get_project_state_file_path(base_name)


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


# State files store paths the way the .gt file does (relative to the
# workspace root, e.g. ``results/geneA/geneA.xml``) so they keep working in
# local mode, in Docker and on another machine. Gene file paths are always
# derived from the .gt ``basepath``; only ``bgmix_summary_path`` is free-form.
_GENE_PATH_FIELDS = ("gene_dir", "info_path", "xml_path", "seq_path")


def _gene_relative_paths(basepath: str, gene_name: str) -> dict[str, str]:
    gene_dir = f"{basepath.replace(chr(92), '/').rstrip('/')}/{gene_name}"
    return {
        "gene_dir": gene_dir,
        "info_path": f"{gene_dir}/info.txt",
        "xml_path": f"{gene_dir}/{gene_name}.xml",
        "seq_path": f"{gene_dir}/{gene_name}.seq",
    }


def _basepath(project_name: str) -> str | None:
    try:
        return read_gt(project_name).get("basepath") or None
    except (FileNotFoundError, ValueError):
        return None


def _results_dir(project_name: str) -> str | None:
    basepath = _basepath(project_name)
    if not basepath:
        return None
    return resolve_path(basepath, workspace_root=_get_workspace_root(project_name))


def _state_from_disk(project_name: str, data: dict[str, Any]) -> dict[str, Any]:
    """Turn stored (portable or legacy absolute) paths into usable ones."""
    workspace_root = _get_workspace_root(project_name)
    basepath = _basepath(project_name)

    genes = data.get("genes")
    if basepath and isinstance(genes, dict):
        for gene_name, gene in genes.items():
            if isinstance(gene, dict) and any(field in gene for field in _GENE_PATH_FIELDS):
                for field, rel in _gene_relative_paths(basepath, gene_name).items():
                    gene[field] = resolve_path(rel, workspace_root=workspace_root)

    summary = data.get("bgmix_summary_path")
    if isinstance(summary, str) and summary:
        if os.path.isabs(summary) or re.match(r"^[A-Za-z]:[\\/]", summary):
            # Legacy absolute path written by another setup: BGmix copies the
            # summary into the results folder, so a file there wins.
            results_dir = _results_dir(project_name)
            candidate = os.path.join(results_dir, ntpath.basename(summary)) if results_dir else ""
            resolved = candidate if candidate and os.path.exists(candidate) else to_container_accessible_path(summary)
        else:
            resolved = resolve_path(summary, workspace_root=workspace_root)
        data["bgmix_summary_path"] = resolved
    return data


def _state_to_disk(project_name: str, data: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``data`` with paths in portable form."""
    data = json.loads(json.dumps(data))
    basepath = _basepath(project_name)

    genes = data.get("genes")
    if basepath and isinstance(genes, dict):
        for gene_name, gene in genes.items():
            if isinstance(gene, dict) and any(field in gene for field in _GENE_PATH_FIELDS):
                gene.update(_gene_relative_paths(basepath, gene_name))

    summary = data.get("bgmix_summary_path")
    if isinstance(summary, str) and os.path.isabs(summary):
        results_dir = _results_dir(project_name)
        if basepath and results_dir:
            rel = os.path.relpath(summary, results_dir)
            if rel != ".." and not rel.startswith(".." + os.sep):
                data["bgmix_summary_path"] = f"{basepath.replace(chr(92), '/').rstrip('/')}/{rel.replace(os.sep, '/')}"
    return data


def _read_project_state(project_name: str) -> dict[str, Any]:
    path = get_project_state_path(project_name)

    if not os.path.exists(path):
        return _ensure_project_state(project_name)

    with open(path, "r", encoding="utf-8") as f:
        return _state_from_disk(project_name, json.load(f))


def _write_project_state(project_name: str, data: dict[str, Any]) -> None:
    path = get_project_state_path(project_name)
    os.makedirs(os.path.dirname(path), exist_ok=True)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(_state_to_disk(project_name, data), f, indent=2)


# -----------------------------
# Public API
# -----------------------------

def get_project_state(project_name: str) -> dict[str, Any]:
    """The whole workflow state, with paths resolved for this process."""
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

    workspace_root = _get_workspace_root(project_name)
    gene_paths = {
        field: resolve_path(rel, workspace_root=workspace_root)
        for field, rel in _gene_relative_paths(basepath, gene_name).items()
    }

    gene_entry = {
        "status": "accepted",
        "selected_combination": selected_combination,
        "combination_hits": combination_hits or [],
        "raw_score": raw_score,
        "contig_tbn": contig_tbn,
        **gene_paths,
        "ready_for_genetuner": True,
        "genetuner_started": False,
        "genetuner_completed": False,
    }

    data.setdefault("genes", {})
    data["genes"][gene_name] = gene_entry

    _write_project_state(project_name, data)


def mark_gene_skipped(project_name: str, gene_name: str) -> None:
    """Record that the user passed on a gene in BSniffer."""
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
    """Record that BSniffer found no hits for a gene."""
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
            
    # Sort naturally for easier navigation: gene_9 before gene_10.
    gene_list.sort(key=lambda x: _natural_sort_key(x["name"]))
    return gene_list


def save_genetuner_draft(project_name: str, gene_name: str, draft_state: dict[str, Any]) -> None:
    """Persist a GeneTuner draft so the user can resume later."""
    data = _ensure_project_state(project_name)
    data.setdefault("genes", {})

    gene = data["genes"].get(gene_name)
    if not gene or not isinstance(gene, dict):
        return

    gene["genetuner_draft"] = draft_state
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


def _contig_key(contig_name: str | None) -> str:
    """Normalize BATI contig labels enough to compare TBN, XML, and UI state."""
    if not contig_name:
        return ""
    value = contig_name.strip().lstrip(">").lstrip("_").strip()
    return value.split()[0] if value else ""


def get_accepted_hit_marks(project_name: str, *, exclude_gene: str | None = None) -> dict[str, dict[int, list[str]]]:
    """
    Return accepted BSniffer hits grouped by normalized contig key.

    BATI's terminal tools may write different textual forms of the same contig
    header in `.tbn`, XML, and HTML outputs. The web app records the accepted
    hit indices at acceptance time, so use that state for display annotations.
    """
    data = _ensure_project_state(project_name)
    genes = data.get("genes", {})
    marks: dict[str, dict[int, list[str]]] = {}

    for gene_name, gene_info in genes.items():
        if exclude_gene and gene_name == exclude_gene:
            continue
        if not isinstance(gene_info, dict):
            continue
        if gene_info.get("status") != "accepted":
            continue

        contig = _contig_key(gene_info.get("contig_tbn"))
        hit_indices = gene_info.get("combination_hits")
        if not contig or not isinstance(hit_indices, list):
            continue

        for hit_index in hit_indices:
            if not isinstance(hit_index, int):
                continue
            marks.setdefault(contig, {}).setdefault(hit_index, []).append(str(gene_name))

    return marks


def _ranges_overlap(a_from: int, a_to: int, b_from: int, b_to: int) -> bool:
    a_min, a_max = sorted((a_from, a_to))
    b_min, b_max = sorted((b_from, b_to))
    return a_min <= b_max and b_min <= a_max


def _accepted_exons(project_name: str, *, exclude_gene: str | None = None) -> dict[str, list[dict[str, Any]]]:
    import xml.etree.ElementTree as ET

    data = _ensure_project_state(project_name)
    genes = data.get("genes", {})
    exons: dict[str, list[dict[str, Any]]] = {}

    for gene_name, gene_info in genes.items():
        if exclude_gene and gene_name == exclude_gene:
            continue
        if not isinstance(gene_info, dict) or gene_info.get("status") != "accepted":
            continue

        xml_path = gene_info.get("xml_path")
        if not isinstance(xml_path, str) or not os.path.exists(xml_path):
            continue

        try:
            root = ET.parse(xml_path).getroot()
        except ET.ParseError:
            continue

        for exon in root.findall(".//exon"):
            contig = _contig_key(exon.findtext("chromosome"))
            from_text = exon.findtext("template/from")
            to_text = exon.findtext("template/to")
            if not contig or not from_text or not to_text:
                continue
            try:
                from_pos = int(from_text.strip())
                to_pos = int(to_text.strip())
            except ValueError:
                continue

            exons.setdefault(contig, []).append({
                "gene": str(gene_name),
                "from": from_pos,
                "to": to_pos,
            })

    return exons


def _coordinate_marks_from_tbn(project_name: str, gene_name: str, tbn_content: str) -> dict[str, dict[int, list[str]]]:
    exons = _accepted_exons(project_name, exclude_gene=gene_name)
    marks: dict[str, dict[int, list[str]]] = {}
    current_contig = ""
    current_hit: int | None = None
    current_positions: list[int] = []

    def finalize_hit() -> None:
        if current_hit is None or not current_contig or not current_positions:
            return
        hit_from = min(current_positions)
        hit_to = max(current_positions)
        for exon in exons.get(current_contig, []):
            if _ranges_overlap(hit_from, hit_to, int(exon["from"]), int(exon["to"])):
                marks.setdefault(current_contig, {}).setdefault(current_hit, []).append(str(exon["gene"]))

    for line in tbn_content.splitlines():
        if line.startswith(">"):
            finalize_hit()
            current_contig = _contig_key(line)
            current_hit = None
            current_positions = []
            continue

        hit_match = re.match(r"^(\d+)\s+(?:<---|--->)", line)
        if hit_match:
            finalize_hit()
            current_hit = int(hit_match.group(1))
            current_positions = []
            continue

        subject_match = re.match(r"^Sbjct\s+(\d+)\s+.*\s+(\d+)\s*$", line)
        if subject_match:
            current_positions.extend([int(subject_match.group(1)), int(subject_match.group(2))])

    finalize_hit()
    return marks


def annotate_tbn_used_hits(project_name: str, gene_name: str, tbn_content: str) -> str:
    """Render web-side `*gene*` used-hit markers into a BSniffer TBN view."""
    marks = get_accepted_hit_marks(project_name, exclude_gene=gene_name)
    coordinate_marks = _coordinate_marks_from_tbn(project_name, gene_name, tbn_content)
    if not marks and not coordinate_marks:
        return tbn_content

    current_contig = ""
    annotated_lines: list[str] = []

    for line in tbn_content.splitlines(keepends=True):
        newline = ""
        body = line
        if body.endswith("\r\n"):
            body, newline = body[:-2], "\r\n"
        elif body.endswith("\n"):
            body, newline = body[:-1], "\n"

        if body.startswith(">"):
            current_contig = _contig_key(body)
            annotated_lines.append(line)
            continue

        hit_match = re.match(r"^(\d+)(\s+(?:<---|--->))(\s*)(.*)$", body)
        if not hit_match or not current_contig:
            annotated_lines.append(line)
            continue

        hit_index = int(hit_match.group(1))
        used_genes = []
        used_genes.extend(marks.get(current_contig, {}).get(hit_index, []))
        used_genes.extend(coordinate_marks.get(current_contig, {}).get(hit_index, []))
        if not used_genes:
            annotated_lines.append(line)
            continue

        existing = hit_match.group(4)
        if "*" in existing:
            annotated_lines.append(line)
            continue

        label = "*{}*".format(",".join(sorted(set(used_genes))))
        annotated_lines.append(
            f"{hit_match.group(1)}{hit_match.group(2)} {label}{newline}"
        )

    return "".join(annotated_lines)
