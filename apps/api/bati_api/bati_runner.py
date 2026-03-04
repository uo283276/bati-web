

"""BATI container execution helpers.

This module centralizes how we run BATI tools (tbex/bsniffer/genetuner/bgmix)
inside the Docker image, mounting the fixed local workspace directory.

Design goals (MVP):
- No database: persist everything as files under workspace/.
- Reproducible runs: each execution writes stdout/stderr + minimal metadata.
- Safe: callers provide *tool-level* parameters; this module builds the docker command.

NOTE: For now we run ephemeral containers (docker run --rm). If later you want a
persistent container + docker exec, this is the only module that should change.
"""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Sequence

from .settings import get_settings


DEFAULT_BATI_IMAGE = "mohingudino/bati:latest"


@dataclass(frozen=True)
class RunResult:
    run_id: str
    step: str
    returncode: int
    stdout: str
    stderr: str
    run_dir: str


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def abs_workspace_dir() -> str:
    """Absolute path to the fixed local workspace directory."""
    s = get_settings()
    return os.path.abspath(s.workspace_dir)


def ensure_workspace_structure() -> None:
    """Create the minimal BATI workspace folder structure if missing."""
    ws = abs_workspace_dir()
    for p in [
        os.path.join(ws, "projects"),
        os.path.join(ws, "seqs"),
        os.path.join(ws, "prots"),
        os.path.join(ws, "tbn"),
        os.path.join(ws, "results"),
        os.path.join(ws, "runs"),
    ]:
        os.makedirs(p, exist_ok=True)


def runs_dir() -> str:
    ensure_workspace_structure()
    return os.path.join(abs_workspace_dir(), "runs")


def new_run_dir(step: str) -> tuple[str, str]:
    """Create a new run folder under workspace/runs and write step.json."""
    run_id = str(uuid.uuid4())[:8]
    run_dir = os.path.join(runs_dir(), run_id)
    os.makedirs(run_dir, exist_ok=True)

    meta = {
        "id": run_id,
        "step": step,
        "created_at": _now_iso(),
    }
    _write_text(os.path.join(run_dir, "step.json"), json.dumps(meta, indent=2) + "\n")
    return run_id, run_dir


def _write_text(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def _docker_base_cmd(image: str) -> list[str]:
    ws = abs_workspace_dir()
    return [
        "docker",
        "run",
        "--rm",
        # Keep stdin open when needed (interactive tools)
        "-i",
        "-v",
        f"{ws}:/home/test",
        "-w",
        "/home/test",
        image,
    ]


def run_shell(
    step: str,
    shell_cmd: str,
    *,
    image: str = DEFAULT_BATI_IMAGE,
    timeout_s: int = 300,
) -> RunResult:
    """Run a non-interactive shell command inside the BATI container.

    Example:
        run_shell("bati_auto", "ls -la && ls -la projects")
    """
    run_id, run_dir = new_run_dir(step)
    stdout_path = os.path.join(run_dir, "stdout.log")
    stderr_path = os.path.join(run_dir, "stderr.log")

    cmd = _docker_base_cmd(image) + ["sh", "-lc", shell_cmd]

    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        stdout, stderr, rc = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        stdout, stderr, rc = "", f"Timed out after {timeout_s}s", 124

    _write_text(stdout_path, stdout)
    _write_text(stderr_path, stderr)

    return RunResult(
        run_id=run_id,
        step=step,
        returncode=rc,
        stdout=stdout,
        stderr=stderr,
        run_dir=run_dir,
    )


def run_tbex_load(
    gt_filename: str,
    *,
    image: str = DEFAULT_BATI_IMAGE,
    timeout_s: int = 120,
    stdin_attempts: Optional[Sequence[str]] = None,
) -> RunResult:
    """Load an existing project in TBEX (interactive) by feeding stdin.

    TBEX is interactive. For the MVP we support loading an existing .gt by
    providing a small stdin script.

    We try a couple of common inputs:
      - option 2 (load) + project name without .gt + quit
      - option 2 (load) + filename with .gt + quit

    If TBEX uses a numeric submenu instead, we'll adjust the stdin script based
    on stdout logs.
    """
    ensure_workspace_structure()

    if "/" in gt_filename or "\\" in gt_filename or not gt_filename.endswith(".gt"):
        raise ValueError("Invalid project filename")

    ws = abs_workspace_dir()
    projects_dir = os.path.join(ws, "projects")
    gt_path = os.path.join(projects_dir, gt_filename)
    if not os.path.exists(gt_path):
        raise FileNotFoundError(gt_path)

    project_name = gt_filename[:-3]

    if stdin_attempts is None:
        stdin_attempts = (
            f"2\n{project_name}\n3\n",
            f"2\n{gt_filename}\n3\n",
        )

    run_id, run_dir = new_run_dir("tbex_load")
    stdout_path = os.path.join(run_dir, "stdout.log")
    stderr_path = os.path.join(run_dir, "stderr.log")

    cmd = _docker_base_cmd(image) + ["tbex"]

    last_stdout, last_stderr, last_rc = "", "", 1

    for stdin_text in stdin_attempts:
        try:
            p = subprocess.run(
                cmd,
                input=stdin_text,
                text=True,
                capture_output=True,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            last_stdout, last_stderr, last_rc = "", "TBEX timed out.", 124
            continue

        last_stdout, last_stderr, last_rc = p.stdout, p.stderr, p.returncode

        # If it returned 0, accept it; otherwise try next script.
        if p.returncode == 0:
            break

    _write_text(stdout_path, last_stdout)
    _write_text(stderr_path, last_stderr)

    return RunResult(
        run_id=run_id,
        step="tbex_load",
        returncode=last_rc,
        stdout=last_stdout,
        stderr=last_stderr,
        run_dir=run_dir,
    )


def list_gt_projects() -> list[str]:
    """List .gt files in workspace/projects."""
    ensure_workspace_structure()
    projects_dir = os.path.join(abs_workspace_dir(), "projects")
    return sorted([f for f in os.listdir(projects_dir) if f.endswith(".gt")])


def read_run_logs(run_id: str) -> dict[str, str]:
    """Read step.json + stdout/stderr for a run. Returns empty strings if missing."""
    run_dir = os.path.join(runs_dir(), run_id)
    out = {"step": "", "stdout": "", "stderr": ""}

    step_path = os.path.join(run_dir, "step.json")
    stdout_path = os.path.join(run_dir, "stdout.log")
    stderr_path = os.path.join(run_dir, "stderr.log")

    for key, path in [("step", step_path), ("stdout", stdout_path), ("stderr", stderr_path)]:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                out[key] = f.read()

    return out