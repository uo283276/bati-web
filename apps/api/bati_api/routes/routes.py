"""
HTTP routes.

Purpose
-------
Expose the web interface and simple text endpoints for the BATI web MVP.

Why this file exists
--------------------
This file is the presentation layer of the backend. It should stay thin:
it receives requests, calls services, and returns responses.

What should NOT live here
-------------------------
- Docker command assembly
- run metadata persistence details
- project file generation details
- workspace path construction logic
"""

from __future__ import annotations

import os
import re

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.status import HTTP_303_SEE_OTHER

from ..adapters.docker_runner import run_docker
from ..services.bati_runner import (
    get_bsniffer_session,
    refresh_bsniffer_session_output,
    run_shell,
    run_tbex_load,
    send_bsniffer_action,
    start_bsniffer_session,
    stop_bsniffer_session,
)
from ..services.gt_service import get_tbn_dir, read_gt
from ..services.project_service import ProjectCreateInput, create_gt_project, list_gt_projects, get_project_metadata
from ..services.run_service import read_run_logs
from ..services.workspace_service import ensure_workspace_structure
from ..settings import get_settings

templates = Jinja2Templates(directory="templates")
router = APIRouter()

def _project_name_from_gt_filename(gt_filename: str) -> str:
    if not gt_filename.endswith(".gt") or "/" in gt_filename or "\\" in gt_filename:
        raise HTTPException(status_code=400, detail="Invalid project filename")
    return gt_filename[:-3]


def _require_tbn_dir(project_name: str) -> str:
    try:
        tbn_dir = get_tbn_dir(project_name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project file not found: {project_name}.gt")
    except KeyError:
        raise HTTPException(status_code=400, detail="Project .gt does not define 'tbnpath'")

    if not os.path.isdir(tbn_dir):
        raise HTTPException(status_code=404, detail=f"TBN directory not found for project '{project_name}'")

    return tbn_dir


def _list_tbn_files(tbn_dir: str) -> list[str]:
    return sorted([f for f in os.listdir(tbn_dir) if f.endswith(".tbn")])


def _read_text_file(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()
    
def _require_valid_tbn_filename(tbn_filename: str) -> None:
    if "/" in tbn_filename or "\\" in tbn_filename or not tbn_filename.endswith(".tbn"):
        raise HTTPException(status_code=400, detail="Invalid TBN filename")


def _resolve_existing_tbn_path(project_name: str, tbn_filename: str) -> tuple[str, str]:
    _require_valid_tbn_filename(tbn_filename)
    tbn_dir = _require_tbn_dir(project_name)
    tbn_path = os.path.join(tbn_dir, tbn_filename)

    if not os.path.exists(tbn_path):
        raise HTTPException(status_code=404, detail="TBN file not found")

    return tbn_dir, tbn_path


def _build_tbn_view_state(tbn_dir: str, selected: str | None, hit: int) -> dict[str, object]:
    contigs = _list_tbn_files(tbn_dir)
    content = ""
    hit_data = None
    hit_count = 0
    preamble = ""
    hit_blocks: list[dict] = []

    if selected:
        tbn_path = os.path.join(tbn_dir, selected)
        content = _read_text_file(tbn_path)
        hits = _parse_blast_hits(content)
        preamble, hit_blocks = _split_blast_text(content)
        hit_count = len(hits)

        if hits:
            hit = min(hit, len(hits) - 1)
            hit_data = hits[hit]

    return {
        "contigs": contigs,
        "selected": selected,
        "content": content,
        "hit": hit_data,
        "hit_index": hit if hit_count else 0,
        "hit_count": hit_count,
        "preamble": preamble,
        "hit_blocks": hit_blocks,
    }


def _render_tbn_viewer(
    request: Request,
    *,
    project_name: str,
    tbn_dir: str,
    selected: str | None,
    hit: int,
) -> HTMLResponse:
    state = _build_tbn_view_state(tbn_dir, selected, hit)

    contigs = state["contigs"]
    if not isinstance(contigs, list):
        raise HTTPException(status_code=500, detail="Invalid TBN viewer state: contigs")

    selected_name = state["selected"]
    if selected_name is not None and not isinstance(selected_name, str):
        raise HTTPException(status_code=500, detail="Invalid TBN viewer state: selected")

    hit_index = state["hit_index"]
    hit_count = state["hit_count"]
    if not isinstance(hit_index, int) or not isinstance(hit_count, int):
        raise HTTPException(status_code=500, detail="Invalid TBN viewer state: hit counters")

    prev_contig = None
    next_contig = None

    if selected_name is not None and selected_name in contigs:
        current_index = contigs.index(selected_name)
        prev_contig = contigs[current_index - 1] if current_index > 0 else None
        next_contig = contigs[current_index + 1] if current_index < len(contigs) - 1 else None
    elif contigs:
        next_contig = contigs[1] if len(contigs) > 1 else None

    context = {
        "request": request,
        "project_name": project_name,
        **state,
        "prev_hit": hit_index - 1 if hit_count and hit_index > 0 else None,
        "next_hit": hit_index + 1 if hit_count and hit_index < hit_count - 1 else None,
        "prev_contig": prev_contig,
        "next_contig": next_contig,
    }

    return templates.TemplateResponse("viewer.html", context)


def _parse_blast_hits(tbn_text: str) -> list[dict]:
    import re

    pattern = re.compile(r"(?= Score = )")
    parts = pattern.split(tbn_text)

    hits = []
    hit_index = 0

    for part in parts:
        if "Score =" not in part:
            continue

        score_match = re.search(r"Score =\s*([^\n,]+)", part)
        expect_match = re.search(r"Expect =\s*([^\n,]+)", part)
        frame_match = re.search(r"Frame =\s*([^\n]+)", part)
        subject_match = re.search(r"Sbjct\s+(\d+)", part)

        hits.append({
            "index": hit_index,
            "score": score_match.group(1).strip() if score_match else "",
            "expect": expect_match.group(1).strip() if expect_match else "",
            "frame": frame_match.group(1).strip() if frame_match else "",
            "subject": subject_match.group(1).strip() if subject_match else "",
            "text": part.strip(),
        })
        hit_index += 1

    return hits


def _split_blast_text(tbn_text: str) -> tuple[str, list[dict]]:
    import re

    pattern = re.compile(r"(?= Score = )")
    parts = pattern.split(tbn_text)

    preamble = ""
    hit_blocks = []
    hit_index = 0

    for part in parts:
        if "Score =" not in part:
            preamble += part
            continue

        hit_blocks.append({
            "index": hit_index,
            "text": part.strip(),
        })
        hit_index += 1

    return preamble.strip(), hit_blocks

def _parse_bsniffer_stdout(stdout: str) -> dict[str, str | int | None]:
    gene_match = re.findall(r"\n([^\n]+)\nContig:", stdout)
    contig_match = re.findall(r"Contig:\s*([^\n]+)", stdout)
    combination_match = re.findall(r"Combination:\s*(\d+)", stdout)
    score_match = re.findall(r"Raw score:\s*([^\n]+)", stdout)
    combo_hits_match = re.findall(r"Raw score:\s*[^\n]+\n([0-9,\s]+)", stdout)

    if not gene_match:
        return {
            "gene": None,
            "gene_label": None,
            "contig": None,
            "combination": None,
            "raw_score": None,
            "combination_hits": None,
        }

    return {
        "gene": gene_match[-1].strip(),
        "gene_label": gene_match[-1].strip(),
        "contig": contig_match[-1].strip() if contig_match else None,
        "combination": int(combination_match[-1]) if combination_match else None,
        "raw_score": score_match[-1].strip() if score_match else None,
        "combination_hits": combo_hits_match[-1].strip() if combo_hits_match else None,
    }

def _get_bsniffer_gene_tbn_path(project_name: str, gene_name: str) -> str:
    gt = read_gt(project_name)
    basepath = gt.get("basepath")
    if not basepath:
        raise HTTPException(status_code=400, detail="Project .gt does not define 'basepath'")

    settings = get_settings()
    gene_dir = os.path.normpath(os.path.join(settings.workspace_dir, basepath, gene_name))
    return os.path.join(gene_dir, f"{gene_name}.tbn")

@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    projects = list_gt_projects()
    return templates.TemplateResponse("home.html", {"request": request, "projects": projects})


@router.post("/docker-test")
def docker_test():
    result = run_docker(["docker", "run", "--rm", "alpine:3.20", "sh", "-lc", "echo hello-from-docker"])
    if result.returncode != 0:
        return PlainTextResponse(f"ERROR:\n{result.stderr}", status_code=500)
    return PlainTextResponse(result.stdout)


@router.post("/bati-test")
def bati_test():
    project_name = "test"
    try:
        project_metadata = get_project_metadata(project_name)
    except Exception:
        project_metadata = None
    
    r = run_shell(project_name, "bati_test", "echo BATI_OK && ls -la", timeout_s=120, project_metadata=project_metadata)
    if r.returncode != 0:
        return PlainTextResponse(
            f"BATI test failed (run_id={r.run_id}).\n\nSTDERR:\n{r.stderr}\n\nSee /projects/{project_name}/runs/{r.run_id} for logs.",
            status_code=500,
        )
    return PlainTextResponse(
        f"BATI_OK (run_id={r.run_id}).\nSee /projects/{project_name}/runs/{r.run_id} for logs.\n\n{r.stdout}"
    )


@router.get("/projects/{project_name}/runs/{run_id}", response_class=PlainTextResponse)
def view_run(project_name: str, run_id: str):
    logs = read_run_logs(project_name, run_id)
    if logs["meta"] == "" and logs["stdout"] == "" and logs["stderr"] == "":
        raise HTTPException(status_code=404, detail="Run not found")

    return PlainTextResponse(
        f"RUN {run_id}\n\nMETA:\n{logs['meta']}\n\nSTDOUT:\n{logs['stdout']}\n\nSTDERR:\n{logs['stderr']}"
    )


@router.get("/api/fs/list")
def list_directory(path: str = ""):
    """
    List directory contents for the file browser.
    
    Args:
        path: Empty string to start at the workspace root, or an absolute path
        
    Returns:
        {
            "current_rel_path": str,  # The absolute path to display/use
            "parent_path": str | null,  # Parent directory path, or null if at root
            "items": [{"name": str, "is_dir": bool, "path": str, "rel_path": str}, ...]
        }
    """
    import logging
    from pathlib import Path
    
    logger = logging.getLogger(__name__)
    settings = get_settings()

    # In container mode (BATI_CONTAINER_NAME set), the only accessible directory
    # is the mounted workspace. Use it as the root and prevent navigating above it.
    container_mode = bool(settings.bati_container_name)
    workspace_root = Path(settings.workspace_dir).resolve()
    
    try:
        logger.debug(f"[FILE-BROWSER] list_directory called with path={repr(path)}")
        
        # Default to workspace root (in container mode always; in dev mode when empty)
        if not path:
            current_path = workspace_root
            logger.debug(f"[FILE-BROWSER] Empty path, using workspace root: {current_path}")
        else:
            current_path = Path(path).expanduser()
            logger.debug(f"[FILE-BROWSER] Input path: {path} -> expanded to: {current_path}")
        
        # Ensure it exists and is a directory
        if not current_path.exists():
            logger.warning(f"[FILE-BROWSER] Path doesn't exist: {current_path}, falling back to workspace")
            current_path = workspace_root
        if not current_path.is_dir():
            logger.warning(f"[FILE-BROWSER] Path is not a directory: {current_path}, using parent")
            current_path = current_path.parent
        
        current_path = current_path.resolve()

        # In container mode, clamp to workspace root if the user navigated outside
        if container_mode:
            try:
                current_path.relative_to(workspace_root)
            except ValueError:
                logger.warning(f"[FILE-BROWSER] Container mode: path {current_path} is outside workspace, clamping to {workspace_root}")
                current_path = workspace_root

        logger.debug(f"[FILE-BROWSER] Final current_path: {current_path}")
        
        # Compute parent (None if we're already at the workspace root in container mode)
        parent_path = None
        if current_path.parent != current_path:  # not filesystem root
            candidate_parent = current_path.parent
            if container_mode:
                # Don't expose parent if it's outside the workspace
                try:
                    candidate_parent.relative_to(workspace_root)
                    parent_path = str(candidate_parent)
                except ValueError:
                    parent_path = None  # already at workspace root — no going up
            else:
                parent_path = str(candidate_parent)
        
        logger.debug(f"[FILE-BROWSER] parent_path: {parent_path}")
        
        # List items
        items = []
        try:
            for item in sorted(current_path.iterdir()):
                if not item.name.startswith('.'):  # Skip hidden files
                    items.append({
                        "name": item.name,
                        "is_dir": item.is_dir(),
                        "path": str(item.resolve()),  # Absolute path for navigation
                        "rel_path": str(item.resolve())  # Display path (absolute)
                    })
            logger.debug(f"[FILE-BROWSER] Listed {len(items)} items")
        except PermissionError:
            logger.warning(f"[FILE-BROWSER] Permission denied reading {current_path}")
            items = []
        
        response = {
            "current_rel_path": str(current_path),
            "parent_path": parent_path,
            "items": items
        }
        logger.debug(f"[FILE-BROWSER] Returning: current_rel_path={repr(str(current_path))}")
        return response
    except Exception as e:
        logger.exception(f"[FILE-BROWSER] Unexpected error: {e}")
        return {
            "current_rel_path": str(workspace_root),
            "parent_path": None,
            "items": []
        }



@router.get("/projects/new", response_class=HTMLResponse)
def new_project_form(request: Request):
    ensure_workspace_structure()
    return templates.TemplateResponse("new_project.html", {"request": request})


@router.post("/projects/new")
def create_project_route(
    workspace_root: str = Form(...),
    project_name: str = Form(...),
    results_path: str = Form(...),
    tbn_path: str = Form(...),
    prots_path: str = Form(...),
    aa_ext: str = Form(...),
    nucs_path: str = Form(""),
    nt_ext: str = Form(...),
    dbpath: str = Form(...),
):
    try:
        create_gt_project(
            ProjectCreateInput(
                workspace_root=workspace_root,
                project_name=project_name,
                results_path=results_path,
                tbn_path=tbn_path,
                prots_path=prots_path,
                aa_ext=aa_ext,
                nucs_path=nucs_path,
                nt_ext=nt_ext,
                dbpath=dbpath,
            )
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileExistsError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return RedirectResponse(url="/", status_code=HTTP_303_SEE_OTHER)


@router.post("/projects/{gt_filename}/tbex-load")
def tbex_load(gt_filename: str):
    try:
        project_name = _project_name_from_gt_filename(gt_filename)
        project_metadata = get_project_metadata(project_name)
    except Exception:
        project_metadata = None
    
    try:
        project_name = _project_name_from_gt_filename(gt_filename)
        r = run_tbex_load(project_name, gt_filename, project_metadata=project_metadata)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"TBEX execution error: {e}")

    if r.returncode != 0:
        return PlainTextResponse(
            f"TBEX failed (run_id={r.run_id}).\n\nSTDERR:\n{r.stderr}\n\nSee /projects/{project_name}/runs/{r.run_id} for logs.",
            status_code=500,
        )

    return PlainTextResponse(
        f"TBEX load done (run_id={r.run_id}).\nSee /projects/{project_name}/runs/{r.run_id} for logs.\n\n{r.stdout}"
    )

@router.get("/projects/{project_name}/contigs", response_class=PlainTextResponse)
def list_project_contigs(project_name: str):
    tbn_dir = _require_tbn_dir(project_name)
    contigs = _list_tbn_files(tbn_dir)

    if not contigs:
        return PlainTextResponse("No .tbn files found.")

    return PlainTextResponse("\n".join(contigs))


@router.get("/projects/{project_name}/tbn/{tbn_filename}", response_class=PlainTextResponse)
def view_tbn_file(project_name: str, tbn_filename: str):
    _, tbn_path = _resolve_existing_tbn_path(project_name, tbn_filename)
    content = _read_text_file(tbn_path)
    return PlainTextResponse(content)


@router.get("/projects/{project_name}/viewer", response_class=HTMLResponse)
def project_viewer(request: Request, project_name: str, hit: int = Query(0, ge=0)):
    tbn_dir = _require_tbn_dir(project_name)
    contigs = _list_tbn_files(tbn_dir)
    selected = contigs[0] if contigs else None

    return _render_tbn_viewer(
        request,
        project_name=project_name,
        tbn_dir=tbn_dir,
        selected=selected,
        hit=hit,
    )


@router.get("/projects/{project_name}/viewer/{tbn_filename}", response_class=HTMLResponse)
def project_viewer_contig(
    request: Request,
    project_name: str,
    tbn_filename: str,
    hit: int = Query(0, ge=0),
):
    _, tbn_path = _resolve_existing_tbn_path(project_name, tbn_filename)
    tbn_dir = os.path.dirname(tbn_path)

    return _render_tbn_viewer(
        request,
        project_name=project_name,
        tbn_dir=tbn_dir,
        selected=tbn_filename,
        hit=hit,
    )


@router.post("/projects/{gt_filename}/bsniffer-load")
def bsniffer_load(gt_filename: str):
    project_name = _project_name_from_gt_filename(gt_filename)

    try:
        session_id, _ = start_bsniffer_session(project_name, gt_filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BSniffer execution error: {e}")

    return RedirectResponse(
        url=f"/projects/{project_name}/bsniffer/view?session_id={session_id}",
        status_code=303,
    )


def _render_bsniffer_loading(request: Request, project_name: str, session_id: str, stdout: str) -> HTMLResponse:
    return templates.TemplateResponse(
        "bsniffer_loading.html",
        {
            "request": request,
            "project_name": project_name,
            "session_id": session_id,
            "stdout_preview": stdout[-4000:],
        },
    )


def _build_bsniffer_view_context(project_name: str, session_id: str, stdout: str) -> dict[str, object] | None:
    state = _parse_bsniffer_stdout(stdout)
    gene_name = state["gene"]

    if not isinstance(gene_name, str) or not gene_name:
        return None

    tbn_path = _get_bsniffer_gene_tbn_path(project_name, gene_name)
    if not os.path.exists(tbn_path):
        raise HTTPException(status_code=404, detail=f"Expected gene TBN not found: {tbn_path}")

    return {
        "project_name": project_name,
        "session_id": session_id,
        "gene_name": gene_name,
        "contig_name": state["contig"],
        "combination": state["combination"],
        "raw_score": state["raw_score"],
        "combination_hits": state["combination_hits"],
        "tbn_content": _read_text_file(tbn_path),
    }


@router.get("/projects/{project_name}/bsniffer/view", response_class=HTMLResponse)
def bsniffer_view(request: Request, project_name: str, session_id: str):
    try:
        get_bsniffer_session(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown BSniffer session")

    try:
        refresh_bsniffer_session_output(session_id, timeout_s=1.0)
    except Exception:
        pass

    session = get_bsniffer_session(session_id)
    stdout = session.transcript
    context = _build_bsniffer_view_context(project_name, session_id, stdout)

    if context is None:
        return _render_bsniffer_loading(request, project_name, session_id, stdout)

    return templates.TemplateResponse(
        "bsniffer_view.html",
        {
            "request": request,
            **context,
        },
    )


@router.post("/projects/{gt_filename}/bsniffer/action")
def bsniffer_action(gt_filename: str, action: str = Form(...), session_id: str = Form(...)):
    project_name = _project_name_from_gt_filename(gt_filename)

    action_map = {
        "accept_combination": "1",
        "previous_combination": "2",
        "next_combination": "3",
        "previous_contig": "4",
        "next_contig": "5",
        "mark_used_hits": "7",
        "pass_gene": "pass_gene",
    }

    action_input = action_map.get(action)
    if action_input is None:
        raise HTTPException(status_code=400, detail=f"Unsupported BSniffer action: {action}")

    try:
        send_bsniffer_action(session_id, action_input)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BSniffer action execution error: {e}")

    return RedirectResponse(
        url=f"/projects/{project_name}/bsniffer/view?session_id={session_id}",
        status_code=303,
    )

@router.post("/projects/{gt_filename}/bsniffer/close")
def bsniffer_close(gt_filename: str, session_id: str = Form(...)):
    _project_name_from_gt_filename(gt_filename)
    stop_bsniffer_session(session_id)
    return RedirectResponse(url="/", status_code=303)