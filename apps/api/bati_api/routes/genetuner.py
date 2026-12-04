"""
GeneTuner pages and endpoints.

``auto`` picks a gene (or shows the chooser) and renders the editor; the
editor then starts GeneTuner, sends actions, autosaves drafts and closes the
session. In a multi-genome project the chooser lists the ready genes of every
genome, and it is shown when this genome has none left. Logic in
``services.genetuner_service``.
"""

from __future__ import annotations

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse

from ..services import genetuner_service
from ..services.genetuner_service import GeneTunerError
from ..services.multigenome_service import display_name
from .common import http_error, project_name_from_gt_filename, templates

router = APIRouter()


@router.get("/projects/{gt_filename}/genetuner/auto", response_class=HTMLResponse)
def genetuner_auto_select(
    request: Request, gt_filename: str, gene: str | None = Query(None), choose: bool = Query(False)
):
    """Open the editor on the right gene, or let the user choose one (``choose=1`` forces the chooser)."""
    project_name = project_name_from_gt_filename(gt_filename)
    try:
        choice = genetuner_service.choose_gene(project_name, gene)
        sections = genetuner_service.ready_genes_by_genome(project_name)
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="genetuner.auto_select",
                         prefix="Could not read project JSON: ")

    page = {
        "request": request, "project_name": project_name, "gt_filename": gt_filename,
        "display_name": display_name(project_name),
    }
    ready_elsewhere = any(s["genes"] for s in sections if not s["current"])
    if choose or choice.needs_user_choice or (choice.gene is None and ready_elsewhere):
        return templates.TemplateResponse("genetuner_select.html", {**page, "sections": sections})
    if not choice.gene:
        msg = "<h3>All genes completed or none ready for GeneTuner!</h3><a href='/'>Go Back</a>"
        return HTMLResponse(f"<div style='padding:2rem;font-family:sans-serif'>{msg}</div>")
    return templates.TemplateResponse("genetuner_view.html", {**page, "gene": choice.gene})


@router.post("/projects/{gt_filename}/genetuner/start")
def genetuner_start(
    gt_filename: str,
    gene: str = Form(..., description="Gene or tbn file to open in GeneTuner"),
) -> JSONResponse:
    """Start GeneTuner for a gene and return its initial gene model."""
    project_name = project_name_from_gt_filename(gt_filename)
    try:
        session_id, payload = genetuner_service.start(project_name, gt_filename, gene)
    except GeneTunerError as exc:
        raise http_error(RuntimeError(str(exc)))
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="genetuner.start", details={"gene": gene},
                         prefix="GeneTuner execution error: ")
    return JSONResponse(content={"session_id": session_id, "state": payload})


@router.post("/projects/{gt_filename}/genetuner/action")
def genetuner_action(gt_filename: str, session_id: str = Form(...), action: str = Form(...)) -> JSONResponse:
    """Send one action (key) to GeneTuner and return the updated model."""
    project_name = project_name_from_gt_filename(gt_filename)
    try:
        payload = genetuner_service.send_action(project_name, session_id, action)
    except GeneTunerError as exc:
        raise http_error(RuntimeError(str(exc)))
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="genetuner.action",
                         details={"session_id": session_id, "action": action}, prefix="GeneTuner action error: ")
    return JSONResponse(content={"session_id": session_id, "state": payload})


@router.post("/projects/{gt_filename}/genetuner/autosave")
def genetuner_autosave(
    gt_filename: str,
    session_id: str = Form(...),
    gene: str = Form(...),
    exon_state: str = Form(...),
):
    """Persist the current exon state as a draft so the user can resume later."""
    genetuner_service.autosave(project_name_from_gt_filename(gt_filename), gene, exon_state)
    return JSONResponse(content={"status": "saved"})


@router.post("/projects/{gt_filename}/genetuner/close")
def genetuner_close(
    gt_filename: str,
    session_id: str = Form(...),
    gene: str = Form(None),
    completed: str = Form("false"),
):
    """Close GeneTuner; ``completed=true`` marks the gene as done."""
    genetuner_service.close(
        project_name_from_gt_filename(gt_filename), session_id, gene, completed.lower() == "true"
    )
    return JSONResponse(content={"status": "closed"})
