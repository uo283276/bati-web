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

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.status import HTTP_303_SEE_OTHER

from ..services.bati_runner import run_shell, run_tbex_load
from ..adapters.docker_runner import run_docker
from ..services.project_service import ProjectCreateInput, create_gt_project, list_gt_projects
from ..services.run_service import read_run_logs
from ..services.workspace_service import ensure_workspace_structure
from ..services.gt_service import get_tbn_dir

import os


templates = Jinja2Templates(directory="templates")
router = APIRouter()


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
    r = run_shell(project_name, "bati_test", "echo BATI_OK && ls -la", timeout_s=120)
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


@router.post("/projects/{gt_filename}/tbex-load")
def tbex_load(gt_filename: str):
    try:
        project_name = gt_filename[:-3]
        r = run_tbex_load(project_name, gt_filename)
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
    try:
        tbn_dir = get_tbn_dir(project_name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project file not found: {project_name}.gt")
    except KeyError:
        raise HTTPException(status_code=400, detail="Project .gt does not define 'tbnpath'")

    if not os.path.isdir(tbn_dir):
        raise HTTPException(status_code=404, detail=f"TBN directory not found for project '{project_name}'")

    contigs = sorted([f for f in os.listdir(tbn_dir) if f.endswith(".tbn")])

    if not contigs:
        return PlainTextResponse("No .tbn files found.")

    return PlainTextResponse("\n".join(contigs))


@router.get("/projects/{project_name}/tbn/{tbn_filename}", response_class=PlainTextResponse)
def view_tbn_file(project_name: str, tbn_filename: str):
    if "/" in tbn_filename or "\\" in tbn_filename or not tbn_filename.endswith(".tbn"):
        raise HTTPException(status_code=400, detail="Invalid TBN filename")

    try:
        tbn_dir = get_tbn_dir(project_name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project file not found: {project_name}.gt")
    except KeyError:
        raise HTTPException(status_code=400, detail="Project .gt does not define 'tbnpath'")

    tbn_path = os.path.join(tbn_dir, tbn_filename)

    if not os.path.exists(tbn_path):
        raise HTTPException(status_code=404, detail="TBN file not found")

    with open(tbn_path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    return PlainTextResponse(content)

@router.get("/projects/{project_name}/viewer", response_class=HTMLResponse)
def project_viewer(request: Request, project_name: str):
    try:
        tbn_dir = get_tbn_dir(project_name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project file not found: {project_name}.gt")
    except KeyError:
        raise HTTPException(status_code=400, detail="Project .gt does not define 'tbnpath'")

    if not os.path.isdir(tbn_dir):
        raise HTTPException(status_code=404, detail=f"TBN directory not found for project '{project_name}'")

    contigs = sorted([f for f in os.listdir(tbn_dir) if f.endswith(".tbn")])

    selected = contigs[0] if contigs else None
    content = ""

    if selected:
        tbn_path = os.path.join(tbn_dir, selected)
        with open(tbn_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

    return templates.TemplateResponse(
        "viewer.html",
        {
            "request": request,
            "project_name": project_name,
            "contigs": contigs,
            "selected": selected,
            "content": content,
        },
    )

@router.get("/projects/{project_name}/viewer/{tbn_filename}", response_class=HTMLResponse)
def project_viewer_contig(request: Request, project_name: str, tbn_filename: str):
    if "/" in tbn_filename or "\\" in tbn_filename or not tbn_filename.endswith(".tbn"):
        raise HTTPException(status_code=400, detail="Invalid TBN filename")

    try:
        tbn_dir = get_tbn_dir(project_name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project file not found: {project_name}.gt")
    except KeyError:
        raise HTTPException(status_code=400, detail="Project .gt does not define 'tbnpath'")

    contigs = sorted([f for f in os.listdir(tbn_dir) if f.endswith(".tbn")])

    tbn_path = os.path.join(tbn_dir, tbn_filename)
    if not os.path.exists(tbn_path):
        raise HTTPException(status_code=404, detail="TBN file not found")

    with open(tbn_path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    return templates.TemplateResponse(
        "viewer.html",
        {
            "request": request,
            "project_name": project_name,
            "contigs": contigs,
            "selected": tbn_filename,
            "content": content,
        },
    )