"""
Project pages and endpoints: the new-project form (one or several genomes),
adding a genome to a multi-genome project, gene copy/rename, notes and the
summary.

Logic in ``services.project_service``, ``multigenome_service``,
``gene_service``, ``ensembl_import_service`` and ``summary_service``.
"""

from __future__ import annotations

import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.status import HTTP_303_SEE_OTHER

from ..services.ensembl_import_service import EnsemblRequest, download_gene_sequences
from ..services.gene_service import add_gene_copy, rename_project_gene
from ..services.multigenome_service import (
    GenomeInput,
    MultiGenomeCreateInput,
    add_genome,
    create_multigenome_project,
    get_group,
)
from ..services.project_service import (
    ProjectCreateInput,
    add_project_note,
    create_gt_project,
    delete_project_note,
    ensure_project_storage,
)
from ..services.summary_service import read_project_summary, run_project_summary
from ..services.run_service import log_project_error
from .common import http_error, templates

logger = logging.getLogger(__name__)
router = APIRouter()


def _back_to_form(message: str, form: dict[str, str], genomes: list[tuple[str, str]] = ()) -> RedirectResponse:
    """Return to the form with an error message and the user's input kept."""
    query = [("error", message), *form.items()]
    for label, path in genomes:
        query += [("genome_labels", label), ("genome_paths", path)]
    return RedirectResponse(url=f"/projects/new?{urlencode(query)}", status_code=HTTP_303_SEE_OTHER)


@router.get("/projects/new", response_class=HTMLResponse)
def new_project_form(request: Request):
    """New-project form; query parameters prefill it after an error."""
    ensure_project_storage()
    params = request.query_params
    genomes = list(zip(params.getlist("genome_labels"), params.getlist("genome_paths")))
    return templates.TemplateResponse(
        "new_project.html", {"request": request, "prefill": dict(params), "prefill_genomes": genomes}
    )


@router.post("/projects/new")
def create_project_route(
    project_name: str = Form(...),
    workspace_root: str = Form(...),
    aa_ext: str = Form(...),
    nt_ext: str = Form(...),
    sequence_mode: str = Form("upload"),
    # "single" genome: the folders and the genome are chosen by the user
    genome_mode: str = Form("single"),
    results_path: str = Form(""),
    tbn_path: str = Form(""),
    dbpath: str = Form(""),
    # "multi" genome: one label and FASTA file per genome; folders are derived
    genome_labels: list[str] = Form([]),
    genome_paths: list[str] = Form([]),
    # "upload" mode: existing sequence folders
    prots_path: str = Form(""),
    nucs_path: str = Form(""),
    # "ensembl" mode: sequences are downloaded first
    ensembl_species: str = Form(""),
    ensembl_genes: str = Form(""),
    ensembl_prots_path: str = Form(""),
    ensembl_nucs_path: str = Form(""),
):
    """Create a project with one or several genomes (downloading the sequences first in Ensembl mode)."""
    if not workspace_root.strip():
        raise http_error(ValueError("Workspace root is required and cannot be empty"))
    if workspace_root == "/":
        raise http_error(ValueError("Workspace root cannot be the system root directory (/)"))

    form = {
        "sequence_mode": sequence_mode, "genome_mode": genome_mode,
        "project_name": project_name, "workspace_root": workspace_root,
        "results_path": results_path, "tbn_path": tbn_path, "aa_ext": aa_ext, "nt_ext": nt_ext, "dbpath": dbpath,
        "ensembl_species": ensembl_species, "ensembl_genes": ensembl_genes,
        "ensembl_prots_path": ensembl_prots_path, "ensembl_nucs_path": ensembl_nucs_path,
    }
    # Rows left completely empty in the form are ignored.
    genomes = [(label.strip(), path.strip()) for label, path in zip(genome_labels, genome_paths)
               if label.strip() or path.strip()]

    if sequence_mode == "ensembl":
        try:
            problems = download_gene_sequences(EnsemblRequest(
                species=ensembl_species, genes=ensembl_genes, prots_path=ensembl_prots_path,
                nucs_path=ensembl_nucs_path, aa_ext=aa_ext, nt_ext=nt_ext,
            ))
        except ValueError as exc:
            raise http_error(exc)
        if problems:
            return _back_to_form(" | ".join(problems), form, genomes)
        prots_path, nucs_path = ensembl_prots_path, ensembl_nucs_path

    if genome_mode == "multi":
        try:
            create_multigenome_project(MultiGenomeCreateInput(
                project_name=project_name, workspace_root=workspace_root, prots_path=prots_path,
                nucs_path=nucs_path, aa_ext=aa_ext, nt_ext=nt_ext,
                genomes=tuple(GenomeInput(label, path) for label, path in genomes),
            ))
        except (ValueError, OSError) as exc:
            logger.info("Multi-genome project creation failed: %s", exc)
            return _back_to_form(str(exc), {**form, "prots_path": prots_path, "nucs_path": nucs_path}, genomes)
        return RedirectResponse(url="/", status_code=HTTP_303_SEE_OTHER)

    try:
        create_gt_project(ProjectCreateInput(
            project_name=project_name, workspace_root=workspace_root, results_path=results_path,
            tbn_path=tbn_path, prots_path=prots_path, aa_ext=aa_ext, nucs_path=nucs_path,
            nt_ext=nt_ext, dbpath=dbpath,
        ))
    except (ValueError, OSError) as exc:  # OSError covers FileExists/NotFound/Permission
        logger.info("Project creation failed: %s", exc)
        return _back_to_form(str(exc), {**form, "prots_path": prots_path, "nucs_path": nucs_path})

    return RedirectResponse(url="/", status_code=HTTP_303_SEE_OTHER)


@router.get("/groups/{group_name}/genomes/new", response_class=HTMLResponse)
def add_genome_form(request: Request, group_name: str, error: str = "", label: str = "", genome_path: str = ""):
    """Form to add a genome to a multi-genome project."""
    try:
        group = get_group(group_name)
    except Exception as exc:
        raise http_error(exc)
    return templates.TemplateResponse("add_genome.html", {
        "request": request, "group": group, "error": error, "label": label, "genome_path": genome_path,
    })


@router.post("/groups/{group_name}/genomes/new")
def add_genome_route(group_name: str, genome_labels: str = Form(...), genome_paths: str = Form(...)):
    """Add a genome: copy the query proteins and create its BATI project."""
    label, genome_path = genome_labels.strip(), genome_paths.strip()
    try:
        add_genome(group_name, GenomeInput(label, genome_path))
    except (ValueError, OSError) as exc:
        query = urlencode({"error": str(exc), "label": label, "genome_path": genome_path})
        return RedirectResponse(url=f"/groups/{group_name}/genomes/new?{query}", status_code=HTTP_303_SEE_OTHER)
    return RedirectResponse(url="/", status_code=HTTP_303_SEE_OTHER)


@router.post("/projects/{project_name}/genes/{gene_name}/copy")
def add_gene_copy_route(project_name: str, gene_name: str):
    """Duplicate a gene's inputs as ``<gene>_<n>`` (for a second copy in the genome)."""
    try:
        new_name = add_gene_copy(project_name, gene_name)
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="projects.add_gene_copy", details={"gene_name": gene_name})
    return {"status": "success", "message": f"Created copy: {new_name}", "new_name": new_name}


@router.post("/projects/{project_name}/genes/{gene_name}/rename")
def rename_gene_route(project_name: str, gene_name: str, new_gene_name: str = Form(...)):
    """Rename a gene in inputs, results and state."""
    try:
        result = rename_project_gene(project_name, gene_name, new_gene_name)
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="projects.rename_gene",
                         details={"gene_name": gene_name, "new_gene_name": new_gene_name})
    return {"status": "success", **result}


@router.post("/projects/{project_name}/notes")
def add_project_note_route(project_name: str, note_text: str = Form(...)):
    """Add a sticky note to the project card."""
    try:
        note = add_project_note(project_name, note_text)
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="projects.add_note")
    return {"status": "success", "note": note}


@router.delete("/projects/{project_name}/notes/{note_id}")
def delete_project_note_route(project_name: str, note_id: str):
    """Delete a sticky note."""
    try:
        delete_project_note(project_name, note_id)
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="projects.delete_note", details={"note_id": note_id})
    return {"status": "success"}


@router.post("/projects/{project_name}/summary")
def run_summary_route(project_name: str):
    """Run ``summary.pl`` for the project."""
    try:
        result = run_project_summary(project_name)
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="projects.summary")
    if result["status"] == "error":
        log_project_error(project_name, context="projects.summary",
                          message=result.get("message", "Summary generation failed."), details={"result": result})
        raise http_error(RuntimeError(result["message"]))
    return result


@router.get("/projects/{project_name}/summary/view", response_class=HTMLResponse)
def view_summary_page(request: Request, project_name: str):
    """Page that shows ``summary.txt``."""
    return templates.TemplateResponse("summary_view.html", {"request": request, "project_name": project_name})


@router.get("/projects/{project_name}/summary/result")
def get_summary_result(project_name: str):
    """Content of ``summary.txt``."""
    try:
        return {"status": "success", **read_project_summary(project_name)}
    except Exception as exc:
        raise http_error(exc, project_name=project_name, context="projects.summary_result")
