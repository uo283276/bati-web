"""
TBEX service.

Purpose
-------
Run TBEX (the BLAST search of every protein against the genome) for a
project in a background thread, and report its status to the polling page.

Why this file exists
--------------------
TBEX can take minutes. The web request only starts it; the home page then
polls ``get_tbex_job_status``. At most one TBEX job runs per project.

Main entry points
-----------------
``start_tbex_job``, ``get_tbex_job_status``, ``is_tbex_running``.

Several projects (for example the genomes of a multi-genome project) can run
TBEX at the same time: each one writes into its own ``tbn`` folder and
indexes its own genome.
"""

from __future__ import annotations

import threading
from typing import Any

from .bati_runner import run_tbex_load
from .project_service import load_project_metadata
from .run_service import log_project_error

# Jobs by project name. In memory: a restart forgets them (TBEX's output
# files and run logs stay on disk).
_tbex_jobs: dict[str, dict[str, Any]] = {}


def _run_tbex(project_name: str, gt_filename: str) -> None:
    """Thread body: run TBEX and store the outcome in ``_tbex_jobs``."""
    try:
        result = run_tbex_load(project_name, gt_filename, project_metadata=load_project_metadata(project_name))
        _tbex_jobs[project_name] = {
            "status": "success" if result.returncode == 0 else "error",
            "run_id": result.run_id,
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    except Exception as exc:
        log_project_error(project_name, context="tbex.background", error=exc)
        _tbex_jobs[project_name] = {
            "status": "error",
            "run_id": project_name,
            "returncode": -1,
            "stdout": "",
            "stderr": str(exc),
        }


def start_tbex_job(project_name: str, gt_filename: str) -> dict[str, str]:
    """Start TBEX unless it is already running for this project."""
    existing = _tbex_jobs.get(project_name)
    if existing and existing.get("status") == "running":
        return {"status": "running", "job_id": project_name, "message": "TBEX already running for this project."}

    _tbex_jobs[project_name] = {"status": "running", "job_id": project_name}
    threading.Thread(target=_run_tbex, args=(project_name, gt_filename), daemon=True).start()
    return {
        "status": "running",
        "job_id": project_name,
        "message": f"TBEX started in background. Poll /projects/{gt_filename}/tbex-status for result.",
    }


def is_tbex_running(project_name: str) -> bool:
    """True while TBEX runs for the project (the home page shows it after a reload)."""
    job = _tbex_jobs.get(project_name)
    return bool(job) and job.get("status") == "running"


def get_tbex_job_status(project_name: str) -> dict[str, Any]:
    """Status of the project's TBEX job; a finished job is reported once."""
    job = _tbex_jobs.get(project_name)
    if job is None:
        return {"status": "not_started"}

    status = job.get("status", "running")
    if status == "running":
        return {"status": "running", "job_id": project_name}

    _tbex_jobs.pop(project_name, None)
    if status == "success":
        return {
            "status": "success",
            "run_id": job.get("run_id"),
            "message": f"TBEX finished successfully (run_id={job.get('run_id')}).",
        }
    return {
        "status": "error",
        "run_id": job.get("run_id"),
        "message": "TBEX failed. Check run logs.",
        "stderr": job.get("stderr", ""),
    }
