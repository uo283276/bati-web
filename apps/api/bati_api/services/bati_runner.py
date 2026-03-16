"""
BATI runner.

Purpose
-------
Execute BATI tools inside the configured Docker image using the fixed local
workspace mounted into the container.

Why this file exists
--------------------
The application must isolate Docker/BATI execution details from both the HTTP
layer and the project/run persistence logic.

Responsibilities
----------------
- build Docker commands for BATI execution
- run non-interactive shell commands inside the BATI container
- automate the minimal stdin interaction required for TBEX project loading

Non-responsibilities
--------------------
- it does not create project `.gt` files
- it does not decide workspace structure
- it does not own run metadata format
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Optional, Sequence

from .run_service import RunInfo, create_run, finish_run, write_text
from ..settings import get_settings
from .workspace_service import ensure_workspace_structure


@dataclass(frozen=True)
class RunResult:
    run_id: str
    step: str
    returncode: int
    stdout: str
    stderr: str
    run_dir: str


def _docker_base_cmd() -> list[str]:
    settings = get_settings()
    paths = ensure_workspace_structure()

    cmd = ["docker", "run", "--rm", "-i"]

    if settings.docker_platform:
        cmd.extend(["--platform", settings.docker_platform])

    cmd.extend([
        "-v", f"{paths.root}:/home/test",
        "-w", "/home/test",
        settings.bati_image,
    ])
    return cmd


def _finalize_run(run: RunInfo, *, rc: int, stdout: str, stderr: str) -> RunResult:
    write_text(run.stdout_path, stdout)
    write_text(run.stderr_path, stderr)
    finish_run(run, status="DONE" if rc == 0 else "ERROR")

    return RunResult(
        run_id=run.run_id,
        step="",
        returncode=rc,
        stdout=stdout,
        stderr=stderr,
        run_dir=run.run_dir,
    )


def run_shell(project_name: str, step: str, shell_cmd: str, *, timeout_s: Optional[int] = None) -> RunResult:
    settings = get_settings()
    timeout = timeout_s or settings.default_run_timeout_s

    run = create_run(
        project_name=project_name,
        step=step,
        image=settings.bati_image,
        command=f"sh -lc {shell_cmd}",
        timeout_s=timeout,
    )

    cmd = _docker_base_cmd() + ["sh", "-lc", shell_cmd]

    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        stdout, stderr, rc = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        stdout, stderr, rc = "", f"Timed out after {timeout}s", 124

    result = _finalize_run(run, rc=rc, stdout=stdout, stderr=stderr)
    return RunResult(
        run_id=result.run_id,
        step=step,
        returncode=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
        run_dir=result.run_dir,
    )


def run_tbex_load(project_name: str, gt_filename: str, *, stdin_attempts: Optional[Sequence[str]] = None) -> RunResult:
    settings = get_settings()
    timeout = settings.tbex_timeout_s

    if "/" in gt_filename or "\\" in gt_filename or not gt_filename.endswith(".gt"):
        raise ValueError("Invalid project filename")

    if stdin_attempts is None:
        stdin_attempts = (
            f"2\n{project_name}\n3\n",
            f"2\n{gt_filename}\n3\n",
        )

    run = create_run(
        project_name=project_name,
        step="tbex_load",
        image=settings.bati_image,
        command="tbex",
        project_ref=gt_filename,
        timeout_s=timeout,
    )

    cmd = _docker_base_cmd() + ["tbex"]

    last_stdout, last_stderr, last_rc = "", "", 1

    for stdin_text in stdin_attempts:
        try:
            p = subprocess.run(
                cmd,
                input=stdin_text,
                text=True,
                capture_output=True,
                timeout=timeout,
            )
            last_stdout, last_stderr, last_rc = p.stdout, p.stderr, p.returncode
        except subprocess.TimeoutExpired:
            last_stdout, last_stderr, last_rc = "", f"TBEX timed out after {timeout}s", 124

        if last_rc == 0:
            break

    result = _finalize_run(run, rc=last_rc, stdout=last_stdout, stderr=last_stderr)
    return RunResult(
        run_id=result.run_id,
        step="tbex_load",
        returncode=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
        run_dir=result.run_dir,
    )