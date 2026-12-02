"""
Run service.

Purpose
-------
Persist execution metadata and logs for each pipeline step run.

Why this file exists
--------------------
A bioinformatics application needs traceability. Each run should be reproducible,
inspectable and easy to debug. Storing stdout/stderr alone is not enough: we
also need lightweight structured metadata.

Current responsibilities
------------------------
- create run directories
- write run metadata
- update run status
- read run logs and metadata
"""

from __future__ import annotations

import json
import logging
import os
import traceback
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from ..infrastructure.paths import ensure_workspace_structure
from .gt_service import get_tbn_dir


@dataclass(frozen=True)
class RunInfo:
    """Where one run's logs are stored."""
    run_id: str
    run_dir: str
    stdout_path: str
    stderr_path: str
    meta_path: str


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _project_artifact_root(project_name: str) -> str:
    """
    Return the project-local folder used for run logs and app diagnostics.

    Normal projects use the parent of the TBN folder, matching the existing
    `runs/` behavior. If TBN discovery itself is broken, fall back to the
    registry sidecar folder so the error still has somewhere project-specific
    to land.
    """
    try:
        tbn_dir = os.path.normpath(get_tbn_dir(project_name))
        return os.path.dirname(tbn_dir)
    except Exception:
        from .project_registry import get_project_gt_path

        return os.path.dirname(get_project_gt_path(project_name))


def log_project_error(
    project_name: str,
    *,
    context: str,
    error: BaseException | None = None,
    message: str | None = None,
    details: dict | None = None,
) -> str | None:
    """
    Write an app-level diagnostic entry under `<project>/logs/errors/`.

    This is separate from `runs/`, which remains reserved for stdout/stderr
    traces from BATI commands such as TBEX, BGmix and summaries.
    """
    try:
        safe_context = "".join(c if c.isalnum() or c in "._-" else "_" for c in context)[:80] or "error"
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        log_dir = os.path.join(_project_artifact_root(project_name), "logs", "errors")
        os.makedirs(log_dir, exist_ok=True)
        log_path = os.path.join(log_dir, f"{timestamp}_{safe_context}_{uuid.uuid4().hex[:8]}.log")

        payload = {
            "project_name": project_name,
            "context": context,
            "created_at": _now_iso(),
            "message": message or (str(error) if error else ""),
            "details": details or {},
        }
        if error is not None:
            payload["exception_type"] = error.__class__.__name__
            payload["traceback"] = "".join(traceback.format_exception(type(error), error, error.__traceback__))

        with open(log_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")
        return log_path
    except Exception:
        logging.getLogger(__name__).exception("Could not write project error log for %s", project_name)
        return None


def create_run(
    *,
    project_name: str,
    step: str,
    image: str,
    command: str,
    project_ref: str | None = None,
    timeout_s: int | None = None,
) -> RunInfo:
    """Create the log folder and metadata for a new command run."""
    ensure_workspace_structure()

    run_id = str(uuid.uuid4())[:8]

    project_root = _project_artifact_root(project_name)

    project_runs_dir = os.path.join(project_root, "runs")
    os.makedirs(project_runs_dir, exist_ok=True)

    run_dir = os.path.join(project_runs_dir, run_id)
    os.makedirs(run_dir, exist_ok=True)

    stdout_path = os.path.join(run_dir, "stdout.log")
    stderr_path = os.path.join(run_dir, "stderr.log")
    meta_path = os.path.join(run_dir, "run.json")

    meta = {
        "id": run_id,
        "step": step,
        "status": "RUNNING",
        "created_at": _now_iso(),
        "finished_at": None,
        "image": image,
        "command": command,
        "project_ref": project_ref,
        "timeout_s": timeout_s,
    }
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")

    return RunInfo(
        run_id=run_id,
        run_dir=run_dir,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        meta_path=meta_path,
    )


def finish_run(run: RunInfo, *, status: str) -> None:
    """Record the final status and end time of a run."""
    with open(run.meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    meta["status"] = status
    meta["finished_at"] = _now_iso()

    with open(run.meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")


def write_text(path: str, content: str) -> None:
    """Write a log file (creating its folder)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def read_run_logs(project_name: str, run_id: str) -> dict[str, str]:
    """Metadata, stdout and stderr of a run (empty strings if missing)."""
    project_root = _project_artifact_root(project_name)
    run_dir = os.path.join(project_root, "runs", run_id)

    if not os.path.isdir(run_dir):
        return {"meta": "", "stdout": "", "stderr": ""}

    meta_path = os.path.join(run_dir, "run.json")
    stdout_path = os.path.join(run_dir, "stdout.log")
    stderr_path = os.path.join(run_dir, "stderr.log")

    def read_if_exists(path: str) -> str:
        if not os.path.exists(path):
            return ""
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    return {
        "meta": read_if_exists(meta_path),
        "stdout": read_if_exists(stdout_path),
        "stderr": read_if_exists(stderr_path),
    }
