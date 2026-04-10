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
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from .workspace_service import ensure_workspace_structure
from .gt_service import get_tbn_dir


@dataclass(frozen=True)
class RunInfo:
    run_id: str
    run_dir: str
    stdout_path: str
    stderr_path: str
    meta_path: str


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_run(
    *,
    project_name: str,
    step: str,
    image: str,
    command: str,
    project_ref: str | None = None,
    timeout_s: int | None = None,
) -> RunInfo:
    ensure_workspace_structure()

    run_id = str(uuid.uuid4())[:8]

    # Use normpath to strip any trailing slashes before getting the parent directory
    tbn_dir = os.path.normpath(get_tbn_dir(project_name))
    project_root = os.path.dirname(tbn_dir)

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
    with open(run.meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    meta["status"] = status
    meta["finished_at"] = _now_iso()

    with open(run.meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")


def write_text(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def read_run_logs(project_name: str, run_id: str) -> dict[str, str]:
    tbn_dir = os.path.normpath(get_tbn_dir(project_name))
    project_root = os.path.dirname(tbn_dir)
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