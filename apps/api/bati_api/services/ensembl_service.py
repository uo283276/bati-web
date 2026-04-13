"""
Ensembl REST API client for downloading gene sequences.

Provides functions to:
- Look up gene symbols and get their IDs
- Retrieve canonical transcript information
- Download protein and nucleotide sequences
"""

from __future__ import annotations

import requests
from typing import Optional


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
        print(f"Ensembl API error: {e}")
        return None


def lookup_gene_symbol(species: str, symbol: str) -> str | None:
    """
    Look up a gene symbol and return the gene ID.
    
    Args:
        species: Ensembl species name (e.g., "homo_sapiens")
        symbol: Gene symbol to look up (e.g., "TP53")
    
    Returns:
        Gene ID if found, None otherwise
    """
    url = f"{ENSEMBL_BASE_URL}/xrefs/symbol/{species}/{symbol}?content-type=application/json"
    results = _ensembl_request(url)
    
    if not results or not isinstance(results, list):
        return None
    
    # Find a gene-type result
    for result in results:
        if result.get("type") == "gene" and result.get("id"):
            return result["id"]
    
    return None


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

