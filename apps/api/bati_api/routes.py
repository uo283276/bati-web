from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates

from .docker_runner import run_docker

import os
import re
from fastapi import Form
from fastapi.responses import RedirectResponse
from starlette.status import HTTP_303_SEE_OTHER

from .settings import get_settings


templates = Jinja2Templates(directory="templates")
router = APIRouter()

def _workspace_dirs():
    s = get_settings()
    base = s.workspace_dir  # should be "workspace"
    return {
        "base": base,
        "projects": os.path.join(base, "projects"),
        "seqs": os.path.join(base, "seqs"),
        "prots": os.path.join(base, "prots"),
        "tbn": os.path.join(base, "tbn"),
        "results": os.path.join(base, "results"),
    }

def _ensure_workspace_structure():
    d = _workspace_dirs()
    for k, path in d.items():
        if k == "base":
            continue
        os.makedirs(path, exist_ok=True)

def _list_gt_projects():
    d = _workspace_dirs()
    _ensure_workspace_structure()
    files = []
    for name in os.listdir(d["projects"]):
        if name.endswith(".gt"):
            files.append(name)
    return sorted(files)

def _validate_project_name(name: str) -> str:
    # Keep it simple and safe for filenames
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
        raise ValueError("Invalid project name. Use letters, numbers, _, ., - (max 64).")
    return name


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    projects = _list_gt_projects()
    return templates.TemplateResponse("home.html", {"request": request, "projects": projects})

@router.post("/docker-test")
def docker_test():
    result = run_docker(["docker", "run", "--rm", "alpine:3.20", "sh", "-lc", "echo hello-from-docker"])
    if result.returncode != 0:
        return PlainTextResponse(f"ERROR:\n{result.stderr}", status_code=500)
    return PlainTextResponse(result.stdout)

@router.post("/bati-test")
def bati_test():
    # Ajusta sh/bash según lo que te funcione en terminal
    result = run_docker([
        "docker", "run", "--rm",
        "mohingudino/bati:latest",
        "sh", "-lc", "echo BATI_OK && ls -la"
    ], timeout_s=120)

    if result.returncode != 0:
        return PlainTextResponse(f"ERROR:\n{result.stderr}", status_code=500)
    return PlainTextResponse(result.stdout)

@router.get("/projects/new", response_class=HTMLResponse)
def new_project_form(request: Request):
    _ensure_workspace_structure()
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
    _ensure_workspace_structure()
    name = _validate_project_name(project_name)

    d = _workspace_dirs()
    gt_path = os.path.join(d["projects"], f"{name}.gt")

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
    meta_path = os.path.join(d["projects"], f"{name}.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        f.write(
            '{\n'
            f'  "project_name": "{name}",\n'
            f'  "results_path": "{results_path}",\n'
            f'  "template_seq_file": "{template_seq_file}"\n'
            '}\n'
        )

    return RedirectResponse(url="/", status_code=HTTP_303_SEE_OTHER)

@router.post("/bati-tbex")
def bati_tbex():
    result = run_docker([
        "docker", "run",
        "mohingudino/bati:latest",
        "tbex", 
    ])