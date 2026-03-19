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