"""
Ensembl import service.

Purpose
-------
"Download from Ensembl" mode of the new-project form: fetch the canonical
protein (and optionally nucleotide) sequence of each requested gene and save
them as BATI input files, before the project is created.

Why this file exists
--------------------
The form sends species and gene lists as free text; turning that into files
named the way BATI expects (``<species prefix>_<gene>.<ext>``) is application
logic. The HTTP calls themselves are in ``infrastructure.ensembl_client``.

Main entry point
----------------
``download_gene_sequences``: returns the list of problems (empty if every
gene was downloaded).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from ..infrastructure import ensembl_client
from ..infrastructure.paths import to_container_accessible_path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EnsemblRequest:
    """The Ensembl fields of the new-project form."""
    species: str        # comma-separated, e.g. "homo_sapiens, danio_rerio"
    genes: str          # one block of gene symbols per species, blocks separated by a blank line
    prots_path: str     # host folder for protein files
    nucs_path: str      # host folder for nucleotide files ("" to skip)
    aa_ext: str
    nt_ext: str


def species_prefix(species_name: str) -> str:
    """``homo_sapiens`` → ``hsa``; used to prefix gene file names."""
    sn = species_name.strip().lower()
    parts = sn.split("_")
    if len(parts) >= 2:
        return f"{parts[0][0]}{parts[1][:2]}"
    return sn[:3] if len(sn) >= 3 else sn


def _parse(request: EnsemblRequest) -> tuple[list[str], list[list[str]]]:
    species = [s.strip() for s in request.species.split(",") if s.strip()]
    blocks = [b.strip() for b in request.genes.replace("\r\n", "\n").split("\n\n") if b.strip()]
    return species, [[g.strip() for g in block.split("\n") if g.strip()] for block in blocks]


def _download_gene(species: str, symbol: str, prots_dir: str, nucs_dir: str, request: EnsemblRequest) -> str | None:
    """Download one gene; return a problem description or None."""
    gene_file = f"{species_prefix(species)}_{symbol}"

    gene_id = ensembl_client.lookup_gene_symbol(species, symbol)
    if not gene_id:
        suggestions = ensembl_client.search_gene_suggestions(species, symbol)
        if suggestions:
            return f"'{symbol}' not found in {species}. Did you mean: {', '.join(suggestions)}?"
        return f"Gene symbol '{symbol}' not found in {species}"

    transcript = ensembl_client.get_canonical_transcript(gene_id)
    if not transcript:
        return f"No canonical transcript found for {symbol}"
    _transcript_id, translation_id = transcript

    protein = ensembl_client.download_protein_sequence(translation_id, gene_file)
    if not protein:
        return f"Failed to download protein sequence for {symbol}"
    with open(os.path.join(prots_dir, f"{gene_file}.{request.aa_ext}"), "w") as f:
        f.write(protein)

    if nucs_dir:
        nucleotides = ensembl_client.download_nucleotide_sequence(gene_id, gene_file)
        if nucleotides:
            with open(os.path.join(nucs_dir, f"{gene_file}.{request.nt_ext}"), "w") as f:
                f.write(nucleotides)
        else:
            logger.warning("Failed to download nucleotide sequence for %s", symbol)
    return None


def download_gene_sequences(request: EnsemblRequest) -> list[str]:
    """Download every requested gene; return the problems found."""
    if not request.species or not request.genes or not request.prots_path:
        raise ValueError("Ensembl mode requires species, gene list, and output path")

    species_list, gene_blocks = _parse(request)
    problems: list[str] = []
    if len(species_list) != len(gene_blocks):
        problems.append(
            f"Number of species ({len(species_list)}) does not match number of gene blocks ({len(gene_blocks)})"
        )

    # The form carries host paths; write through the paths this process sees.
    prots_dir = to_container_accessible_path(request.prots_path)
    nucs_dir = to_container_accessible_path(request.nucs_path) if request.nucs_path else ""
    os.makedirs(prots_dir, exist_ok=True)
    if nucs_dir:
        os.makedirs(nucs_dir, exist_ok=True)

    for species, genes in zip(species_list, gene_blocks):
        logger.info("Downloading %d genes from Ensembl (%s)", len(genes), species)
        for symbol in genes:
            try:
                problem = _download_gene(species, symbol, prots_dir, nucs_dir, request)
            except Exception as exc:
                problem = f"Error processing {symbol} ({species}): {exc}"
            if problem:
                logger.warning(problem)
                problems.append(problem)
    return problems
