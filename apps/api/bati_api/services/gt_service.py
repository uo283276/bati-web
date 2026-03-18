import os
from ..settings import get_settings


def read_gt(project_name: str) -> dict[str, str]:
    settings = get_settings()

    gt_path = os.path.join(
        settings.workspace_dir,
        "projects",
        f"{project_name}.gt"
    )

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


def _resolve_from_workspace(path_value: str) -> str:
    settings = get_settings()

    if os.path.isabs(path_value):
        return os.path.normpath(path_value)

    return os.path.normpath(os.path.join(settings.workspace_dir, path_value))


def get_tbn_dir(project_name: str) -> str:
    gt = read_gt(project_name)
    return _resolve_from_workspace(gt["tbnpath"])


def get_prots_dir(project_name: str) -> str:
    gt = read_gt(project_name)
    return _resolve_from_workspace(gt["ppath"])


def get_db_path(project_name: str) -> str:
    gt = read_gt(project_name)
    return _resolve_from_workspace(gt["dbpath"])


def get_basepath_dir(project_name: str) -> str:
    gt = read_gt(project_name)
    return _resolve_from_workspace(gt["basepath"])