from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.status import HTTP_303_SEE_OTHER

from ..services.project_service import ProjectCreateInput, create_gt_project
from ..services.workspace_service import ensure_workspace_structure

templates = Jinja2Templates(directory="templates")
router = APIRouter()


@router.get("/projects/new", response_class=HTMLResponse)
def new_project_form(request: Request):
    ensure_workspace_structure()
    return templates.TemplateResponse("new_project.html", {"request": request})


@router.post("/projects/new")
def create_project_route(
    project_name: str = Form(...),
    workspace_root: str = Form(...),
    results_path: str = Form(...),
    tbn_path: str = Form(...),
    prots_path: str = Form(...),
    aa_ext: str = Form(...),
    nucs_path: str = Form(""),
    nt_ext: str = Form(...),
    dbpath: str = Form(...),
):
    import logging
    logger = logging.getLogger(__name__)
    
    logger.info(f"[CREATE-PROJECT] Received form data:")
    logger.info(f"  workspace_root: {repr(workspace_root)}")
    logger.info(f"  project_name: {repr(project_name)}")
    logger.info(f"  results_path: {repr(results_path)}")
    logger.info(f"  tbn_path: {repr(tbn_path)}")
    
    # Validate workspace_root before proceeding
    if not workspace_root or workspace_root.strip() == "":
        logger.error("[CREATE-PROJECT] workspace_root is empty!")
        raise HTTPException(status_code=400, detail="Workspace root is required and cannot be empty")
    
    if workspace_root == "/":
        logger.error("[CREATE-PROJECT] workspace_root is root directory - this is not allowed!")
        raise HTTPException(status_code=400, detail="Workspace root cannot be the system root directory (/)")
    
    try:
        create_gt_project(
            ProjectCreateInput(
                project_name=project_name,
                workspace_root=workspace_root,
                results_path=results_path,
                tbn_path=tbn_path,
                prots_path=prots_path,
                aa_ext=aa_ext,
                nucs_path=nucs_path,
                nt_ext=nt_ext,
                dbpath=dbpath,
            )
        )
        logger.info("[CREATE-PROJECT] Successfully created project")
    except ValueError as e:
        logger.error(f"[CREATE-PROJECT] ValueError: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except FileExistsError as e:
        logger.error(f"[CREATE-PROJECT] FileExistsError: {e}")
        raise HTTPException(status_code=400, detail=str(e))

    return RedirectResponse(url="/", status_code=HTTP_303_SEE_OTHER)