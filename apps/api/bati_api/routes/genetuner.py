from __future__ import annotations

import json
import os

from fastapi import APIRouter, HTTPException, Query, Request, Form
from fastapi.responses import JSONResponse, HTMLResponse
from fastapi.templating import Jinja2Templates

from ..services.bati_runner import (
    start_genetuner_session,
    send_genetuner_action,
    stop_genetuner_session
)
from ..services.project_service import get_project_metadata
from ..services.project_state_service import (
    save_genetuner_draft,
    clear_genetuner_draft,
)

router = APIRouter()
templates = Jinja2Templates(directory="templates")


def _project_name_from_gt_filename(gt_filename: str) -> str:
    if not gt_filename.endswith(".gt") or "/" in gt_filename or "\\" in gt_filename:
        raise HTTPException(status_code=400, detail="Invalid project filename")
    return gt_filename[:-3]


@router.get("/projects/{gt_filename}/genetuner/auto", response_class=HTMLResponse)
def genetuner_auto_select(
    request: Request,
    gt_filename: str,
):
    project_name = _project_name_from_gt_filename(gt_filename)
    json_path = os.path.join("workspace", "projects", f"{project_name}.state.json")

    selected_gene = None
    try:
        with open(json_path, "r") as f:
            data = json.load(f)
            genes = data.get("genes", {})

            # Priority 1: genes with a draft (user started but didn't complete)
            for gene_name, info in genes.items():
                if (
                    info.get("ready_for_genetuner")
                    and not info.get("genetuner_completed")
                    and info.get("genetuner_draft")
                ):
                    selected_gene = gene_name
                    break

            # Priority 2: any gene ready but not completed
            if not selected_gene:
                for gene_name, info in genes.items():
                    if info.get("ready_for_genetuner") and not info.get("genetuner_completed"):
                        selected_gene = gene_name
                        break
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not read project JSON: {exc}")
    
    if not selected_gene:
        msg = "<h3>All genes completed or none ready for GeneTuner!</h3><a href='/'>Go Back</a>"
        return HTMLResponse(f"<div style='padding:2rem;font-family:sans-serif'>{msg}</div>")

    return templates.TemplateResponse(
        "genetuner_view.html",
        {
            "request": request,
            "project_name": project_name,
            "gt_filename": gt_filename,
            "gene": selected_gene,
        },
    )

@router.post("/projects/{gt_filename}/genetuner/start")
def genetuner_start(
    gt_filename: str,
    gene: str = Form(..., description="Gene or tbn file to open in GeneTuner"),
) -> JSONResponse:
    project_name = _project_name_from_gt_filename(gt_filename)

    try:
        project_metadata = get_project_metadata(project_name)
    except Exception:
        project_metadata = None

    try:
        session_id, initial_json = start_genetuner_session(
            project_name=project_name, 
            gt_filename=gt_filename, 
            gene=gene,
            project_metadata=project_metadata,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"GeneTuner execution error: {exc}") from exc

    # Mark gene as started in the project JSON
    json_path = os.path.join("workspace", "projects", f"{project_name}.state.json")
    try:
        with open(json_path, "r") as f:
            data = json.load(f)
        if "genes" in data and gene in data["genes"]:
            data["genes"][gene]["genetuner_started"] = True
        with open(json_path, "w") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass

    return JSONResponse(content={"session_id": session_id, "state": json.loads(initial_json)})


@router.post("/projects/{gt_filename}/genetuner/action")
def genetuner_action(
    gt_filename: str,
    session_id: str = Form(...),
    action: str = Form(...),
) -> JSONResponse:
    try:
        new_json = send_genetuner_action(session_id, action)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"GeneTuner action error: {exc}") from exc

    try:
        payload = json.loads(new_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=500, detail="GeneTuner returned invalid JSON after action."
        ) from exc

    return JSONResponse(content={"session_id": session_id, "state": payload})


@router.post("/projects/{gt_filename}/genetuner/autosave")
def genetuner_autosave(
    gt_filename: str,
    session_id: str = Form(...),
    gene: str = Form(...),
    exon_state: str = Form(...),
):
    """Persist current exon state as a draft so the user can resume later."""
    project_name = _project_name_from_gt_filename(gt_filename)
    try:
        draft = json.loads(exon_state)
    except json.JSONDecodeError:
        draft = {"raw": exon_state}

    save_genetuner_draft(project_name, gene, draft)
    return JSONResponse(content={"status": "saved"})


@router.post("/projects/{gt_filename}/genetuner/close")
def genetuner_close(
    gt_filename: str,
    session_id: str = Form(...),
    gene: str = Form(None),
    completed: str = Form("false"),
):
    """Close a GeneTuner session.

    If completed=true, mark the gene as done and clear the draft.
    If completed=false, just close the session (draft was already autosaved).
    """
    project_name = _project_name_from_gt_filename(gt_filename)

    # Always stop the backend process
    stop_genetuner_session(session_id)

    if gene:
        json_path = os.path.join("workspace", "projects", f"{project_name}.state.json")
        try:
            with open(json_path, "r") as f:
                data = json.load(f)
            if "genes" in data and gene in data["genes"]:
                if completed.lower() == "true":
                    data["genes"][gene]["genetuner_completed"] = True
                    data["genes"][gene].pop("genetuner_draft", None)
                # If not completed, the draft stays as-is (already autosaved)
            with open(json_path, "w") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    return JSONResponse(content={"status": "closed"})