from __future__ import annotations

import os
import subprocess
import threading

from fastapi import APIRouter, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.templating import Jinja2Templates

from ..services.bati_runner import (
    start_bgmix_session,
    refresh_bgmix_session_output,
    get_bgmix_session,
)
from ..services.project_service import get_project_metadata
from ..services.project_state_service import (
    mark_bgmix_started,
    record_bgmix_completion,
    get_bgmix_state,
)
from ..services.run_service import log_project_error
from ..services.workspace_service import resolve_path, to_container_accessible_path

templates = Jinja2Templates(directory="templates")
router = APIRouter()

# In-memory registry of running BGmix sessions: session_id -> {"status", "project_name", "gt_filename"}
_bgmix_jobs: dict[str, dict] = {}


def _project_name_from_gt_filename(gt_filename: str) -> str:
    if not gt_filename.endswith(".gt") or "/" in gt_filename or "\\" in gt_filename:
        raise HTTPException(status_code=400, detail="Invalid project filename")
    return gt_filename[:-3]


def _get_project_results_dir(project_name: str) -> str | None:
    try:
        from ..services.gt_service import read_gt

        metadata = get_project_metadata(project_name)
        gt = read_gt(project_name)
        res_path_rel = gt.get("basepath")
        if not res_path_rel:
            return None
        return resolve_path(res_path_rel, workspace_root=metadata.get("workspace_root"))
    except Exception as exc:
        log_project_error(project_name, context="bgmix.results_dir", error=exc)
        return None


def _join_wrapped_blast_headers(text: str) -> str:
    lines = text.splitlines()
    output: list[str] = []
    changed = False
    index = 0

    while index < len(lines):
        line = lines[index]
        if line.startswith(">") and index + 1 < len(lines):
            continuation_index = index + 1
            continuation: list[str] = []

            while continuation_index < len(lines):
                next_line = lines[continuation_index]
                if next_line.startswith("Length="):
                    break
                if next_line.startswith(">") or next_line.startswith(" Score"):
                    continuation = []
                    break
                if not next_line.strip():
                    continuation = []
                    break
                continuation.append(next_line.strip())
                continuation_index += 1

            if continuation and continuation_index < len(lines) and lines[continuation_index].startswith("Length="):
                header = " ".join([line[1:].rstrip(), *continuation]).strip()
                output.append(f">{header}")
                changed = True
                index = continuation_index
                continue

        output.append(line)
        index += 1

    if not changed:
        return text

    trailing_newline = "\n" if text.endswith(("\n", "\r")) else ""
    return "\n".join(output) + trailing_newline


def _normalize_bgmix_tbn_headers(project_name: str) -> int:
    """
    Join wrapped BLAST subject headers before BGmix reads them.

    BGmix compares the TBLASTN chromosome header with GeneTuner's XML
    chromosome text. BLAST may wrap long headers over two lines, while
    GeneTuner stores the full header in one XML value; joining the wrapped
    header lets BGmix's own exon placement logic see the same key.
    """
    from ..services.gt_service import read_gt

    metadata = get_project_metadata(project_name)
    gt = read_gt(project_name)
    tbn_path_rel = gt.get("tbnpath")
    if not tbn_path_rel:
        return 0

    tbn_dir = resolve_path(tbn_path_rel, workspace_root=metadata.get("workspace_root"))
    if not os.path.isdir(tbn_dir):
        return 0

    changed_files = 0
    for filename in os.listdir(tbn_dir):
        if not filename.endswith(".tbn"):
            continue
        path = os.path.join(tbn_dir, filename)
        if not os.path.isfile(path):
            continue
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            original = f.read()
        normalized = _join_wrapped_blast_headers(original)
        if normalized == original:
            continue
        with open(path, "w", encoding="utf-8") as f:
            f.write(normalized)
        changed_files += 1

    return changed_files


def _copy_bgmix_output_to_results(project_name: str, source_path: str | None) -> str | None:
    if not source_path or not os.path.exists(source_path):
        return None

    results_dir = _get_project_results_dir(project_name)
    if not results_dir:
        return source_path

    os.makedirs(results_dir, exist_ok=True)
    dest = os.path.join(results_dir, "blast_summary.html")
    if os.path.abspath(source_path) != os.path.abspath(dest):
        import shutil

        shutil.copy2(source_path, dest)
    return dest


def _copy_bgmix_output_from_container(
    project_name: str,
    container_name: str,
    *,
    started_at: float | None = None,
) -> str | None:
    results_dir = _get_project_results_dir(project_name)
    if not results_dir:
        return None

    check = subprocess.run(
        ["docker", "exec", container_name, "test", "-s", "/home/test/workspace/blast_summary.html"],
        capture_output=True,
        text=True,
    )
    if check.returncode != 0:
        return None

    if started_at is not None:
        stat = subprocess.run(
            ["docker", "exec", container_name, "stat", "-c", "%Y", "/home/test/workspace/blast_summary.html"],
            capture_output=True,
            text=True,
        )
        if stat.returncode != 0:
            return None
        try:
            if float(stat.stdout.strip()) < started_at - 1:
                return None
        except ValueError:
            return None

    os.makedirs(results_dir, exist_ok=True)
    dest = os.path.join(results_dir, "blast_summary.html")
    subprocess.run(
        ["docker", "cp", f"{container_name}:/home/test/workspace/blast_summary.html", dest],
        check=True,
        capture_output=True,
        text=True,
    )
    return dest


def _find_blast_summary_path(project_name: str, *, started_at: float | None = None) -> str | None:
    """
    Find the blast_summary.html file generated by BGmix.
    
    BGmix writes inside the workspace mounted for the active project. New
    projects use a custom workspace root, so do not fall back to the global
    workspace; that can pick up a stale summary from a different project.
    """
    def is_fresh(path: str) -> bool:
        if not os.path.exists(path):
            return False
        if started_at is None:
            return True
        return os.path.getmtime(path) >= started_at - 1

    results_dir = _get_project_results_dir(project_name)
    if results_dir:
        results_summary = os.path.join(results_dir, "blast_summary.html")
        if is_fresh(results_summary):
            return results_summary

    try:
        metadata = get_project_metadata(project_name)
    except Exception as exc:
        log_project_error(project_name, context="bgmix.load_metadata_for_search", error=exc)
        metadata = {}

    project_root = metadata.get("workspace_root")
    if isinstance(project_root, str) and project_root:
        project_root = to_container_accessible_path(project_root)
    if isinstance(project_root, str) and project_root and os.path.isdir(project_root):
        workspace_root = os.path.abspath(project_root)
        candidates = [
            os.path.join(workspace_root, "blast_summary.html"),
            os.path.join(workspace_root, "results", "blast_summary.html"),
            os.path.join(workspace_root, "projects", project_name, "blast_summary.html"),
        ]
        for candidate in candidates:
            if is_fresh(candidate):
                return candidate

    return None


def _run_bgmix_background(project_name: str, gt_filename: str, session_id: str) -> None:
    """Run BGmix in background and wait for completion."""
    try:
        # Load project metadata to pass to runner
        try:
            project_metadata = get_project_metadata(project_name)
        except (FileNotFoundError, Exception):
            project_metadata = None
        
        # Mark as started
        import time

        started_at = time.time()
        mark_bgmix_started(project_name)
        _bgmix_jobs[session_id]["status"] = "running"
        
        # Execute BGmix
        try:
            session = get_bgmix_session(session_id)
            final_output = session.transcript
            
            # Wait for process to complete
            if session.process.isalive():
                try:
                    session.process.wait()
                except Exception:
                    pass
            
            # Get final output
            final_output = session.transcript
            
            # Prefer the file BGmix wrote into the mounted project workspace.
            # Falling back to docker cp is only for images that write outside
            # the mounted results tree.
            summary_path = _find_blast_summary_path(project_name, started_at=started_at)
            if not summary_path:
                summary_path = _copy_bgmix_output_from_container(
                    project_name,
                    session.container_name,
                    started_at=started_at,
                )
            stored_summary_path = _copy_bgmix_output_to_results(project_name, summary_path)
            
            # Record completion
            record_bgmix_completion(
                project_name,
                status="completed",
                summary_file_path=stored_summary_path or summary_path,
                stdout=final_output,
                stderr="",
            )

            _bgmix_jobs[session_id]["status"] = "completed"
            _bgmix_jobs[session_id]["summary_path"] = stored_summary_path or summary_path
            _bgmix_jobs[session_id]["stdout"] = final_output
            
        except Exception as e:
            log_project_error(project_name, context="bgmix.background_run", error=e)
            record_bgmix_completion(
                project_name,
                status="error",
                summary_file_path=None,
                stdout="",
                stderr=str(e),
            )
            _bgmix_jobs[session_id]["status"] = "error"
            _bgmix_jobs[session_id]["stderr"] = str(e)
            raise
            
    except Exception as e:
        log_project_error(project_name, context="bgmix.background_job", error=e)
        _bgmix_jobs[session_id] = {
            "status": "error",
            "project_name": project_name,
            "gt_filename": gt_filename,
            "error": str(e),
        }


@router.get("/projects/{gt_filename}/bgmix/start", response_class=HTMLResponse)
def bgmix_start(request: Request, gt_filename: str):
    """Display the BGmix start page."""
    project_name = _project_name_from_gt_filename(gt_filename)
    
    # Get current BGmix state
    bgmix_state = get_bgmix_state(project_name)
    
    return templates.TemplateResponse(
        "bgmix_view.html",
        {
            "request": request,
            "project_name": project_name,
            "gt_filename": gt_filename,
            "bgmix_state": bgmix_state,
        },
    )


@router.post("/projects/{gt_filename}/bgmix/run")
def bgmix_run(gt_filename: str) -> JSONResponse:
    """Start a BGmix execution in the background."""
    project_name = _project_name_from_gt_filename(gt_filename)
    
    try:
        # Load project metadata
        try:
            project_metadata = get_project_metadata(project_name)
        except (FileNotFoundError, Exception):
            project_metadata = None

        try:
            _normalize_bgmix_tbn_headers(project_name)
        except Exception as exc:
            log_project_error(project_name, context="bgmix.normalize_tbn_headers", error=exc)
            raise HTTPException(status_code=500, detail=f"Failed to prepare TBN headers for BGmix: {str(exc)}")
        
        # Start BGmix session
        session_id, initial_transcript = start_bgmix_session(
            project_name=project_name,
            gt_filename=gt_filename,
            project_metadata=project_metadata,
        )
        
        # Register job
        _bgmix_jobs[session_id] = {
            "project_name": project_name,
            "gt_filename": gt_filename,
            "status": "starting",
            "session_id": session_id,
        }
        
        # Start background thread to wait for completion
        thread = threading.Thread(
            target=_run_bgmix_background,
            args=(project_name, gt_filename, session_id),
            daemon=True,
        )
        thread.start()
        
        return JSONResponse({
            "session_id": session_id,
            "initial_transcript": initial_transcript,
            "status": "started",
        })
        
    except Exception as e:
        log_project_error(project_name, context="bgmix.start", error=e)
        raise HTTPException(status_code=500, detail=f"Failed to start BGmix: {str(e)}")


@router.get("/projects/{gt_filename}/bgmix/output/{session_id}")
def bgmix_output(gt_filename: str, session_id: str, timeout_s: float = Query(0.5)) -> JSONResponse:
    """Poll for live output from a running BGmix session."""
    project_name = _project_name_from_gt_filename(gt_filename)
    
    try:
        # Get job status
        job = _bgmix_jobs.get(session_id)
        if not job:
            raise HTTPException(status_code=404, detail="Session not found")
        
        # Get current transcript
        try:
            transcript = refresh_bgmix_session_output(session_id, timeout_s=timeout_s)
        except KeyError:
            # Session already cleaned up
            transcript = ""
        
        # Check if job is complete
        is_complete = job.get("status") in ("completed", "error")
        
        return JSONResponse({
            "session_id": session_id,
            "transcript": transcript,
            "status": job.get("status", "unknown"),
            "complete": is_complete,
            "summary_path": job.get("summary_path"),
        })
        
    except HTTPException:
        raise
    except Exception as e:
        log_project_error(
            project_name,
            context="bgmix.output",
            error=e,
            details={"session_id": session_id},
        )
        raise HTTPException(status_code=500, detail=f"Error fetching output: {str(e)}")


@router.get("/projects/{gt_filename}/bgmix/result")
def bgmix_result(gt_filename: str) -> JSONResponse:
    """Get the result of the last BGmix run (HTML file content or path)."""
    project_name = _project_name_from_gt_filename(gt_filename)
    
    try:
        # Find the blast_summary.html file
        summary_path = _find_blast_summary_path(project_name)
        
        if not summary_path or not os.path.exists(summary_path):
            return JSONResponse({
                "status": "not_found",
                "message": "blast_summary.html not found",
            }, status_code=404)
        
        # Read the HTML file
        with open(summary_path, "r", encoding="utf-8", errors="replace") as f:
            html_content = f.read()
        
        return JSONResponse({
            "status": "success",
            "html": html_content,
            "path": summary_path,
        })
        
    except Exception as e:
        log_project_error(project_name, context="bgmix.result", error=e)
        raise HTTPException(status_code=500, detail=f"Error reading result: {str(e)}")


@router.get("/projects/{gt_filename}/bgmix/download")
def bgmix_download(gt_filename: str):
    """Download the blast_summary.html file."""
    project_name = _project_name_from_gt_filename(gt_filename)
    
    try:
        summary_path = _find_blast_summary_path(project_name)
        
        if not summary_path or not os.path.exists(summary_path):
            raise HTTPException(status_code=404, detail="blast_summary.html not found")

        return FileResponse(
            summary_path,
            filename=f"blast_summary_{project_name}.html",
            media_type="text/html",
        )
        
    except HTTPException:
        raise
    except Exception as e:
        log_project_error(project_name, context="bgmix.download", error=e)
        raise HTTPException(status_code=500, detail=f"Error downloading file: {str(e)}")
