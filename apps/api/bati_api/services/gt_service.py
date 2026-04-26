import os
from .project_service import get_project_gt_path, get_project_metadata
from .workspace_service import resolve_path


def read_gt(project_name: str) -> dict[str, str]:
    """Read a BATI `.gt` file from its real workspace location."""
    gt_path = get_project_gt_path(project_name)

    if not os.path.exists(gt_path):
        raise FileNotFoundError(f"Project file not found: {gt_path}")

    data: dict[str, str] = {}

    with open(gt_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or "=" not in line:
                continue
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip()

    return data


def _get_workspace_root(project_name: str) -> str | None:
    try:
        metadata = get_project_metadata(project_name)
    except FileNotFoundError:
        return None

    workspace_root = metadata.get("workspace_root")
    if not isinstance(workspace_root, str) or not workspace_root:
        return None

    return workspace_root


def get_tbn_dir(project_name: str) -> str:
    gt = read_gt(project_name)
    return resolve_path(gt["tbnpath"], workspace_root=_get_workspace_root(project_name))


def get_prots_dir(project_name: str) -> str:
    gt = read_gt(project_name)
    return resolve_path(gt["ppath"], workspace_root=_get_workspace_root(project_name))


def get_db_path(project_name: str) -> str:
    gt = read_gt(project_name)
    return resolve_path(gt["dbpath"], workspace_root=_get_workspace_root(project_name))


def get_basepath_dir(project_name: str) -> str:
    gt = read_gt(project_name)
    return resolve_path(gt["basepath"], workspace_root=_get_workspace_root(project_name))
