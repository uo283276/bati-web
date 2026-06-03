from __future__ import annotations

import json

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
    get_project_state,
    save_genetuner_draft,
    mark_genetuner_started,
    mark_genetuner_completed,
)
from ..services.run_service import log_project_error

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
    gene: str | None = Query(None),
):
    project_name = _project_name_from_gt_filename(gt_filename)

    selected_gene = None
    try:
        data = get_project_state(project_name)
        genes = data.get("genes", {})

        ready_genes = []
        for gname, info in genes.items():
            if not isinstance(info, dict):
                continue
            if info.get("ready_for_genetuner") and not info.get("genetuner_completed"):
                ready_genes.append({
                    "name": gname,
                    "has_draft": bool(info.get("genetuner_draft")),
                    "is_started": bool(info.get("genetuner_started"))
                })

        # Priority: requested gene, draft, then first ready gene.
        if gene and any(rg["name"] == gene for rg in ready_genes):
            selected_gene = gene

        if not selected_gene:
            for rg in ready_genes:
                if rg["has_draft"]:
                    selected_gene = rg["name"]
                    break

        if not selected_gene and len(ready_genes) > 1:
            return templates.TemplateResponse(
                "genetuner_select.html",
                {
                    "request": request,
                    "project_name": project_name,
                    "gt_filename": gt_filename,
                    "genes": ready_genes,
                }
            )

        if not selected_gene and ready_genes:
            selected_gene = ready_genes[0]["name"]
    except Exception as exc:
        log_project_error(project_name, context="genetuner.auto_select", error=exc)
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
        log_project_error(
            project_name,
            context="genetuner.start",
            error=exc,
            details={"gene": gene},
        )
        raise HTTPException(status_code=500, detail=f"GeneTuner execution error: {exc}") from exc

    try:
        payload = json.loads(initial_json)
    except json.JSONDecodeError as exc:
        stop_genetuner_session(session_id)
        log_project_error(
            project_name,
            context="genetuner.initial_json",
            error=exc,
            details={"gene": gene, "session_id": session_id, "initial_json": initial_json[-4000:]},
        )
        raise HTTPException(
            status_code=500,
            detail="GeneTuner did not return valid initial JSON. Check the BATI container logs for the underlying GeneTuner/BLAST error.",
        ) from exc
    if not payload.get("full_seq"):
        stop_genetuner_session(session_id)
        contig = payload.get("contig", {}).get("chr", "unknown contig") if isinstance(payload, dict) else "unknown contig"
        log_project_error(
            project_name,
            context="genetuner.sequence_missing",
            message="GeneTuner did not return full sequence data.",
            details={"gene": gene, "session_id": session_id, "contig": contig},
        )
        raise HTTPException(
            status_code=500,
            detail=f"GeneTuner could not load sequence data for {contig}. Check that the FASTA header used by the TBN file is present in the selected reference genome.",
        )

    mark_genetuner_started(project_name, gene)

    return JSONResponse(content={"session_id": session_id, "state": payload})


@router.post("/projects/{gt_filename}/genetuner/action")
def genetuner_action(
    gt_filename: str,
    session_id: str = Form(...),
    action: str = Form(...),
) -> JSONResponse:
    project_name = _project_name_from_gt_filename(gt_filename)
    try:
        new_json = send_genetuner_action(session_id, action)
    except Exception as exc:
        log_project_error(
            project_name,
            context="genetuner.action",
            error=exc,
            details={"session_id": session_id, "action": action},
        )
        raise HTTPException(status_code=500, detail=f"GeneTuner action error: {exc}") from exc

    try:
        payload = json.loads(new_json)
    except json.JSONDecodeError as exc:
        log_project_error(
            project_name,
            context="genetuner.action_json",
            error=exc,
            details={"session_id": session_id, "action": action, "response": new_json[-4000:]},
        )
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
    except json.JSONDecodeError as exc:
        log_project_error(
            project_name,
            context="genetuner.autosave_json",
            error=exc,
            details={"gene": gene, "session_id": session_id},
        )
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
        if completed.lower() == "true":
            mark_genetuner_completed(project_name, gene)

    return JSONResponse(content={"status": "closed"})
