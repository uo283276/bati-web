from __future__ import annotations

import os
import re
from typing import Optional

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from ..services.bati_runner import (
    get_bsniffer_session,
    refresh_bsniffer_session_output,
    send_bsniffer_action,
    start_bsniffer_session,
    stop_bsniffer_session,
)
from ..services.gt_service import read_gt
from ..services.project_service import get_project_metadata
from ..services.project_state_service import (
    annotate_tbn_used_hits,
    get_all_bsniffer_genes,
    mark_gene_no_hits,
    mark_gene_skipped,
    record_bsniffer_acceptance,
)
from ..services.run_service import log_project_error
from ..services.workspace_service import resolve_path
from ..settings import get_settings

templates = Jinja2Templates(directory="templates")
router = APIRouter()


def _project_name_from_gt_filename(gt_filename: str) -> str:
    if not gt_filename.endswith(".gt") or "/" in gt_filename or "\\" in gt_filename:
        raise HTTPException(status_code=400, detail="Invalid project filename")
    return gt_filename[:-3]


def _read_text_file(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _parse_bsniffer_stdout(stdout: str) -> dict[str, str | int | list[int] | None]:
    gene_match = re.findall(r"\n([^\n]+)\nContig:", stdout)
    contig_match = re.findall(r"Contig:\s*([^\n]+)", stdout)
    combination_match = re.findall(r"Combination:\s*(\d+)", stdout)
    score_match = re.findall(r"Raw score:\s*([^\n]+)", stdout)
    combo_hits_match = re.findall(r"Raw score:\s*[^\n]+\n([0-9,\s]+)", stdout)

    combination_hits: list[int] | None = None
    if combo_hits_match:
        raw_hits = combo_hits_match[-1].strip()
        if raw_hits:
            combination_hits = [int(x.strip()) for x in raw_hits.split(",") if x.strip().isdigit()]
        else:
            combination_hits = []

    if not gene_match:
        return {
            "gene": None,
            "gene_label": None,
            "contig": None,
            "combination": None,
            "raw_score": None,
            "combination_hits": None,
        }

    return {
        "gene": gene_match[-1].strip(),
        "gene_label": gene_match[-1].strip(),
        "contig": contig_match[-1].strip() if contig_match else None,
        "combination": int(combination_match[-1]) if combination_match else None,
        "raw_score": score_match[-1].strip() if score_match else None,
        "combination_hits": combination_hits,
    }


def _get_bsniffer_gene_tbn_path(project_name: str, gene_name: str) -> str:
    gt = read_gt(project_name)
    respath = gt.get("basepath")
    if not respath:
        raise HTTPException(status_code=400, detail="Project .gt does not define 'basepath'")

    try:
        project_metadata = get_project_metadata(project_name)
    except Exception as exc:
        log_project_error(project_name, context="bsniffer.gene_tbn_path_metadata", error=exc)
        project_metadata = {}

    workspace_root = project_metadata.get("workspace_root")
    if not isinstance(workspace_root, str) or not workspace_root:
        workspace_root = None

    tbn_dir = resolve_path(respath, workspace_root=workspace_root)
    return os.path.join(tbn_dir, gene_name, f"{gene_name}.tbn")


def _render_bsniffer_loading(request: Request, project_name: str, session_id: str, stdout: str) -> HTMLResponse:
    return templates.TemplateResponse(
        "bsniffer_loading.html",
        {
            "request": request,
            "project_name": project_name,
            "session_id": session_id,
            "stdout_preview": stdout[-4000:],
        },
    )


def _build_bsniffer_view_context(project_name: str, session_id: str, stdout: str) -> dict[str, object] | None:
    state = _parse_bsniffer_stdout(stdout)
    gene_name = state["gene"]

    if not isinstance(gene_name, str) or not gene_name:
        return None

    tbn_path = _get_bsniffer_gene_tbn_path(project_name, gene_name)
    if not os.path.exists(tbn_path):
        tbn_content = f"TBN file not found: {tbn_path}"
    else:
        tbn_content = _read_text_file(tbn_path)
        tbn_content = annotate_tbn_used_hits(project_name, gene_name, tbn_content)

    all_genes = get_all_bsniffer_genes(project_name)

    return {
        "project_name": project_name,
        "session_id": session_id,
        "gene_name": gene_name,
        "contig_name": state["contig"],
        "combination": state["combination"],
        "raw_score": state["raw_score"],
        "combination_hits": state["combination_hits"],
        "tbn_content": tbn_content,
        "all_genes": all_genes,
    }


def _get_first_pending_gene(project_name: str) -> str | None:
    """Get the name of the first pending gene, or None if all are processed."""
    all_genes = get_all_bsniffer_genes(project_name)
    for gene in all_genes:
        if gene["status"] == "pending":
            return gene["name"]
    return None


def _bsniffer_load_impl(gt_filename: str, msg: str | None = None):
    project_name = _project_name_from_gt_filename(gt_filename)

    # Find the first pending gene and load it directly
    first_pending = _get_first_pending_gene(project_name)
    if not first_pending:
        url = "/?msg=No+pending+genes+left."
        if msg:
            import urllib.parse
            url = f"/?msg={urllib.parse.quote(f'No pending genes left. {msg}')}"
        return RedirectResponse(
            status_code=303,
            url=url
        )

    try:
        project_metadata = get_project_metadata(project_name)
    except Exception as exc:
        log_project_error(project_name, context="bsniffer.load_metadata", error=exc)
        project_metadata = None

    try:
        session_id, _ = start_bsniffer_session(
            project_name, gt_filename, gene_name=first_pending, project_metadata=project_metadata
        )
    except ValueError as e:
        if str(e).startswith("NO_HITS_FOUND"):
            mark_gene_no_hits(project_name, first_pending)
            new_msg = f"No hits found for {first_pending}, automatically passed."
            comb_msg = f"{msg} {new_msg}" if msg else new_msg
            import urllib.parse
            # Auto-skip to the next pending gene by redirecting to this same endpoint
            return RedirectResponse(
                url=f"/projects/{gt_filename}/bsniffer-load?msg={urllib.parse.quote(comb_msg)}", status_code=303
            )
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        log_project_error(
            project_name,
            context="bsniffer.load",
            error=e,
            details={"gene": first_pending},
        )
        raise HTTPException(status_code=500, detail=f"BSniffer execution error: {e}")

    url_base = f"/projects/{project_name}/bsniffer/view?session_id={session_id}"
    if msg:
        import urllib.parse
        url_base += f"&msg={urllib.parse.quote(msg)}"

    return RedirectResponse(
        url=url_base,
        status_code=303,
    )


@router.get("/projects/{gt_filename}/bsniffer-load")
def bsniffer_load_get(gt_filename: str, msg: str | None = None):
    return _bsniffer_load_impl(gt_filename, msg=msg)


@router.post("/projects/{gt_filename}/bsniffer-load")
def bsniffer_load(gt_filename: str):
    return _bsniffer_load_impl(gt_filename)


@router.post("/projects/{gt_filename}/bsniffer-load-gene")
def bsniffer_load_gene(gt_filename: str, gene_name: str = Form(...)):
    """Start a fresh BSniffer session targeting a specific gene directly."""
    project_name = _project_name_from_gt_filename(gt_filename)

    try:
        project_metadata = get_project_metadata(project_name)
    except Exception as exc:
        log_project_error(project_name, context="bsniffer.load_gene_metadata", error=exc)
        project_metadata = None

    try:
        session_id, _ = start_bsniffer_session(project_name, gt_filename, gene_name=gene_name, project_metadata=project_metadata)
    except ValueError as e:
        if str(e).startswith("NO_HITS_FOUND"):
            mark_gene_no_hits(project_name, gene_name)
            return RedirectResponse(
                url=f"/projects/{gt_filename}/bsniffer-load?msg=No+hits+found+for+{gene_name},+automatically+passed.", status_code=303
            )
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        log_project_error(
            project_name,
            context="bsniffer.load_gene",
            error=e,
            details={"gene": gene_name},
        )
        raise HTTPException(status_code=500, detail=f"BSniffer execution error for gene '{gene_name}': {e}")

    return RedirectResponse(
        url=f"/projects/{project_name}/bsniffer/view?session_id={session_id}",
        status_code=303,
    )


@router.get("/projects/{project_name}/bsniffer/view", response_class=HTMLResponse)
def bsniffer_view(request: Request, project_name: str, session_id: str, msg: str | None = None):
    try:
        get_bsniffer_session(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown BSniffer session")

    try:
        refresh_bsniffer_session_output(session_id, timeout_s=1.0)
    except Exception as exc:
        log_project_error(
            project_name,
            context="bsniffer.view_refresh",
            error=exc,
            details={"session_id": session_id},
        )
        pass

    session = get_bsniffer_session(session_id)
    stdout = session.transcript
    context = _build_bsniffer_view_context(project_name, session_id, stdout)

    if context is None:
        return _render_bsniffer_loading(request, project_name, session_id, stdout)

    return templates.TemplateResponse(
        "bsniffer_view.html",
        {
            "request": request,
            **context,
        },
    )


@router.get("/projects/{project_name}/bsniffer/state")
def bsniffer_state(project_name: str, session_id: str):
    """Return the current BSniffer session state as JSON for AJAX updates."""
    try:
        get_bsniffer_session(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown BSniffer session")

    try:
        refresh_bsniffer_session_output(session_id, timeout_s=1.0)
    except Exception as exc:
        log_project_error(
            project_name,
            context="bsniffer.state_refresh",
            error=exc,
            details={"session_id": session_id},
        )
        pass

    session = get_bsniffer_session(session_id)
    stdout = session.transcript
    context = _build_bsniffer_view_context(project_name, session_id, stdout)

    if context is None:
        return JSONResponse({"status": "loading", "stdout_preview": stdout[-2000:]})

    return JSONResponse({
        "status": "ready",
        "gene_name": context["gene_name"],
        "contig_name": context["contig_name"],
        "combination": context["combination"],
        "raw_score": context["raw_score"],
        "combination_hits": (", ".join(map(str, context["combination_hits"]))
                             if context["combination_hits"] else "-"),
        "tbn_content": context["tbn_content"],
    })


@router.post("/projects/{gt_filename}/bsniffer/action")
def bsniffer_action(gt_filename: str, action: str = Form(...), session_id: str = Form(...), manual_combination: Optional[str] = Form(None)):
    project_name = _project_name_from_gt_filename(gt_filename)

    try:
        session = get_bsniffer_session(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown BSniffer session")

    state_before = _parse_bsniffer_stdout(session.transcript)
    gene_name_before = state_before["gene"]

    action_map = {
        "accept_combination": "1",
        "previous_combination": "2",
        "next_combination": "3",
        "previous_contig": "4",
        "next_contig": "5",
        "enter_manually": "6",
        "pass_gene": "pass_gene",
    }

    action_input = action_map.get(action)
    if action_input is None:
        raise HTTPException(status_code=400, detail=f"Unsupported BSniffer action: {action}")

    try:
        if action == "accept_combination":
            send_bsniffer_action(session_id, "1")
        elif action == "enter_manually":
            if not manual_combination:
                raise HTTPException(status_code=400, detail="manual_combination is required for enter_manually action")
            send_bsniffer_action(session_id, "6", manual_combination=manual_combination)
        else:
            send_bsniffer_action(session_id, action_input)

        if action in ("accept_combination", "enter_manually"):
            if not isinstance(gene_name_before, str) or not gene_name_before:
                raise HTTPException(status_code=500, detail="Could not determine accepted gene before BSniffer action")

            selected_combination = state_before["combination"]
            raw_score = state_before["raw_score"]
            contig_tbn = state_before["contig"]
            combination_hits = state_before["combination_hits"]

            # For enter_manually, parse the combination_hits from the raw string
            if action == "enter_manually" and manual_combination:
                import re
                parsed = [int(x) for x in re.split(r'\D+', manual_combination.strip()) if x.isdigit()]
                combination_hits = parsed if parsed else combination_hits

            record_bsniffer_acceptance(
                project_name,
                gene_name_before,
                selected_combination=selected_combination if isinstance(selected_combination, int) else None,
                combination_hits=combination_hits if isinstance(combination_hits, list) else None,
                raw_score=raw_score, # type: ignore
                contig_tbn=contig_tbn if isinstance(contig_tbn, str) else None,
            )

        elif action == "pass_gene":
            if not isinstance(gene_name_before, str) or not gene_name_before:
                raise HTTPException(status_code=500, detail="Could not determine skipped gene before BSniffer action")

            mark_gene_skipped(project_name, gene_name_before)
    except Exception as e:
        log_project_error(
            project_name,
            context="bsniffer.action",
            error=e,
            details={"session_id": session_id, "action": action},
        )
        raise HTTPException(status_code=500, detail=f"BSniffer action execution error: {e}")

    try:
        session_after = get_bsniffer_session(session_id)
        session_is_alive = session_after.process.isalive()
    except KeyError:
        session_is_alive = False

    if not session_is_alive:
        stop_bsniffer_session(session_id)
        import urllib.parse
        if action == "pass_gene" and isinstance(gene_name_before, str):
            msg = urllib.parse.quote(f"Skipped {gene_name_before}.")
            return JSONResponse({"redirect": f"/projects/{gt_filename}/bsniffer-load?msg={msg}"})
        if action in ("accept_combination", "enter_manually") and isinstance(gene_name_before, str):
            msg = urllib.parse.quote(f"Accepted {gene_name_before}.")
            return JSONResponse({"redirect": f"/projects/{gt_filename}/bsniffer-load?msg={msg}"})

    return JSONResponse({"status": "ok"})


@router.post("/projects/{gt_filename}/bsniffer/close")
def bsniffer_close(gt_filename: str, session_id: str = Form(...)):
    _project_name_from_gt_filename(gt_filename)
    stop_bsniffer_session(session_id)
    return RedirectResponse(url="/", status_code=303)
