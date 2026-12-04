"""
Multi-genome projects.

Purpose
-------
Let one project annotate the same query genes in several genomes. The user
sees one project with one card per genome; underneath, every genome is an
ordinary BATI project with its own ``.gt`` file:

    perf_human                    group (index.json → "groups")
     ├─ estur  → perf_human__estur.gt   dbpath = estur genome
     └─ guppy  → perf_human__guppy.gt   dbpath = guppy genome

Each genome gets its own folders inside the workspace root::

    <workspace_root>/<genome>/prots/     copy of the query proteins
    <workspace_root>/<genome>/seqs/      copy of the nucleotide sequences (optional)
    <workspace_root>/<genome>/tbn/       TBEX output
    <workspace_root>/<genome>/results/   BSniffer / GeneTuner / BGmix output

Why this file exists
--------------------
BATI reads a single genome (``dbpath``) per ``.gt`` file, and the Perl tools
should stay unchanged. Grouping ordinary BATI projects keeps TBEX, BSniffer,
GeneTuner, BGmix and summary working exactly as before; this module only
creates the genome projects, remembers which belong together and answers
"which genomes are next to this one" for navigation.

The query sequences are copied per genome because BATI finds a gene's query
by file name (``ppath/<gene>.aa``): "copy gene" (``hsa_PRF1_2``) and "rename
gene" write there, and each species has its own number of copies.

Main entry points
-----------------
``create_multigenome_project``, ``add_genome``, ``get_group``,
``group_genomes``, ``genome_of_project``, ``display_name``,
``build_copy_table``.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from typing import Any

from ..infrastructure.paths import to_container_accessible_path, to_user_visible_path
from .project_registry import (
    find_group_of_project,
    get_group_record,
    get_project_record,
    list_group_records,
    save_group_record,
)
from .project_service import ProjectCreateInput, create_gt_project, delete_gt_project, validate_workspace_root
from .validation import validate_project_name

# <group>__<genome> is the name of each genome's BATI project.
GENOME_PROJECT_SEPARATOR = "__"
_GENOME_LABEL_RE = re.compile(r"[A-Za-z0-9_.-]{1,32}")
_GENOME_SUBFOLDERS = ("prots", "seqs", "tbn", "results")


@dataclass(frozen=True)
class GenomeInput:
    """One genome of a multi-genome project: a short label and its FASTA file (host path)."""

    label: str
    genome_path: str


@dataclass(frozen=True)
class MultiGenomeCreateInput:
    """The new-project form in multi-genome mode (host paths)."""

    project_name: str
    workspace_root: str
    prots_path: str
    nucs_path: str
    aa_ext: str
    nt_ext: str
    genomes: tuple[GenomeInput, ...]


# ── names ────────────────────────────────────────────────────────────────────

def validate_genome_label(label: str) -> str:
    """Return the label or raise ValueError (letters, numbers, _ . -; max 32)."""
    label = (label or "").strip()
    if not _GENOME_LABEL_RE.fullmatch(label):
        raise ValueError(f"Invalid genome name '{label}'. Use letters, numbers, _, ., - (max 32).")
    if GENOME_PROJECT_SEPARATOR in label:
        raise ValueError(f"Genome name '{label}' cannot contain '{GENOME_PROJECT_SEPARATOR}'.")
    return label


def genome_project_name(group_name: str, label: str) -> str:
    """Name of the BATI project that holds ``label`` inside ``group_name``."""
    name = f"{group_name}{GENOME_PROJECT_SEPARATOR}{label}"
    try:
        return validate_project_name(name)
    except ValueError:
        raise ValueError(f"Project name plus genome name is too long: {name} (max 64 characters).") from None


def genome_of_project(project_name: str) -> tuple[str, str] | None:
    """``(group name, genome label)`` if the project is a genome of a group."""
    found = find_group_of_project(project_name)
    if not found:
        return None
    record, label = found
    return record["name"], label


def display_name(project_name: str) -> str:
    """How pages name a project: ``perf_human · estur`` for a genome, else the name."""
    found = genome_of_project(project_name)
    return f"{found[0]} · {found[1]}" if found else project_name


# ── reading groups ───────────────────────────────────────────────────────────

def get_group(group_name: str) -> dict[str, Any]:
    """A group's record (FileNotFoundError if there is no such group)."""
    record = get_group_record(group_name)
    if not record:
        raise FileNotFoundError(f"Multi-genome project not found: {group_name}")
    return record


def list_groups() -> list[dict[str, Any]]:
    """All groups, by name."""
    return [list_group_records()[name] for name in sorted(list_group_records())]


def group_genomes(project_name: str) -> list[dict[str, Any]]:
    """The genomes of the project's group, in order, for navigation.

    Each item: ``label``, ``project``, ``gt_filename`` and ``current`` (True
    for ``project_name``). Genomes whose BATI project no longer exists are
    left out. A project that is not part of a group gets an empty list.
    """
    found = find_group_of_project(project_name)
    if not found:
        return []
    record, _ = found
    genomes = []
    for genome in record.get("genomes") or []:
        name = genome.get("project")
        if not name or not get_project_record(name):
            continue
        genomes.append({
            "label": genome.get("label", name),
            "project": name,
            "gt_filename": f"{name}.gt",
            "current": name == project_name,
        })
    return genomes


# ── creating ─────────────────────────────────────────────────────────────────

def _accessible_dir(path: str, label: str, *, required: bool) -> str:
    if not (path or "").strip():
        if required:
            raise ValueError(f"{label} is required.")
        return ""
    accessible = to_container_accessible_path(path.strip())
    if not os.path.isdir(accessible):
        raise ValueError(f"{label} was not found or is not mounted in BATI Web: {path}")
    return accessible


def _check_genome_file(genome: GenomeInput) -> None:
    if not (genome.genome_path or "").strip():
        raise ValueError(f"Genome '{genome.label}': the FASTA file is required.")
    if not os.path.isfile(to_container_accessible_path(genome.genome_path.strip())):
        raise ValueError(
            f"Genome '{genome.label}': file not found or not mounted in BATI Web: {genome.genome_path}"
        )


def _count_sequences(folder: str, extension: str) -> int:
    """How many ``*.<extension>`` files ``folder`` has."""
    suffix = f".{extension.lstrip('.')}"
    return sum(1 for name in os.listdir(folder) if name.endswith(suffix) and os.path.isfile(os.path.join(folder, name)))


def _copy_sequences(source_dir: str, dest_dir: str, extension: str) -> int:
    """Copy ``*.<extension>`` files from ``source_dir``; return how many."""
    os.makedirs(dest_dir, exist_ok=True)
    suffix = f".{extension.lstrip('.')}"
    copied = 0
    for name in sorted(os.listdir(source_dir)):
        src = os.path.join(source_dir, name)
        if name.endswith(suffix) and os.path.isfile(src):
            shutil.copy2(src, os.path.join(dest_dir, name))
            copied += 1
    return copied


def _check_genome_folder_free(root_accessible: str, label: str) -> None:
    for sub in _GENOME_SUBFOLDERS:
        folder = os.path.join(root_accessible, label, sub)
        if os.path.isdir(folder) and os.listdir(folder):
            raise FileExistsError(
                f"Genome '{label}': {to_user_visible_path(folder)} already has files. "
                "Choose another genome name or another workspace root."
            )


def _remove_folders(folders: list[str]) -> None:
    for folder in reversed(folders):
        shutil.rmtree(folder, ignore_errors=True)


def _create_genome_project(group: dict[str, Any], genome: GenomeInput) -> tuple[str, list[str]]:
    """Create the folders and the BATI project of one genome.

    Returns the project name and the folders this call created (to undo it).
    On failure, those folders are removed again.
    """
    root = to_container_accessible_path(group["workspace_root"])
    genome_dir = os.path.join(root, genome.label)
    created = [d for d in (genome_dir, *(os.path.join(genome_dir, s) for s in _GENOME_SUBFOLDERS))
               if not os.path.exists(d)]
    project_name = genome_project_name(group["name"], genome.label)
    try:
        prots = os.path.join(genome_dir, "prots")
        if not _copy_sequences(to_container_accessible_path(group["prots_source"]), prots, group["aa_ext"]):
            raise ValueError(
                f"No .{group['aa_ext']} files found in the protein folder {group['prots_source']}."
            )
        nucs = ""
        if group.get("nucs_source"):
            nucs = os.path.join(genome_dir, "seqs")
            _copy_sequences(to_container_accessible_path(group["nucs_source"]), nucs, group["nt_ext"])
        for sub in ("tbn", "results"):
            os.makedirs(os.path.join(genome_dir, sub), exist_ok=True)

        create_gt_project(ProjectCreateInput(
            project_name=project_name,
            workspace_root=group["workspace_root"],
            results_path=to_user_visible_path(os.path.join(genome_dir, "results")),
            tbn_path=to_user_visible_path(os.path.join(genome_dir, "tbn")),
            prots_path=to_user_visible_path(prots),
            aa_ext=group["aa_ext"],
            nucs_path=to_user_visible_path(nucs) if nucs else "",
            nt_ext=group["nt_ext"],
            dbpath=genome.genome_path.strip(),
        ))
    except Exception:
        _remove_folders(created)
        raise
    return project_name, created


def create_multigenome_project(data: MultiGenomeCreateInput) -> dict[str, Any]:
    """Create a project with one BATI project per genome; return the group record.

    Everything is validated before anything is written. If a genome fails
    halfway, the genomes already created are deleted again.
    """
    name = validate_project_name(data.project_name)
    if GENOME_PROJECT_SEPARATOR in name:
        raise ValueError(f"Project name cannot contain '{GENOME_PROJECT_SEPARATOR}'.")
    if get_group_record(name) or get_project_record(name):
        raise FileExistsError(f"Project {name} already exists.")
    if not data.genomes:
        raise ValueError("Add at least one genome.")

    workspace_root = validate_workspace_root(data.workspace_root)
    root_accessible = to_container_accessible_path(workspace_root)
    prots = _accessible_dir(data.prots_path, "Protein sequences folder", required=True)
    nucs = _accessible_dir(data.nucs_path, "Nucleotide sequences folder", required=False)
    aa_ext = (data.aa_ext or "aa").strip().lstrip(".")
    nt_ext = (data.nt_ext or "seq").strip().lstrip(".")
    if not _count_sequences(prots, aa_ext):
        raise ValueError(f"No .{aa_ext} files found in the protein folder {data.prots_path}.")

    labels: set[str] = set()
    genomes = []
    for genome in data.genomes:
        genome = GenomeInput(validate_genome_label(genome.label), genome.genome_path)
        if genome.label.lower() in labels:
            raise ValueError(f"Genome name '{genome.label}' is used twice.")
        labels.add(genome.label.lower())
        _check_genome_file(genome)
        _check_genome_folder_free(root_accessible, genome.label)
        if get_project_record(genome_project_name(name, genome.label)):
            raise FileExistsError(f"Project {genome_project_name(name, genome.label)} already exists.")
        genomes.append(genome)

    group = {
        "name": name,
        "workspace_root": workspace_root,
        "prots_source": to_user_visible_path(prots),
        "nucs_source": to_user_visible_path(nucs) if nucs else "",
        "aa_ext": aa_ext,
        "nt_ext": nt_ext,
        "genomes": [],
    }
    created: list[tuple[str, list[str]]] = []
    try:
        for genome in genomes:
            created.append(_create_genome_project(group, genome))
            group["genomes"].append({"label": genome.label, "project": created[-1][0]})
    except Exception:
        for project_name, folders in created:
            delete_gt_project(project_name)
            _remove_folders(folders)
        raise
    save_group_record(group)
    return group


def add_genome(group_name: str, genome: GenomeInput) -> str:
    """Add a genome to an existing group; return its BATI project name.

    The new genome gets a fresh copy of the original query sequences; gene
    copies and renames made in the other genomes are not carried over.
    """
    group = get_group(group_name)
    genome = GenomeInput(validate_genome_label(genome.label), genome.genome_path)
    if any(str(g.get("label", "")).lower() == genome.label.lower() for g in group.get("genomes") or []):
        raise FileExistsError(f"Genome '{genome.label}' is already in {group['name']}.")
    _check_genome_file(genome)
    _check_genome_folder_free(to_container_accessible_path(group["workspace_root"]), genome.label)
    if not os.path.isdir(to_container_accessible_path(group["prots_source"])):
        raise FileNotFoundError(
            f"The protein folder of {group['name']} is gone: {group['prots_source']}"
        )
    if get_project_record(genome_project_name(group["name"], genome.label)):
        raise FileExistsError(f"Project {genome_project_name(group['name'], genome.label)} already exists.")

    project_name, _ = _create_genome_project(group, genome)
    group.setdefault("genomes", []).append({"label": genome.label, "project": project_name})
    save_group_record(group)
    return project_name


# ── comparing genomes ────────────────────────────────────────────────────────

def gene_root(gene_name: str, duplicate_roots: set[str] | list[str] | dict) -> str:
    """The query gene a gene comes from: ``hsa_PRF1_3`` → ``hsa_PRF1``.

    ``duplicate_roots`` are the genes that have copies (``duplicate_genes``
    in the project metadata); copies are named ``<root>_<n>``.
    """
    for root in sorted(duplicate_roots, key=len, reverse=True):
        suffix = gene_name[len(root) + 1:]
        if gene_name.startswith(f"{root}_") and suffix.isdigit():
            return root
    return gene_name


def build_copy_table(columns: list[dict[str, Any]]) -> dict[str, Any]:
    """Copies per query gene and genome, for the group summary table.

    ``columns``: one item per genome with ``label``, ``genes`` (as listed by
    ``get_all_bsniffer_genes``) and ``duplicate_roots``. Each cell counts the
    copies of that gene in that genome: ``total``, ``accepted`` in BSniffer
    and ``completed`` in GeneTuner. Genes are compared by query gene, not by
    copy, because species have different numbers of copies.
    """
    rows: dict[str, list[dict[str, int]]] = {}
    for index, column in enumerate(columns):
        for gene in column.get("genes") or []:
            root = gene_root(gene["name"], column.get("duplicate_roots") or ())
            cells = rows.setdefault(root, [{"total": 0, "accepted": 0, "completed": 0} for _ in columns])
            cell = cells[index]
            cell["total"] += 1
            if gene.get("status") == "accepted":
                cell["accepted"] += 1
            if gene.get("genetuner_completed"):
                cell["completed"] += 1

    def natural(value: str) -> list[Any]:
        return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", value)]

    return {
        "genomes": [column["label"] for column in columns],
        "rows": [{"gene": gene, "cells": rows[gene]} for gene in sorted(rows, key=natural)],
    }
