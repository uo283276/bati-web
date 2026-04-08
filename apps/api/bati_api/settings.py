"""
Application settings.

Purpose
-------
Centralize all configurable values used by the backend so that paths,
Docker image names, and execution defaults are not duplicated across modules.

Why this file exists
--------------------
Without a single source of truth, the application becomes fragile:
different modules start building their own absolute paths, Docker image names,
or timeout defaults. That quickly leads to hard-to-debug inconsistencies.

Current scope
-------------
- Fixed workspace directory
- BATI Docker image
- Optional Docker platform
- Default timeout values
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]

@dataclass(frozen=True)
class Settings:
    workspace_dir: str
    bati_image: str
    docker_platform: str | None
    default_run_timeout_s: int
    tbex_timeout_s: int


def get_settings() -> Settings:
    workspace_dir = os.path.abspath(os.getenv("WORKSPACE_DIR", "workspace"))
    bati_image = os.getenv("BATI_IMAGE", "mohingudino/bati:multiv1")
    docker_platform = os.getenv("DOCKER_PLATFORM", "linux/amd64") # Note: this is needed to run on Apple Silicon, but can be changed or left empty if not needed.
    default_run_timeout_s = int(os.getenv("DEFAULT_RUN_TIMEOUT_S", "300"))
    tbex_timeout_s = int(os.getenv("TBEX_TIMEOUT_S", "120"))

    return Settings(
        workspace_dir=workspace_dir,
        bati_image=bati_image,
        docker_platform=docker_platform,
        default_run_timeout_s=default_run_timeout_s,
        tbex_timeout_s=tbex_timeout_s,
    )