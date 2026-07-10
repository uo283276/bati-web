from __future__ import annotations

import os

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.status import HTTP_303_SEE_OTHER

from ..services.gt_service import read_gt
from ..services.project_service import (
    get_project_metadata,
    list_gt_projects,
    list_project_notes,
)
from ..services.project_state_service import get_all_bsniffer_genes, get_bgmix_state
from ..services.run_service import log_project_error
from ..services.useful_links_service import add_useful_link, list_useful_links
from ..services.workspace_service import resolve_path

templates = Jinja2Templates(directory="templates")
router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    project_filenames = list_gt_projects()
    projects = []
    
    for filename in project_filenames:
        # Base name without .gt extension
        project_name = filename[:-3] if filename.endswith('.gt') else filename
        
        try:
            genes = get_all_bsniffer_genes(project_name)
        except Exception as exc:
            # Fallback if tbn dir not yet created or other error
            log_project_error(project_name, context="home.load_genes", error=exc)
            genes = []
        
        # Get BGmix state
        bgmix_state = get_bgmix_state(project_name)
        notes = []
        try:
            # Notes are optional metadata; a malformed or missing sidecar should
            # not prevent the project list from rendering.
            notes = list_project_notes(project_name)
        except Exception as exc:
            log_project_error(project_name, context="home.load_notes", error=exc)
            notes = []
            
        total = len(genes)
        accepted = sum(1 for g in genes if g.get("status") == "accepted")
        skipped = sum(1 for g in genes if g.get("status") == "skipped")
        no_hits = sum(1 for g in genes if g.get("status") == "no_hits")
        pending = sum(1 for g in genes if g.get("status") == "pending")
        
        # Check for summary files in results folder
        summary_completed = False
        blast_summary_completed = False
        try:
            gt = read_gt(project_name)
            meta = get_project_metadata(project_name)
            res_path_rel = gt.get("basepath")
            if res_path_rel:
                res_dir = resolve_path(res_path_rel, workspace_root=meta.get("workspace_root"))
                summary_completed = os.path.exists(os.path.join(res_dir, "summary.txt"))
                blast_summary_completed = os.path.exists(os.path.join(res_dir, "blast_summary.html"))
        except Exception as exc:
            log_project_error(project_name, context="home.check_summary_files", error=exc)
            pass

        projects.append({
            "name": project_name,        # 'test'
            "filename": filename,       # 'test.gt'
            "progress": {
                "total": total,
                "accepted": accepted,
                "skipped": skipped,
                "no_hits": no_hits,
                "pending": pending,
                "completed": accepted + skipped + no_hits
            },
            "genes": genes,
            "notes": notes,
            "bgmix_completed": bgmix_state.get("completed", False) or blast_summary_completed,
            "bgmix_started": bgmix_state.get("started", False),
            "summary_completed": summary_completed,
        })

    useful_links = list_useful_links()

    return templates.TemplateResponse(
        "home.html",
        {
            "request": request,
            "projects": projects,
            "useful_links": useful_links,
            "link_error": request.query_params.get("link_error", ""),
        },
    )


@router.post("/useful-links")
def add_useful_link_route(
    nickname: str = Form(...),
    url: str = Form(...),
):
    import urllib.parse

    try:
        add_useful_link(nickname, url)
        location = "/?msg=" + urllib.parse.quote("Useful link added")
    except ValueError as exc:
        location = "/?link_error=" + urllib.parse.quote(str(exc))

    return RedirectResponse(url=location, status_code=HTTP_303_SEE_OTHER)
