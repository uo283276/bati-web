"""
System checks.

Purpose
-------
The "Docker test" and "BATI test" buttons on the home page: check that
Docker is reachable and that a BATI container can run a command.

Why this file exists
--------------------
They are the first thing to try when nothing works, so they stay separate
from the project workflow.
"""

from __future__ import annotations

from ..infrastructure.docker_containers import ensure_docker_available
from .bati_runner import RunResult, run_shell
from .project_service import load_project_metadata

# Project whose workspace is used for the BATI check (falls back to the
# default workspace when it does not exist).
CHECK_PROJECT = "test"


def check_docker() -> None:
    """Raise RuntimeError with Docker's message if it is not usable."""
    ensure_docker_available()


def run_bati_check() -> RunResult:
    """Run ``echo BATI_OK && ls -la`` in a BATI container."""
    return run_shell(
        CHECK_PROJECT,
        "bati_test",
        "echo BATI_OK && ls -la",
        timeout_s=120,
        project_metadata=load_project_metadata(CHECK_PROJECT),
    )
