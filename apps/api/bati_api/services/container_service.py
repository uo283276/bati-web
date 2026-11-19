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
import re
from typing import Optional

from ..settings import get_settings
from .workspace_service import (
    ensure_workspace_structure,
    get_workspace_paths,
    to_container_accessible_path,
    to_docker_host_path,
)


BATI_WORKDIR = "/home/test/workspace"

# Bump this whenever the way BATI containers are set up changes (mounts,
# scripts copied into them, ...). Containers created with another revision are
# recreated, so long-lived containers never keep stale patched scripts.
#   2: stop overriding the image's bsniffer and summary.pl
BATI_CONTAINER_REVISION = "2"
REVISION_LABEL = "bati-web.revision"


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
        import json
        data = json.loads(p.stdout)
    except json.JSONDecodeError:
        return None

    if not data:
        return None

    return data[0]


def _container_matches_config(
    name: str,
    workspace_root: str,
    external_mounts: Optional[dict[str, str]] = None,
) -> bool:
    info = _inspect_container(name)
    if not info:
        return False

    expected_workspace = to_container_accessible_path(workspace_root)
    expected_projects = os.path.abspath(get_workspace_paths().projects)
    expected_workdir = BATI_WORKDIR
    expected_project_workspace = "/home/test/project-workspace"
    expected_projects_dir = "/home/test/bati-projects"

    config = info.get("Config") or {}
    if config.get("WorkingDir") != expected_workdir:
        return False
    if (config.get("Labels") or {}).get(REVISION_LABEL) != BATI_CONTAINER_REVISION:
        return False
    if config.get("Image") != get_settings().bati_image:
        return False

    mounts = info.get("Mounts") or []
    mount_map = {
        mount.get("Destination"): mount.get("Source", "")
        for mount in mounts
        if mount.get("Destination") and mount.get("Source")
    }

    if mount_map.get(expected_project_workspace) != to_docker_host_path(expected_workspace):
        return False

    if mount_map.get(expected_projects_dir) != to_docker_host_path(expected_projects):
        return False

    for mount_key, external_path in (external_mounts or {}).items():
        expected_dest = _external_mount_destination(mount_key)
        if not expected_dest:
            expected_dest = to_docker_host_path(external_path)
        if mount_map.get(expected_dest) != to_docker_host_path(external_path):
            return False

    return True


def _external_mount_destination(mount_key: str) -> str:
    normalized = str(mount_key).replace("\\", "/").strip("/")
    if normalized.startswith("projects/"):
        return f"/home/test/bati-projects/{normalized.removeprefix('projects/')}"
    if "/" in normalized:
        return f"/home/test/project-workspace/{normalized}"
    if not re.fullmatch(r"[0-9a-f]{8}", normalized):
        return f"/home/test/project-workspace/{normalized}"
    return f"/home/test/external/{normalized}"


def _bind_mount_args(source: str, target: str) -> list[str]:
    return ["--mount", f"type=bind,source={source},target={target}"]


def _validate_host_bind_mapping(source_path: str, *, label: str) -> None:
    """
    Guard Docker-socket deployments from binding container-only paths.

    When BATI Web runs in Docker with /var/run/docker.sock mounted, child
    containers are created by the host Docker daemon. Bind sources therefore
    must be host paths, not paths that only exist inside the web container.
    """
    if not os.path.exists("/.dockerenv"):
        return

    source_abs = os.path.abspath(source_path)
    if source_abs.startswith(("/host-workspace", "/bati-projects")):
        raise RuntimeError(
            f"{label} is configured as {source_abs}, which is only visible inside "
            "the BATI Web container. Set HOST_ROOT_DIR/HOST_MOUNT_DIR and "
            "PROJECTS_HOST_DIR so BATI tool containers can access the matching "
            "folders on the Docker host."
        )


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
    
    projects_dir = get_workspace_paths().projects

    # Avoid nested bind mounts under /home/test/workspace. Docker Desktop can
    # apply the parent workspace mount after child mounts, hiding projects/.
    # Instead mount sources elsewhere and build /home/test/workspace from
    # symlinks inside the container.
    workspace_bind_source = to_docker_host_path(ws_root)
    projects_bind_source = to_docker_host_path(projects_dir)
    _validate_host_bind_mapping(workspace_bind_source, label="Workspace bind source")
    _validate_host_bind_mapping(projects_bind_source, label="Projects bind source")
    cmd.extend(_bind_mount_args(workspace_bind_source, "/home/test/project-workspace"))
    cmd.extend(_bind_mount_args(projects_bind_source, "/home/test/bati-projects"))
    
    # Mount external folders if provided
    if external_mounts:
        for mount_key, external_path in external_mounts.items():
            external_abs = to_docker_host_path(external_path)
            _validate_host_bind_mapping(external_abs, label=f"External bind source {mount_key}")
            destination = _external_mount_destination(mount_key)
            cmd.extend(_bind_mount_args(external_abs, destination))
    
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
