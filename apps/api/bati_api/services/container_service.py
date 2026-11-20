"""
Persistent BATI container management.

Purpose
-------
Manage long-lived BATI containers for user workspaces.
All BATI tools run inside containers via `docker exec`.

With per-project workspace roots, containers are now organized per workspace_root.
Each workspace_root can have multiple projects; they share a container.
External folders are mounted on-demand based on project metadata.
"""

from __future__ import annotations

import os
import subprocess
import hashlib
import json
import re
from functools import lru_cache
from typing import Optional

from ..settings import get_settings
from .workspace_service import (
    ensure_workspace_structure,
    get_workspace_paths,
    to_container_accessible_path,
    bind_mount_spec,
)


BATI_WORKDIR = "/home/test/workspace"

# Bump this whenever the way BATI containers are set up changes (mounts,
# scripts copied into them, ...). Containers created with another revision are
# recreated, so long-lived containers never keep stale patched scripts.
#   2: stop overriding the image's bsniffer and summary.pl
BATI_CONTAINER_REVISION = "2"
REVISION_LABEL = "bati-web.revision"
MOUNTS_LABEL = "bati-web.mounts"
USER_LABEL = "bati-web.user"
_USER_RE = re.compile(r"^\d+(:\d+)?$")


def get_bati_container_name(
    workspace_root: Optional[str] = None,
    external_mounts: Optional[dict[str, str]] = None,
) -> str:
    """
    Generate a container name from the workspace root and its external mounts.

    Two projects that share a workspace root but mount different external
    folders need different containers; otherwise each one would keep
    recreating the other's container (and killing its interactive sessions).
    If workspace_root is None, uses the global WORKSPACE_DIR.
    """
    if workspace_root is None:
        workspace = os.path.abspath(get_settings().workspace_dir)
    else:
        workspace = to_container_accessible_path(workspace_root)

    key = workspace
    for mount_key, external_path in sorted((external_mounts or {}).items()):
        key += f"\0{mount_key}={external_path}"

    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
    return f"bati-web-session-{digest}"


def _run_docker_cmd(args: list[str], *, timeout_s: int = 30) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["docker", *args],
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"Docker command timed out after {timeout_s}s: docker {' '.join(args)}") from e


def ensure_docker_available() -> None:
    p = _run_docker_cmd(["info"], timeout_s=15)
    if p.returncode != 0:
        stderr = p.stderr.strip() or p.stdout.strip() or "unknown Docker error"
        raise RuntimeError(f"Docker is not available: {stderr}")


def get_bati_container_status(
    workspace_root: Optional[str] = None,
    external_mounts: Optional[dict[str, str]] = None,
) -> dict[str, object]:
    name = get_bati_container_name(workspace_root, external_mounts)
    return {
        "name": name,
        "exists": _container_exists(name),
        "running": _container_running(name),
    }


def _container_exists(name: str) -> bool:
    p = _run_docker_cmd(["ps", "-a", "--filter", f"name=^{name}$", "--format", "{{.Names}}"])
    names = [line.strip() for line in p.stdout.splitlines() if line.strip()]
    return name in names


def _container_running(name: str) -> bool:
    p = _run_docker_cmd(["ps", "--filter", f"name=^{name}$", "--format", "{{.Names}}"])
    names = [line.strip() for line in p.stdout.splitlines() if line.strip()]
    return name in names


def _inspect_container(name: str) -> Optional[dict[str, object]]:
    p = _run_docker_cmd(["inspect", name])
    if p.returncode != 0:
        return None

    try:
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        return None

    if not data:
        return None

    return data[0]


# ── user the BATI tools run as ───────────────────────────────────────────────
# The BATI image runs as root. On a plain Linux Docker daemon that makes every
# file the tools write (results, BLAST indexes, summaries) root-owned on the
# host. Docker Desktop (macOS, Windows, Linux) maps ownership to the host user
# by itself, so nothing is changed there.

@lru_cache(maxsize=1)
def _daemon_maps_file_ownership() -> bool:
    p = _run_docker_cmd(["info", "--format", "{{.OperatingSystem}}"])
    if p.returncode != 0:
        return True  # unknown daemon: keep the previous behaviour (root)
    return "docker desktop" in p.stdout.lower()


def get_bati_user(workspace_root: Optional[str] = None) -> Optional[str]:
    """Return ``uid:gid`` for ``docker exec --user``, or None to run as root."""
    value = get_settings().bati_user
    lowered = value.lower()
    if lowered in ("root", "0", "0:0", "off", "none"):
        return None
    if lowered != "auto":
        if not _USER_RE.match(value):
            raise RuntimeError(f"BATI_USER must be 'auto', 'root' or 'uid:gid', not {value!r}")
        return value

    if _daemon_maps_file_ownership():
        return None
    folder = (
        to_container_accessible_path(workspace_root)
        if workspace_root
        else ensure_workspace_structure().root
    )
    try:
        st = os.stat(folder)
    except OSError:
        return None
    if st.st_uid == 0:
        return None
    return f"{st.st_uid}:{st.st_gid}"


def bati_exec_user_args(workspace_root: Optional[str] = None) -> list[str]:
    """``docker exec`` arguments that run a BATI tool as the data owner."""
    user = get_bati_user(workspace_root)
    return ["--user", user] if user else []


def _container_matches_config(
    name: str,
    workspace_root: str,
    external_mounts: Optional[dict[str, str]] = None,
) -> bool:
    info = _inspect_container(name)
    if not info:
        return False

    config = info.get("Config") or {}
    if config.get("WorkingDir") != BATI_WORKDIR:
        return False
    if (config.get("Labels") or {}).get(REVISION_LABEL) != BATI_CONTAINER_REVISION:
        return False
    if config.get("Image") != get_settings().bati_image:
        return False

    try:
        expected = _expected_mounts(workspace_root, external_mounts)
        user = get_bati_user(workspace_root) or "root"
    except RuntimeError:
        return False
    if (config.get("Labels") or {}).get(USER_LABEL, "root") != user:
        return False

    # Compare a fingerprint of the mounts we asked for, not the sources Docker
    # reports back: Docker Desktop rewrites them inconsistently (for example
    # /host_mnt/... only for some mounts), which made every check fail and
    # recreated the container, killing open sessions.
    return (config.get("Labels") or {}).get(MOUNTS_LABEL) == _mounts_fingerprint(expected)


def _mounts_fingerprint(expected: dict[str, tuple[str, str]]) -> str:
    payload = json.dumps(sorted(expected.items()), separators=(",", ":"))
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def _expected_mounts(
    workspace_root: str,
    external_mounts: Optional[dict[str, str]] = None,
) -> dict[str, tuple[str, str]]:
    """Map each BATI container target path to its (mount type, source)."""
    # Avoid nested mounts under /home/test/workspace. Docker Desktop can apply
    # the parent workspace mount after child mounts, hiding projects/. Instead
    # mount sources elsewhere and build /home/test/workspace from symlinks
    # inside the container.
    expected = {
        "/home/test/project-workspace": bind_mount_spec(workspace_root),
        "/home/test/bati-projects": bind_mount_spec(get_workspace_paths().projects),
    }
    for mount_key, external_path in (external_mounts or {}).items():
        expected[_external_mount_destination(mount_key)] = bind_mount_spec(external_path)
    return expected


def _external_mount_destination(mount_key: str) -> str:
    normalized = str(mount_key).replace("\\", "/").strip("/")
    if normalized.startswith("projects/"):
        return f"/home/test/bati-projects/{normalized.removeprefix('projects/')}"
    if "/" in normalized:
        return f"/home/test/project-workspace/{normalized}"
    if not re.fullmatch(r"[0-9a-f]{8}", normalized):
        return f"/home/test/project-workspace/{normalized}"
    return f"/home/test/external/{normalized}"


def _mount_args(spec: tuple[str, str], target: str) -> list[str]:
    kind, source = spec
    return ["--mount", f"type={kind},source={source},target={target}"]


def ensure_bati_container(
    workspace_root: Optional[str] = None,
    external_mounts: Optional[dict[str, str]] = None,
) -> str:
    """
    Ensure BATI container exists and is running.
    
    Args:
        workspace_root: The workspace root to mount. If None, uses global WORKSPACE_DIR.
        external_mounts: Optional dict mapping UUID → absolute path for external folder mounts.
    
    Returns:
        Container name
    """
    settings = get_settings()

    # ── Docker Compose mode ───────────────────────────────────────────────────
    # When BATI_CONTAINER_NAME is set, the container is pre-started by Compose.
    # Skip all creation logic; just verify it is running and return the name.
    if settings.bati_container_name:
        name = settings.bati_container_name
        if not _container_running(name):
            raise RuntimeError(
                f"BATI container '{name}' is not running. "
                "Make sure the 'bati' service is up: docker compose up -d bati"
            )
        return name

    # ── Dynamic container management (local development) ─────────────────────
    name = get_bati_container_name(workspace_root, external_mounts)

    # Use provided workspace_root or global
    if workspace_root is None:
        paths = ensure_workspace_structure()
        ws_root = paths.root
    else:
        ws_root = to_container_accessible_path(workspace_root)
        os.makedirs(ws_root, exist_ok=True)

    if _container_exists(name) and not _container_matches_config(name, ws_root, external_mounts):
        remove_bati_container(workspace_root, external_mounts)

    # Fast path: container already running
    if _container_running(name):
        return name

    # Only check docker availability if we actually need to start/create
    ensure_docker_available()

    if _container_exists(name):
        p = _run_docker_cmd(["start", name])
        if p.returncode != 0:
            raise RuntimeError(f"Could not start BATI container: {p.stderr}")
        return name

    # Create container with volume mounts
    # The image's own WORKDIR is /home; set it explicitly so the container
    # matches _container_matches_config and is not recreated on every call.
    cmd = [
        "run", "-d", "--name", name, "-w", BATI_WORKDIR,
        "--label", f"{REVISION_LABEL}={BATI_CONTAINER_REVISION}",
    ]

    if settings.docker_platform:
        cmd.extend(["--platform", settings.docker_platform])

    cmd.extend([
        "--log-opt", "max-size=10m",
        "--log-opt", "max-file=3",
    ])
    
    user = get_bati_user(ws_root)
    cmd.extend(["--label", f"{USER_LABEL}={user or 'root'}"])
    # The tools write into their working directory (summary.txt,
    # blast_summary.html) and the projects folder; hand both to that user.
    chown = (
        f"chown {user} /home/test/workspace && chown -R {user} /home/test/bati-projects && "
        if user
        else ""
    )

    expected_mounts = _expected_mounts(ws_root, external_mounts)
    cmd.extend(["--label", f"{MOUNTS_LABEL}={_mounts_fingerprint(expected_mounts)}"])
    for target, spec in expected_mounts.items():
        cmd.extend(_mount_args(spec, target))

    # Set working directory and container image
    cmd.extend([
        settings.bati_image,
        "sh", "-lc",
        (
            "mkdir -p /home/test/workspace && "
            "find /home/test/workspace -mindepth 1 -maxdepth 1 -exec rm -rf {} + && "
            "for item in /home/test/project-workspace/* /home/test/project-workspace/.[!.]* /home/test/project-workspace/..?*; do "
            "  [ -e \"$item\" ] || continue; "
            "  ln -s \"$item\" \"/home/test/workspace/$(basename \"$item\")\"; "
            "done && "
            "ln -sfn /home/test/bati-projects /home/test/workspace/projects && "
            f"{chown}"
            "cd /home/test/workspace && tail -f /dev/null"
        ),
    ])

    p = _run_docker_cmd(cmd)
    if p.returncode != 0:
        raise RuntimeError(f"Could not create BATI container: {p.stderr}")
    
    return name


def stop_bati_container(
    workspace_root: Optional[str] = None,
    external_mounts: Optional[dict[str, str]] = None,
) -> None:
    name = get_bati_container_name(workspace_root, external_mounts)
    if not _container_exists(name):
        return
    p = _run_docker_cmd(["stop", name])
    if p.returncode != 0:
        raise RuntimeError(f"Could not stop BATI container: {p.stderr}")


def remove_bati_container(
    workspace_root: Optional[str] = None,
    external_mounts: Optional[dict[str, str]] = None,
) -> None:
    name = get_bati_container_name(workspace_root, external_mounts)
    if not _container_exists(name):
        return
    p = _run_docker_cmd(["rm", "-f", name])
    if p.returncode != 0:
        raise RuntimeError(f"Could not remove BATI container: {p.stderr}")
