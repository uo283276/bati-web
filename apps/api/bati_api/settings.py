"""
Application settings.

Purpose
-------
Read every configurable value from environment variables in one place:
folders (``WORKSPACE_DIR``, ``PROJECTS_DIR``, ``DATA_1..5``), the BATI image
and platform, the tools' user (``BATI_USER``) and timeouts. See the
"Configuration" table in README.md.

Why this file exists
--------------------
Without a single source of truth, modules start building their own paths,
image names or timeouts. ``get_settings()`` reads the environment on every
call, so tests can patch ``os.environ``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]
DEFAULT_WORKSPACE_DIR = BASE_DIR / "workspace"
DEFAULT_PROJECTS_DIR = DEFAULT_WORKSPACE_DIR / "projects"
WINDOWS_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]|^\\\\")


def _is_windows_path(path: str) -> bool:
    return bool(WINDOWS_PATH_RE.match(path or ""))


def _config_path(path: str, *, default: str | None = None) -> str:
    value = path or default or ""
    if _is_windows_path(value):
        return value
    return os.path.abspath(value)

@dataclass(frozen=True)
class Settings:
    """All configuration values (see the module docstring and README)."""
    workspace_dir: str
    projects_dir: str
    projects_host_dir: str | None
    host_mount_dir: str | None
    host_root_dir: str
    bati_image: str
    docker_platform: str | None
    default_run_timeout_s: int
    tbex_timeout_s: int
    # Host folders shared with BATI Web as DATA_1..DATA_n (Docker mode):
    # (path inside the bati-web container, host path as the user wrote it).
    data_roots: tuple[tuple[str, str], ...] = ()
    # User BATI tools run as: "auto" (owner of the workspace folder on a plain
    # Linux Docker daemon), "root", or an explicit "uid:gid".
    bati_user: str = "auto"


def get_settings() -> Settings:
    """Read the configuration from the environment (cheap; call it when needed)."""
    workspace_dir = os.path.abspath(os.getenv("WORKSPACE_DIR", str(DEFAULT_WORKSPACE_DIR)))
    projects_dir = os.path.abspath(os.getenv("PROJECTS_DIR", os.getenv("BATI_PROJECTS_DIR", str(DEFAULT_PROJECTS_DIR))))
    projects_host_dir = os.getenv("PROJECTS_HOST_DIR") or None
    if projects_host_dir:
        projects_host_dir = _config_path(projects_host_dir)
    host_mount_dir = os.getenv("HOST_MOUNT_DIR") or None
    if host_mount_dir:
        host_mount_dir = os.path.abspath(host_mount_dir)
    host_root_dir = _config_path(os.getenv("HOST_ROOT_DIR", "/"), default="/")
    bati_image = os.getenv("BATI_IMAGE", "mohingudino/bati:multiv3")
    docker_platform = os.getenv("DOCKER_PLATFORM", "")
    default_run_timeout_s = int(os.getenv("DEFAULT_RUN_TIMEOUT_S", "300"))
    tbex_timeout_s = int(os.getenv("TBEX_TIMEOUT_S", "120"))

    return Settings(
        workspace_dir=workspace_dir,
        projects_dir=projects_dir,
        projects_host_dir=projects_host_dir,
        host_mount_dir=host_mount_dir,
        host_root_dir=host_root_dir,
        bati_image=bati_image,
        docker_platform=docker_platform,
        default_run_timeout_s=default_run_timeout_s,
        tbex_timeout_s=tbex_timeout_s,
        data_roots=_data_roots(),
        bati_user=(os.getenv("BATI_USER") or "auto").strip(),
    )


DATA_ROOT_SLOTS = 5
DATA_MOUNT_BASE = "/data"


def _data_roots() -> tuple[tuple[str, str], ...]:
    """Read DATA_1..DATA_n; each one is mounted by Compose at /data/<n>."""
    roots = []
    for index in range(1, DATA_ROOT_SLOTS + 1):
        value = (os.getenv(f"DATA_{index}") or "").strip()
        if value:
            roots.append((f"{DATA_MOUNT_BASE}/{index}", value))
    return tuple(roots)
