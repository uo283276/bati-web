"""
Host mount table.

Purpose
-------
Know which host folders are visible inside BATI Web, where they appear, and
how to hand them to the Docker daemon again when creating BATI tool containers.

Why this file exists
--------------------
When BATI Web runs in Docker it talks to the *host* Docker daemon through the
mounted socket. Bind sources for BATI tool containers must therefore be paths
the daemon understands, not paths inside the bati-web container. A path has
three spellings:

- display path: the host path the user sees and types (``C:\\Users\\ana\\x``,
  ``/Users/ana/x``), also stored in project metadata;
- container path: the same folder inside bati-web (``/data/1/x``);
- bind source: what the Docker daemon needs for ``--mount source=...``.

Each mounted folder is one ``HostMount`` row and every translation is a
longest-prefix lookup in this table. Rows come from:

1. ``DATA_1..DATA_n`` (the user's data folders, mounted at ``/data/<n>``);
2. the legacy single-folder variables ``HOST_MOUNT_DIR``/``HOST_ROOT_DIR`` and
   ``PROJECTS_DIR``/``PROJECTS_HOST_DIR``;
3. ``docker inspect`` of this very container, which gives the daemon's own
   spelling of every bind source (the reliable value on Windows) and covers
   named volumes and folders added to the compose file by hand.

Outside Docker the table is empty and every translation is the identity.
"""

from __future__ import annotations

import json
import logging
import ntpath
import os
import posixpath
import re
import socket
import subprocess
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Optional

from ..settings import get_settings

logger = logging.getLogger(__name__)

WINDOWS_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]|^\\\\")
# Docker Desktop on Windows reports bind sources from Windows drives like this.
DOCKER_DESKTOP_DRIVE_RE = re.compile(r"^/run/desktop/mnt/host/([A-Za-z])(?:/(.*))?$")
DOCKER_SOCKET = "/var/run/docker.sock"


def is_windows_path(path: str) -> bool:
    """True for ``C:\\...``-style and UNC paths."""
    return bool(WINDOWS_PATH_RE.match(path or ""))


def running_in_docker() -> bool:
    """True when BATI Web itself runs inside a Docker container."""
    return os.path.exists("/.dockerenv")


@dataclass(frozen=True)
class HostMount:
    """One shared folder: where it is here, how the user sees it, and its bind source."""
    container_path: str
    display_path: str
    bind_source: str
    volume_name: Optional[str] = None  # set for Docker named volumes

    @property
    def is_volume(self) -> bool:
        return self.volume_name is not None


def _norm_any(path: str) -> str:
    if is_windows_path(path):
        return ntpath.normpath(path)
    return posixpath.normpath(path) if path.startswith("/") else os.path.abspath(path)


def _rel_inside(path: str, root: str) -> Optional[str]:
    """Return ``path`` relative to ``root`` ('.' for the root), or None if outside."""
    if not path or not root:
        return None
    windows = is_windows_path(path) or is_windows_path(root)
    if windows and not (is_windows_path(path) and is_windows_path(root)):
        return None
    mod = ntpath if windows else posixpath
    try:
        rel = mod.relpath(mod.normpath(path), mod.normpath(root))
    except ValueError:  # different Windows drives
        return None
    if rel == "." or not (rel == ".." or rel.startswith(".." + mod.sep)):
        return rel
    return None


def _join(root: str, rel: str) -> str:
    if rel in ("", "."):
        return root
    if is_windows_path(root):
        return ntpath.normpath(ntpath.join(root, rel.replace("/", "\\")))
    return posixpath.normpath(posixpath.join(root, rel.replace("\\", "/")))


def display_path_for_source(source: str) -> str:
    """Turn a daemon-side bind source into the path a user recognises."""
    match = DOCKER_DESKTOP_DRIVE_RE.match(source or "")
    if match:
        drive, rest = match.group(1).upper(), match.group(2) or ""
        return ntpath.normpath(f"{drive}:\\{rest.replace('/', chr(92))}")
    return source


# ── docker inspect of this container ─────────────────────────────────────────

def _self_container_ref() -> str:
    return os.getenv("BATI_SELF_CONTAINER") or socket.gethostname()


@lru_cache(maxsize=1)
def _inspect_self_mounts() -> tuple[dict, ...]:
    """Mounts of the bati-web container as reported by the Docker daemon."""
    if not running_in_docker():
        return ()
    try:
        proc = subprocess.run(
            ["docker", "inspect", "--format", "{{json .Mounts}}", _self_container_ref()],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            logger.warning("Could not inspect the BATI Web container: %s", proc.stderr.strip())
            return ()
        mounts = json.loads(proc.stdout or "[]") or []
        return tuple(m for m in mounts if isinstance(m, dict))
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        logger.warning("Could not inspect the BATI Web container: %s", exc)
        return ()


# ── mount table ──────────────────────────────────────────────────────────────

def get_host_mounts() -> list[HostMount]:
    """Return the mount table, most specific container path first."""
    settings = get_settings()
    rows: dict[str, HostMount] = {}

    for container_path, host_path in settings.data_roots:
        rows[container_path] = HostMount(container_path, host_path, host_path)

    if settings.host_mount_dir:
        container_path = posixpath.normpath(settings.host_mount_dir)
        rows.setdefault(
            container_path,
            HostMount(container_path, settings.host_root_dir, settings.host_root_dir),
        )

    if settings.projects_host_dir:
        container_path = posixpath.normpath(settings.projects_dir)
        rows.setdefault(
            container_path,
            HostMount(container_path, settings.projects_host_dir, settings.projects_host_dir),
        )

    projects_container = posixpath.normpath(settings.projects_dir)
    for mount in _inspect_self_mounts():
        destination = mount.get("Destination") or ""
        source = mount.get("Source") or ""
        kind = mount.get("Type")
        if not destination or destination == DOCKER_SOCKET:
            continue
        destination = posixpath.normpath(destination)
        existing = rows.get(destination)

        if kind == "volume":
            # Unused DATA_n slots are mounted as empty named volumes: ignore
            # them. The projects folder may be a named volume on purpose.
            if destination != projects_container:
                continue
            rows[destination] = HostMount(
                destination, destination, mount.get("Name") or source, volume_name=mount.get("Name") or source
            )
        elif kind == "bind" and source:
            if existing:
                # The daemon's own spelling is the one it accepts back.
                rows[destination] = replace(existing, bind_source=source)
            else:
                rows[destination] = HostMount(destination, display_path_for_source(source), source)

    return sorted(rows.values(), key=lambda m: len(m.container_path), reverse=True)


def find_by_container_path(path: str) -> tuple[Optional[HostMount], str]:
    """Mount containing a path seen by this process, and the path relative to it."""
    if not path or is_windows_path(path):
        return None, ""
    path_abs = _norm_any(path)
    for mount in get_host_mounts():
        rel = _rel_inside(path_abs, mount.container_path)
        if rel is not None:
            return mount, rel
    return None, ""


def find_by_display_path(path: str) -> tuple[Optional[HostMount], str]:
    """Mount containing a host path, and the path relative to it."""
    if not path:
        return None, ""
    path_norm = _norm_any(path)
    candidates = sorted(
        (m for m in get_host_mounts() if not m.is_volume),
        key=lambda m: len(m.display_path),
        reverse=True,
    )
    for mount in candidates:
        rel = _rel_inside(path_norm, mount.display_path)
        if rel is not None:
            return mount, rel
    return None, ""


def browse_roots() -> list[HostMount]:
    """Folders the file browser may show: every user data mount."""
    projects_container = posixpath.normpath(get_settings().projects_dir)
    return [
        m
        for m in sorted(get_host_mounts(), key=lambda m: m.container_path)
        if not m.is_volume and m.container_path != projects_container
    ]


def join_path(root: str, rel: str) -> str:
    """Join a relative path onto a POSIX or Windows root."""
    return _join(root, rel)
