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


def get_workspace_paths() -> WorkspacePaths:
    s = get_settings()
    root = s.workspace_dir

    return WorkspacePaths(
        root=root,
        projects=os.path.join(root, "projects"),
    )


def ensure_workspace_structure() -> WorkspacePaths:
    paths = get_workspace_paths()
    os.makedirs(paths.root, exist_ok=True)
    os.makedirs(paths.projects, exist_ok=True)
    return paths