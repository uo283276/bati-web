from fastapi import APIRouter, HTTPException, Query
import os
from typing import List, Dict, Any

from ..settings import get_settings
from ..services.workspace_service import (
    normalize_path,
    to_container_accessible_path,
    to_user_visible_path,
)

router = APIRouter()

@router.get("/list")
def list_directory(path: str = Query(None, description="Path to browse")):
    settings = get_settings()
    
    # Default to the browsable root. In Docker Compose this is /Users by default.
    if not path:
        path = settings.workspace_dir

    path = to_container_accessible_path(path)
    
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Path does not exist")
    if not os.path.isdir(path):
        raise HTTPException(status_code=400, detail="Path is not a directory")
        
    items = []
    try:
        entries = os.listdir(path)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied to browse this directory")
        
    for entry in entries:
        # Hide hidden files
        if entry.startswith('.'):
            continue
            
        full_path = os.path.join(path, entry)
        visible_path = to_user_visible_path(full_path)
        is_dir = os.path.isdir(full_path)
        rel_path = normalize_path(full_path, is_dir=is_dir)
            
        items.append({
            "name": entry,
            "path": visible_path,
            "rel_path": rel_path,
            "is_dir": is_dir
        })
        
    # Sort: directories first, then alphabetically
    items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
    
    parent_dir = os.path.dirname(path)
    visible_path = to_user_visible_path(path)
    visible_parent = to_user_visible_path(parent_dir) if parent_dir != path else None
    
    # Calculate if the path is inside the workspace for relative determination (informational)
    try:
        rel_to_workspace = os.path.relpath(path, settings.workspace_dir)
        is_in_workspace = not rel_to_workspace.startswith("..")
    except ValueError:
        is_in_workspace = False
        
    current_rel_path = normalize_path(path, is_dir=True)
        
    return {
        "current_path": visible_path,
        "current_rel_path": current_rel_path,
        "parent_path": visible_parent,
        "items": items,
        "is_in_workspace": is_in_workspace
    }
