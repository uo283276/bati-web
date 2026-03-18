"""
Project service.

Purpose
-------
Manage BATI project definitions stored as `.gt` files and small auxiliary
metadata files.

Why this file exists
--------------------
The HTTP layer should not know how project files are structured on disk or how
a `.gt` file is assembled. This service isolates project-specific filesystem
logic and makes future changes safer.

Current responsibilities
------------------------
- validate project names
- list existing `.gt` projects
- create new `.gt` project files
- store lightweight side metadata used by the web application
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

from .workspace_service import ensure_workspace_structure


@dataclass(frozen=True)
class ProjectCreateInput:
    project_name: str
    results_path: str
    tbn_path: str
    prots_path: str
    aa_ext: str
    nucs_path: str
    nt_ext: str
    dbpath: str


def validate_project_name(name: str) -> str:
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
        raise ValueError("Invalid project name. Use letters, numbers, _, ., - (max 64).")
    return name


def list_gt_projects() -> list[str]:
    paths = ensure_workspace_structure()
    return sorted([f for f in os.listdir(paths.projects) if f.endswith(".gt")])


def get_project_gt_path(project_name: str) -> str:
    paths = ensure_workspace_structure()
    return os.path.join(paths.projects, f"{project_name}.gt")


def create_gt_project(data: ProjectCreateInput) -> str:
    paths = ensure_workspace_structure()
    name = validate_project_name(data.project_name)

    gt_path = os.path.join(paths.projects, f"{name}.gt")
    if os.path.exists(gt_path):
        raise FileExistsError(f"Project {name} already exists.")
    
    gt_lines = [
        f"ppath={data.prots_path}",
        f"nt_ext={data.nt_ext}",
        f"tbnpath={data.tbn_path}",
        f"aa_ext={data.aa_ext}",
        f"npath={data.nucs_path}",
        f"dbpath={data.dbpath}",
        f"basepath={data.results_path}",
    ]

    with open(gt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(gt_lines) + "\n")

    # App-specific metadata. This does not create project folders or normalize paths;
    # it only stores minimal metadata for the web application.
    meta_path = os.path.join(paths.projects, f"{name}.json")
    meta = {
        "project_name": name,
        "results_path": data.results_path
    }
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")

    return gt_path