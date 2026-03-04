import os
import re

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.status import HTTP_303_SEE_OTHER

from .bati_runner import (
    ensure_workspace_structure,
    list_gt_projects,
    read_run_logs,
    run_shell,
    run_tbex_load,
)
from .docker_runner import run_docker

templates = Jinja2Templates(directory="templates")
router = APIRouter()

def _validate_project_name(name: str) -> str:
    # Keep it simple and safe for filenames
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
        raise ValueError("Invalid project name. Use letters, numbers, _, ., - (max 64).")
    return name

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
    r = run_shell("bati_test", "echo BATI_OK && ls -la", timeout_s=120)
    if r.returncode != 0:
        return PlainTextResponse(
            f"BATI test failed (run_id={r.run_id}).\n\nSTDERR:\n{r.stderr}\n\nSee /runs/{r.run_id} for logs.",
            status_code=500,
        )
    return PlainTextResponse(f"BATI_OK (run_id={r.run_id}).\nSee /runs/{r.run_id} for logs.\n\n{r.stdout}")

@router.get("/runs/{run_id}", response_class=PlainTextResponse)
def view_run(run_id: str):
    logs = read_run_logs(run_id)
    if logs["step"] == "" and logs["stdout"] == "" and logs["stderr"] == "":
        raise HTTPException(status_code=404, detail="Run not found")
    return PlainTextResponse(
        f"RUN {run_id}\n\nSTEP:\n{logs['step']}\n\nSTDOUT:\n{logs['stdout']}\n\nSTDERR:\n{logs['stderr']}"
    )

@router.get("/projects/new", response_class=HTMLResponse)
def new_project_form(request: Request):
    ensure_workspace_structure()
    return templates.TemplateResponse("new_project.html", {"request": request})

@router.post("/projects/new")
def create_gt_project(
    project_name: str = Form(...),
    results_path: str = Form("results/"),
    template_seq_file: str = Form(""),
    tbn_path: str = Form("tbn/"),
    prots_path: str = Form("prots/"),
    aa_ext: str = Form("aa"),
    nucs_path: str = Form("seqs/"),
    nt_ext: str = Form("seq"),
    dbpath: str = Form("contig.seq"),
):
    ensure_workspace_structure()
    name = _validate_project_name(project_name)

    ws = os.path.abspath("workspace")
    projects_dir = os.path.join(ws, "projects")

    gt_path = os.path.join(projects_dir, f"{name}.gt")

    if os.path.exists(gt_path):
        # potentially change for security or other behaviour
        return PlainTextResponse("Project already exists.", status_code=400)

    # Write .gt file to load project later
    lines = [
        f"ppath={prots_path}",
        f"nt_ext={nt_ext}",
        f"tbnpath={tbn_path}",
        f"aa_ext={aa_ext}",
        f"npath={nucs_path}",
        f"dbpath={dbpath}",
        "basepath=./",
    ]

    with open(gt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    # Optionally store extra info for later
    meta_path = os.path.join(projects_dir, f"{name}.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        f.write(
            '{\n'
            f'  "project_name": "{name}",\n'
            f'  "results_path": "{results_path}",\n'
            f'  "template_seq_file": "{template_seq_file}"\n'
            '}\n'
        )

    return RedirectResponse(url="/", status_code=HTTP_303_SEE_OTHER)

@router.post("/projects/{gt_filename}/tbex-load")
def tbex_load(gt_filename: str):
    """Load an existing .gt project through TBEX (interactive) by feeding stdin."""
    try:
        r = run_tbex_load(gt_filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project .gt not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"TBEX execution error: {e}")

    if r.returncode != 0:
        return PlainTextResponse(
            f"TBEX failed (run_id={r.run_id}).\n\nSTDERR:\n{r.stderr}\n\nSee /runs/{r.run_id} for logs.",
            status_code=500,
        )

    return PlainTextResponse(f"TBEX load done (run_id={r.run_id}).\nSee /runs/{r.run_id} for logs.\n\n{r.stdout}")