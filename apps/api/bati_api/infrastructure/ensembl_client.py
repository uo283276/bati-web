"""
Ensembl REST API client.

Purpose
-------
Small wrappers over https://rest.ensembl.org used by the "Download from
Ensembl" mode of the new-project form: look up a gene symbol, find its
canonical transcript and download protein / nucleotide sequences as FASTA.

Why this file exists
--------------------
It is the only module that talks to an external web service. Every function
returns None (or an empty list) on network or API errors instead of raising;
``services.ensembl_import_service`` turns that into user-facing messages.
"""

from __future__ import annotations

import logging

import requests

logger = logging.getLogger(__name__)


ENSEMBL_BASE_URL = "https://rest.ensembl.org"


def _ensembl_request(url: str) -> dict | list | None:
    """Make a request to Ensembl REST API with error handling."""
    try:
        response = requests.get(url, headers={"Content-Type": "application/json"}, timeout=10)
        if response.status_code == 200:
            return response.json()
        else:
            return None
    except Exception as e:
        logger.warning("Ensembl API error: %s", e)
        return None


def lookup_gene_symbol(species: str, symbol: str) -> str | None:
    """
    Look up a gene symbol and return the gene ID.
    Tries /lookup/symbol/ first (direct), then /xrefs/symbol/ as fallback.
    
    Args:
        species: Ensembl species name (e.g., "homo_sapiens")
        symbol: Gene symbol to look up (e.g., "TP53")
    
    Returns:
        Gene ID if found, None otherwise
    """
    # Try direct lookup/symbol first - more reliable
    url_direct = f"{ENSEMBL_BASE_URL}/lookup/symbol/{species}/{symbol}?content-type=application/json"
    result = _ensembl_request(url_direct)
    if result and isinstance(result, dict) and result.get("id"):
        return result["id"]

    # Fallback: xrefs/symbol
    url_xref = f"{ENSEMBL_BASE_URL}/xrefs/symbol/{species}/{symbol}?content-type=application/json"
    results = _ensembl_request(url_xref)
    
    if not results or not isinstance(results, list):
        return None
    
    # Find a gene-type result
    for result in results:
        if result.get("type") == "gene" and result.get("id"):
            return result["id"]
    
    return None


def search_gene_suggestions(species: str, symbol: str, max_results: int = 5) -> list[str]:
    """
    Search for similar gene symbols when an exact match is not found.
    Uses Ensembl's homology endpoint to find orthologs of the human gene,
    which is the typical use case (user looks up a human gene name in another species).
    
    Args:
        species: Ensembl species name (e.g., "danio_rerio")
        symbol: Gene symbol that wasn't found (e.g., "PRF1")
        max_results: Maximum number of suggestions to return
    
    Returns:
        List of suggested gene symbols in the target species
    """
    suggestions = []
    # Try to find orthologs from human (common case: user types human gene name)
    url = f"{ENSEMBL_BASE_URL}/homology/symbol/homo_sapiens/{symbol}?target_species={species}&content-type=application/json"
    result = _ensembl_request(url)
    
    if result and isinstance(result, dict):
        data = result.get("data", [])
        if data:
            homologies = data[0].get("homologies", [])
            seen_names = set()
            for h in homologies:
                target = h.get("target", {})
                target_id = target.get("id")
                if target_id and target_id not in seen_names:
                    seen_names.add(target_id)
                    # Look up the display name for this gene
                    name_url = f"{ENSEMBL_BASE_URL}/lookup/id/{target_id}?content-type=application/json"
                    name_result = _ensembl_request(name_url)
                    if name_result and isinstance(name_result, dict):
                        display_name = name_result.get("display_name", target_id)
                        suggestions.append(display_name)
                if len(suggestions) >= max_results:
                    break
    
    return suggestions


def get_canonical_transcript(gene_id: str) -> tuple[str, str] | None:
    """
    Get the canonical transcript and translation ID for a gene.
    
    Args:
        gene_id: Ensembl gene ID
    
    Returns:
        Tuple of (transcript_id, translation_id) if found, None otherwise
    """
    url = f"{ENSEMBL_BASE_URL}/lookup/id/{gene_id}?expand=1&content-type=application/json"
    result = _ensembl_request(url)
    
    if not result or not isinstance(result, dict):
        return None
    
    transcripts = result.get("Transcript", [])
    if not transcripts:
        return None
    
    # Find canonical transcript
    for transcript in transcripts:
        if transcript.get("is_canonical"):
            translation = transcript.get("Translation")
            if translation and translation.get("id"):
                return (transcript.get("id"), translation["id"])
    
    # If no canonical, return first transcript with translation
    for transcript in transcripts:
        translation = transcript.get("Translation")
        if translation and translation.get("id"):
            return (transcript.get("id"), translation["id"])
    
    return None


def download_protein_sequence(translation_id: str, gene_name: str) -> str | None:
    """
    Download protein sequence (FASTA format) for a translation ID.
    
    Args:
        translation_id: Ensembl translation ID
        gene_name: Gene name for the FASTA header
    
    Returns:
        FASTA-formatted protein sequence, or None if failed
    """
    url = f"{ENSEMBL_BASE_URL}/sequence/id/{translation_id}?type=protein&content-type=application/json"
    result = _ensembl_request(url)
    
    if not result or not isinstance(result, dict):
        return None
    
    seq = result.get("seq")
    if not seq:
        return None
    
    # Format as FASTA
    fasta = f">{gene_name}\n{seq}\n"
    return fasta


def download_nucleotide_sequence(gene_id: str, gene_name: str) -> str | None:
    """
    Download nucleotide sequence (FASTA format) for a gene.
    
    Args:
        gene_id: Ensembl gene ID
        gene_name: Gene name for the FASTA header
    
    Returns:
        FASTA-formatted nucleotide sequence, or None if failed
    """
    url = f"{ENSEMBL_BASE_URL}/sequence/id/{gene_id}?type=dna&content-type=application/json"
    result = _ensembl_request(url)
    
    if not result or not isinstance(result, dict):
        return None
    
    seq = result.get("seq")
    if not seq:
        return None
    
    # Format as FASTA
    fasta = f">{gene_name}\n{seq}\n"
    return fasta

