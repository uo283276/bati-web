"""
BSniffer pages and endpoints.

Flow: ``bsniffer-load`` opens the next pending gene (skipping genes without
hits) and redirects to the view; the view polls ``state``; buttons post to
``action``. When BSniffer finishes a gene it closes, and the page is sent back
to ``bsniffer-load`` for the next one. In a multi-genome project, when this
genome has no pending genes the next genome's are opened, and the navigator
can jump to a gene of any genome. Logic in ``services.bsniffer_service``.
"""

from __future__ import annotations

from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..services import bsniffer_service
from ..services.bati_runner import stop_bsniffer_session
from ..services.multigenome_service import display_name
from .common import http_error, project_name_from_gt_filename, templates

router = APIRouter()


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url=url, status_code=303)


def _load_url(gt_filename: str, msg: str) -> str:
    return f"/projects/{gt_filename}/bsniffer-load?msg={quote(msg)}"


def _open_or_redirect(project_name: str, gt_filename: str, gene: str, msg: str | None) -> RedirectResponse:
    """Open ``gene`` in BSniffer; genes without hits are passed automatically."""
    try:
        session_id = bsniffer_service.open_gene(project_name, gt_filename, gene)
    except Exception as exc:
        raise http_error(
            exc, project_name=project_name, context="bsniffer.load", details={"gene": gene},
            prefix=f"BSniffer execution error for gene '{gene}': ",
        )
    if session_id is None:
        note = f"No hits found for {gene}, automatically passed."
        return _redirect(_load_url(gt_filename, f"{msg} {note}" if msg else note))

    url = f"/projects/{project_name}/bsniffer/view?session_id={session_id}"
    return _redirect(f"{url}&msg={quote(msg)}" if msg else url)


def _load_next(gt_filename: str, msg: str | None = None) -> RedirectResponse:
    project_name = project_name_from_gt_filename(gt_filename)
    found = bsniffer_service.next_pending_gene(project_name)
    if not found:
        return _redirect("/?msg=" + quote(f"No pending genes left. {msg}" if msg else "No pending genes left."))
    target, gene = found
    if target != project_name:
        moved = f"Moved to {display_name(target)}."
        msg = f"{msg} {moved}" if msg else moved
    return _open_or_redirect(target, f"{target}.gt", gene, msg)


@router.get("/projects/{gt_filename}/bsniffer-load")
def bsniffer_load_get(gt_filename: str, msg: str | None = None):
    """Open the next pending gene (used by redirects)."""
    return _load_next(gt_filename, msg=msg)


@router.post("/projects/{gt_filename}/bsniffer-load")
def bsniffer_load(gt_filename: str):
    """Open the next pending gene (home page button)."""
    return _load_next(gt_filename)


@router.post("/projects/{gt_filename}/bsniffer-load-gene")
def bsniffer_load_gene(gt_filename: str, gene_name: str = Form(...), close_session_id: Optional[str] = Form(None)):
    """Open a gene chosen in the navigator (possibly of another genome), closing the current session."""
    project_name = project_name_from_gt_filename(gt_filename)
    if close_session_id:
        stop_bsniffer_session(close_session_id)
    return _open_or_redirect(project_name, gt_filename, gene_name, None)


@router.get("/projects/{project_name}/bsniffer/view", response_class=HTMLResponse)
def bsniffer_view(request: Request, project_name: str, session_id: str, msg: str | None = None):
    """BSniffer page, or a loading page while BSniffer starts."""
    try:
        stdout, context = bsniffer_service.session_view(project_name, session_id)
    except KeyError:
        raise http_error(KeyError("Unknown BSniffer session"))

    if context is None:
        return templates.TemplateResponse(
            "bsniffer_loading.html",
            {"request": request, "project_name": project_name, "session_id": session_id, "stdout_preview": stdout[-4000:]},
        )
    return templates.TemplateResponse("bsniffer_view.html", {"request": request, **context})


@router.get("/projects/{project_name}/bsniffer/state")
def bsniffer_state(project_name: str, session_id: str):
    """Current BSniffer state as JSON (polled by the page)."""
    try:
        stdout, context = bsniffer_service.session_view(project_name, session_id)
    except KeyError:
        raise http_error(KeyError("Unknown BSniffer session"))

    if context is None:
        return JSONResponse({"status": "loading", "stdout_preview": stdout[-2000:]})

    hits = context["combination_hits"]
    return JSONResponse({
        "status": "ready",
        "gene_name": context["gene_name"],
        "contig_name": context["contig_name"],
        "combination": context["combination"],
        "raw_score": context["raw_score"],
        "combination_hits": ", ".join(map(str, hits)) if hits else "-",
        "tbn_content": context["tbn_content"],
    })


@router.post("/projects/{gt_filename}/bsniffer/action")
def bsniffer_action(
    gt_filename: str,
    action: str = Form(...),
    session_id: str = Form(...),
    manual_combination: Optional[str] = Form(None),
):
    """Apply a button press; redirect to the next gene when this one is done."""
    project_name = project_name_from_gt_filename(gt_filename)
    try:
        outcome = bsniffer_service.apply_action(project_name, session_id, action, manual_combination)
    except KeyError:
        raise http_error(KeyError("Unknown BSniffer session"))
    except ValueError as exc:
        raise http_error(exc)
    except Exception as exc:
        raise http_error(
            exc, project_name=project_name, context="bsniffer.action",
            details={"session_id": session_id, "action": action},
            prefix="BSniffer action execution error: ",
        )

    if outcome.finished_gene:
        return JSONResponse({"redirect": _load_url(gt_filename, f"{outcome.verb} {outcome.finished_gene}.")})
    return JSONResponse({"status": "ok"})


@router.post("/projects/{gt_filename}/bsniffer/close")
def bsniffer_close(gt_filename: str, session_id: str = Form(...)):
    """Close the session and go home."""
    project_name_from_gt_filename(gt_filename)
    stop_bsniffer_session(session_id)
    return _redirect("/")
