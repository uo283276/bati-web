from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.status import HTTP_303_SEE_OTHER

from ..services.project_service import (
    ProjectCreateInput,
    add_gene_copy,
    add_project_note,
    create_gt_project,
    delete_project_note,
    get_project_metadata,
    rename_project_gene,
    run_project_summary,
)
from ..services.gt_service import read_gt
from ..services.run_service import log_project_error
from ..services.workspace_service import (
    ensure_workspace_structure,
    resolve_path,
    to_container_accessible_path,
)

templates = Jinja2Templates(directory="templates")
router = APIRouter()


def _new_project_error_redirect(message: str, **prefill: str) -> RedirectResponse:
    import urllib.parse

    params = urllib.parse.urlencode({"error": message, **prefill})
    return RedirectResponse(url=f"/projects/new?{params}", status_code=HTTP_303_SEE_OTHER)


@router.get("/projects/new", response_class=HTMLResponse)
def new_project_form(request: Request):
    ensure_workspace_structure()
    # Pass any query params as prefill values (used when redirected back after an error)
    prefill = dict(request.query_params)
    return templates.TemplateResponse("new_project.html", {"request": request, "prefill": prefill})


@router.post("/projects/new")
def create_project_route(
    project_name: str = Form(...),
    workspace_root: str = Form(...),
    results_path: str = Form(...),
    tbn_path: str = Form(...),
    aa_ext: str = Form(...),
    nt_ext: str = Form(...),
    dbpath: str = Form(...),
    sequence_mode: str = Form("upload"),
    # Upload mode parameters
    prots_path: str = Form(""),
    nucs_path: str = Form(""),
    # Ensembl mode parameters
    ensembl_species: str = Form(""),
    ensembl_genes: str = Form(""),
    ensembl_prots_path: str = Form(""),
    ensembl_nucs_path: str = Form(""),
):
    import logging
    import os
    logger = logging.getLogger(__name__)
    
    logger.info(f"[CREATE-PROJECT] Received form data:")
    logger.info(f"  mode: {sequence_mode}")
    logger.info(f"  workspace_root: {repr(workspace_root)}")
    logger.info(f"  project_name: {repr(project_name)}")
    
    # Validate workspace_root before proceeding
    if not workspace_root or workspace_root.strip() == "":
        logger.error("[CREATE-PROJECT] workspace_root is empty!")
        raise HTTPException(status_code=400, detail="Workspace root is required and cannot be empty")
    
    if workspace_root == "/":
        logger.error("[CREATE-PROJECT] workspace_root is root directory - this is not allowed!")
        raise HTTPException(status_code=400, detail="Workspace root cannot be the system root directory (/)")
    
    # Handle Ensembl mode: download sequences before creating project
    warnings = []
    if sequence_mode == "ensembl":
        from ..services.ensembl_service import lookup_gene_symbol, get_canonical_transcript, download_protein_sequence, download_nucleotide_sequence, search_gene_suggestions
        
        if not ensembl_species or not ensembl_genes or not ensembl_prots_path:
            raise HTTPException(status_code=400, detail="Ensembl mode requires species, gene list, and output path")
        
        # Parse inputs
        species_list = [s.strip() for s in ensembl_species.split(',') if s.strip()]
        # Split gene input by double-newlines (blank lines)
        gene_blocks = [block.strip() for block in ensembl_genes.replace('\r\n', '\n').split('\n\n') if block.strip()]
        
        if len(species_list) != len(gene_blocks):
            warning_msg = f"Number of species ({len(species_list)}) does not match number of gene blocks ({len(gene_blocks)})"
            warnings.append(warning_msg)
            logger.warning(f"[CREATE-PROJECT] {warning_msg}")
            # If there's a mismatch, we'll try to process what we can by zipping them
        
        # The form carries user-visible (host) paths; write through the paths
        # this process can actually see (they differ when running in Docker).
        prots_dir_fs = to_container_accessible_path(ensembl_prots_path)
        nucs_dir_fs = to_container_accessible_path(ensembl_nucs_path) if ensembl_nucs_path else ""
        os.makedirs(prots_dir_fs, exist_ok=True)
        if nucs_dir_fs:
            os.makedirs(nucs_dir_fs, exist_ok=True)
            
        def get_species_prefix(species_name: str) -> str:
            sn = species_name.strip().lower()
            parts = sn.split('_')
            if len(parts) >= 2:
                return f"{parts[0][0]}{parts[1][:2]}"
            elif len(sn) >= 3:
                return sn[:3]
            return sn

        download_results = {}
        
        for current_species, gene_block in zip(species_list, gene_blocks):
            prefix = get_species_prefix(current_species)
            gene_list = [g.strip() for g in gene_block.split('\n') if g.strip()]
            
            logger.info(f"[CREATE-PROJECT] Downloading {len(gene_list)} genes from Ensembl ({current_species}, prefix: {prefix})")
            
            for gene_symbol in gene_list:
                prefixed_gene = f"{prefix}_{gene_symbol}"
                gene_result = {
                    "success": False,
                    "message": "",
                    "prot_file": None,
                    "nuc_file": None,
                }
                
                try:
                    # Look up gene ID
                    gene_id = lookup_gene_symbol(current_species, gene_symbol)
                    if not gene_id:
                        # Try to find suggestions (orthologs from human)
                        suggestions = search_gene_suggestions(current_species, gene_symbol)
                        if suggestions:
                            suggestion_str = ", ".join(suggestions)
                            msg = f"'{gene_symbol}' not found in {current_species}. Did you mean: {suggestion_str}?"
                        else:
                            msg = f"Gene symbol '{gene_symbol}' not found in {current_species}"
                        gene_result["message"] = msg
                        warnings.append(msg)
                        logger.warning(f"[CREATE-PROJECT] {msg}")
                        download_results[prefixed_gene] = gene_result
                        continue
                    
                    # Get canonical transcript
                    transcript_info = get_canonical_transcript(gene_id)
                    if not transcript_info:
                        gene_result["message"] = f"No canonical transcript found for {gene_symbol}"
                        warnings.append(gene_result["message"])
                        logger.warning(f"[CREATE-PROJECT] {gene_result['message']}")
                        download_results[prefixed_gene] = gene_result
                        continue
                    
                    transcript_id, translation_id = transcript_info
                    
                    # Download protein sequence
                    prot_seq = download_protein_sequence(translation_id, prefixed_gene)
                    if not prot_seq:
                        gene_result["message"] = f"Failed to download protein sequence for {gene_symbol}"
                        warnings.append(gene_result["message"])
                        logger.warning(f"[CREATE-PROJECT] {gene_result['message']}")
                        download_results[prefixed_gene] = gene_result
                        continue
                    
                    prot_file = os.path.join(prots_dir_fs, f"{prefixed_gene}.{aa_ext}")
                    with open(prot_file, "w") as f:
                        f.write(prot_seq)
                    gene_result["prot_file"] = prot_file
                    logger.info(f"[CREATE-PROJECT] Downloaded protein: {prot_file}")
                    
                    # Download nucleotide sequence if path provided
                    if ensembl_nucs_path:
                        nuc_seq = download_nucleotide_sequence(gene_id, prefixed_gene)
                        if nuc_seq:
                            nuc_file = os.path.join(nucs_dir_fs, f"{prefixed_gene}.{nt_ext}")
                            with open(nuc_file, "w") as f:
                                f.write(nuc_seq)
                            gene_result["nuc_file"] = nuc_file
                            logger.info(f"[CREATE-PROJECT] Downloaded nucleotide: {nuc_file}")
                        else:
                            logger.warning(f"[CREATE-PROJECT] Failed to download nucleotide for {gene_symbol}")
                    
                    gene_result["success"] = True
                    gene_result["message"] = "OK"
                    
                except Exception as e:
                    gene_result["message"] = f"Error processing {gene_symbol} ({current_species}): {str(e)}"
                    warnings.append(gene_result["message"])
                    logger.error(f"[CREATE-PROJECT] {gene_result['message']}")
                
                download_results[prefixed_gene] = gene_result
        
        # Use Ensembl paths for project creation
        prots_path = ensembl_prots_path
        nucs_path = ensembl_nucs_path
        
        logger.info(f"[CREATE-PROJECT] Download complete. Warnings: {len(warnings)}")
        
        # If any gene failed, abort project creation and redirect back with error
        if warnings:
            error_msg = " | ".join(warnings)
            return _new_project_error_redirect(
                error_msg,
                sequence_mode=sequence_mode,
                project_name=project_name,
                workspace_root=workspace_root,
                results_path=results_path,
                tbn_path=tbn_path,
                aa_ext=aa_ext,
                nt_ext=nt_ext,
                dbpath=dbpath,
                ensembl_species=ensembl_species,
                ensembl_genes=ensembl_genes,
                ensembl_prots_path=ensembl_prots_path,
                ensembl_nucs_path=ensembl_nucs_path,
            )

    try:
        create_gt_project(
            ProjectCreateInput(
                project_name=project_name,
                workspace_root=workspace_root,
                results_path=results_path,
                tbn_path=tbn_path,
                prots_path=prots_path,
                aa_ext=aa_ext,
                nucs_path=nucs_path,
                nt_ext=nt_ext,
                dbpath=dbpath,
            )
        )
        logger.info("[CREATE-PROJECT] Successfully created project")
    except (ValueError, FileExistsError, FileNotFoundError, PermissionError, OSError) as e:
        logger.error(f"[CREATE-PROJECT] Project creation failed: {e}")
        return _new_project_error_redirect(
            str(e),
            sequence_mode=sequence_mode,
            project_name=project_name,
            workspace_root=workspace_root,
            results_path=results_path,
            tbn_path=tbn_path,
            prots_path=prots_path,
            nucs_path=nucs_path,
            aa_ext=aa_ext,
            nt_ext=nt_ext,
            dbpath=dbpath,
            ensembl_species=ensembl_species,
            ensembl_genes=ensembl_genes,
            ensembl_prots_path=ensembl_prots_path,
            ensembl_nucs_path=ensembl_nucs_path,
        )

    return RedirectResponse(url="/", status_code=HTTP_303_SEE_OTHER)

@router.post("/projects/{project_name}/genes/{gene_name}/copy")
def add_gene_copy_route(project_name: str, gene_name: str):
    try:
        new_name = add_gene_copy(project_name, gene_name)
        return {"status": "success", "message": f"Created copy: {new_name}", "new_name": new_name}
    except Exception as e:
        import traceback
        import logging
        logging.getLogger(__name__).error(traceback.format_exc())
        log_project_error(
            project_name,
            context="projects.add_gene_copy",
            error=e,
            details={"gene_name": gene_name},
        )
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/projects/{project_name}/genes/{gene_name}/rename")
def rename_gene_route(project_name: str, gene_name: str, new_gene_name: str = Form(...)):
    try:
        result = rename_project_gene(project_name, gene_name, new_gene_name)
        return {"status": "success", **result}
    except (ValueError, FileNotFoundError, FileExistsError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        import traceback
        import logging
        logging.getLogger(__name__).error(traceback.format_exc())
        log_project_error(
            project_name,
            context="projects.rename_gene",
            error=e,
            details={"gene_name": gene_name, "new_gene_name": new_gene_name},
        )
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/projects/{project_name}/notes")
def add_project_note_route(project_name: str, note_text: str = Form(...)):
    try:
        note = add_project_note(project_name, note_text)
        return {"status": "success", "note": note}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        import traceback
        import logging
        logging.getLogger(__name__).error(traceback.format_exc())
        log_project_error(project_name, context="projects.add_note", error=e)
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/projects/{project_name}/notes/{note_id}")
def delete_project_note_route(project_name: str, note_id: str):
    try:
        delete_project_note(project_name, note_id)
        return {"status": "success"}
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        import traceback
        import logging
        logging.getLogger(__name__).error(traceback.format_exc())
        log_project_error(
            project_name,
            context="projects.delete_note",
            error=e,
            details={"note_id": note_id},
        )
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/projects/{project_name}/summary")
def run_summary_route(project_name: str):
    try:
        result = run_project_summary(project_name)
        if result["status"] == "error":
            log_project_error(
                project_name,
                context="projects.summary",
                message=result.get("message", "Summary generation failed."),
                details={"result": result},
            )
            raise HTTPException(status_code=500, detail=result["message"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        import logging
        logging.getLogger(__name__).error(traceback.format_exc())
        log_project_error(project_name, context="projects.summary", error=e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/projects/{project_name}/summary/view", response_class=HTMLResponse)
def view_summary_page(request: Request, project_name: str):
    return templates.TemplateResponse("summary_view.html", {"request": request, "project_name": project_name})


@router.get("/projects/{project_name}/summary/result")
def get_summary_result(project_name: str):
    import os

    try:
        metadata = get_project_metadata(project_name)
        workspace_root = metadata.get("workspace_root")
        gt = read_gt(project_name)
        results_path_rel = gt.get("basepath")
        
        if not results_path_rel:
             raise HTTPException(status_code=404, detail="Results path not found in project config")
             
        results_dir = resolve_path(results_path_rel, workspace_root=workspace_root)
        summary_path = os.path.join(results_dir, "summary.txt")
        
        if not os.path.exists(summary_path):
            raise HTTPException(status_code=404, detail="summary.txt not found")
            
        with open(summary_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
            
        return {"status": "success", "content": content, "path": summary_path}
    except HTTPException:
        raise
    except Exception as e:
        log_project_error(project_name, context="projects.summary_result", error=e)
        raise HTTPException(status_code=500, detail=str(e))
