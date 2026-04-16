from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from ..services.project_service import list_gt_projects

from ..services.project_state_service import get_all_bsniffer_genes, get_bgmix_state, is_project_ready_for_bgmix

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
        except Exception:
            # Fallback if tbn dir not yet created or other error
            genes = []
        
        # Get BGmix state
        bgmix_state = get_bgmix_state(project_name)
        bgmix_ready = is_project_ready_for_bgmix(project_name)
            
        total = len(genes)
        accepted = sum(1 for g in genes if g.get("status") == "accepted")
        skipped = sum(1 for g in genes if g.get("status") == "skipped")
        no_hits = sum(1 for g in genes if g.get("status") == "no_hits")
        pending = sum(1 for g in genes if g.get("status") == "pending")
        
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
            "bgmix_ready": bgmix_ready,
            "bgmix_completed": bgmix_state.get("completed", False),
            "bgmix_started": bgmix_state.get("started", False),
        })

    return templates.TemplateResponse("home.html", {"request": request, "projects": projects})