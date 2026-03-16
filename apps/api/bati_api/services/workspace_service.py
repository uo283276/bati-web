"""
Workspace service.

Purpose
-------
Provide a single place for:
- resolving absolute workspace paths
- creating the required folder structure
- returning canonical locations for projects, runs and BATI working folders

Why this file exists
--------------------
The workspace is the persistent backbone of the application.
If path logic is scattered across routes or runner code, the application becomes
dependent on the current working directory and difficult to evolve safely.

Design note
-----------
For now, the application uses a fixed shared workspace. This is acceptable for
the MVP, but the service is structured so that it can later evolve towards
per-project isolated workspaces if needed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from ..settings import get_settings


@dataclass(frozen=True)
class WorkspacePaths:
    root: str
    projects: str
    seqs: str
    prots: str
    tbn: str
    results: str
    runs: str


def get_workspace_paths() -> WorkspacePaths:
    s = get_settings()
    root = s.workspace_dir

    return WorkspacePaths(
        root=root,
        projects=os.path.join(root, "projects"),
        seqs=os.path.join(root, "seqs"),
        prots=os.path.join(root, "prots"),
        tbn=os.path.join(root, "tbn"),
        results=os.path.join(root, "results"),
        runs=os.path.join(root, "runs"),
    )


def ensure_workspace_structure() -> WorkspacePaths:
    paths = get_workspace_paths()
    for path in [
        paths.root,
        paths.projects,
        paths.seqs,
        paths.prots,
        paths.tbn,
        paths.results,
        paths.runs,
    ]:
        os.makedirs(path, exist_ok=True)
    return paths