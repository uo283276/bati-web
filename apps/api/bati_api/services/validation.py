"""
Name validation.

Purpose
-------
Check project and gene names before they are used as file names or passed to
the BATI tools.

Why this file exists
--------------------
Every service needs the same rules, and keeping them here avoids import cycles
between the project, registry and gene modules.
"""

from __future__ import annotations

import re


def validate_project_name(name: str) -> str:
    """Return the bare project name (``.gt`` removed) or raise ValueError."""
    name = name.strip()
    if name.endswith(".gt"):
        name = name[:-3]
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
        raise ValueError("Invalid project name. Use letters, numbers, _, ., - (max 64).")
    return name


def validate_gene_name(name: str) -> str:
    """Return the gene name or raise ValueError."""
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name):
        raise ValueError("Invalid gene name. Use letters, numbers, _, ., - (max 128).")
    return name
