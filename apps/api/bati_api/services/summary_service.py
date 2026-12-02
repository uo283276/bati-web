"""
Summary service.

Purpose
-------
Run BATI's ``summary.pl`` for a project and read the resulting
``summary.txt`` from the project's results folder.

Why this file exists
--------------------
``summary.pl`` ships unchanged in the BATI image; this module knows how to
call it inside the project's BATI container and where its output must end up.

Main entry points
-----------------
``run_project_summary``, ``read_project_summary``.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess

from ..infrastructure.paths import to_container_accessible_path, to_container_path
from ..settings import get_settings
from .bati_runner import BATI_SUMMARY_SCRIPT, exec_prefix
from .gt_service import get_results_dir, read_gt
from .project_registry import get_project_gt_path
from .project_service import get_project_metadata
from .validation import validate_project_name

logger = logging.getLogger(__name__)



def run_project_summary(project_name: str) -> dict:
    """
    Executes the summary.pl script for the given project inside the Docker container.
    """

    name = validate_project_name(project_name)
    timeout = get_settings().default_run_timeout_s
    gt_path = get_project_gt_path(name)

    def output_text(value) -> str:
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")
        return str(value)
    
    if not os.path.exists(gt_path):
        raise FileNotFoundError(f"Project .gt file not found: {gt_path}")

    # Read .gt to find results folder (basepath)
    gt_data = read_gt(name)
    basepath_rel = gt_data.get("basepath")
    if not basepath_rel:
        raise ValueError("Project .gt file missing basepath")

    metadata = get_project_metadata(name)
    workspace_root = metadata.get("workspace_root")
    results_dir = get_results_dir(name)
    
    # Run the script inside the container
    # summary.pl expects the project file path. 
    try:
        container_gt_path = to_container_path(f"projects/{os.path.basename(gt_path)}")
        container_results_dir = to_container_path(basepath_rel)
        cmd_base = exec_prefix(metadata)
    except Exception as e:
        logger.exception("Could not prepare summary.pl for %s", name)
        raise ValueError(f"Failed to prepare summary execution: {e}")
    
    container_results_dir = container_results_dir.rstrip("/")
    container_summary_path = f"{container_results_dir}/summary.txt"
    quoted_gt = shlex.quote(container_gt_path)
    quoted_results = shlex.quote(container_results_dir)
    quoted_summary_path = shlex.quote(container_summary_path)
    cmd = cmd_base + [
        "sh", "-lc",
        (
            f"perl {BATI_SUMMARY_SCRIPT} {quoted_gt} && "
            f"mkdir -p {quoted_results} && "
            f"mv -f summary.txt {quoted_summary_path} && "
            f"chmod 666 {quoted_summary_path}"
        ),
    ]
    
    logger.info(f"Running summary command: {' '.join(cmd)}")
    
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout,
        )
        logger.info(f"Summary command completed with return code {result.returncode}")
        
        summary_txt_path = os.path.join(results_dir, "summary.txt")
        if not os.path.exists(summary_txt_path):
            # Older images wrote summary.txt next to the workspace root.
            ws_summary = os.path.join(to_container_accessible_path(workspace_root or ""), "summary.txt")
            if os.path.exists(ws_summary):
                logger.info(f"Moving summary.txt from {ws_summary} to {summary_txt_path}")
                os.makedirs(results_dir, exist_ok=True)
                shutil.move(ws_summary, summary_txt_path)
            else:
                message = f"summary.txt was not created at {summary_txt_path}"
                logger.error(message)
                return {
                    "status": "error",
                    "message": message,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                }

        return {
            "status": "success",
            "message": "Summary created successfully",
            "stdout": result.stdout,
            "stderr": result.stderr,
            "summary_path": summary_txt_path
        }
    except subprocess.CalledProcessError as e:
        logger.error(f"Summary execution failed with exit code {e.returncode}")
        logger.error(f"Stdout: {e.stdout}")
        logger.error(f"Stderr: {e.stderr}")
        return {
            "status": "error",
            "message": f"Summary execution failed: {e.stderr}",
            "stdout": e.stdout,
            "stderr": e.stderr
        }
    except subprocess.TimeoutExpired as e:
        logger.error(f"Summary execution timed out after {timeout}s")
        return {
            "status": "error",
            "message": f"Summary execution timed out after {timeout}s",
            "stdout": output_text(e.stdout),
            "stderr": output_text(e.stderr),
        }


def read_project_summary(project_name: str) -> dict[str, str]:
    """Return ``{"content", "path"}`` of the project's ``summary.txt``.

    Raises FileNotFoundError when the summary has not been created yet.
    """
    summary_path = os.path.join(get_results_dir(project_name), "summary.txt")
    if not os.path.exists(summary_path):
        raise FileNotFoundError("summary.txt not found")
    with open(summary_path, "r", encoding="utf-8", errors="replace") as f:
        return {"content": f.read(), "path": summary_path}
