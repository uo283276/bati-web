"""
Persistent BATI container management.

Purpose
-------
Manage a single long-lived BATI container for the mounted user workspace.
All BATI tools should run inside this container via `docker exec`.
"""

from __future__ import annotations

import os
import subprocess
import hashlib

from ..settings import get_settings
from .workspace_service import ensure_workspace_structure


def get_bati_container_name() -> str:
    workspace = os.path.abspath(get_settings().workspace_dir)
    digest = hashlib.sha1(workspace.encode("utf-8")).hexdigest()[:10]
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


def get_bati_container_status() -> dict[str, object]:
    name = get_bati_container_name()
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


def ensure_bati_container() -> str:
    settings = get_settings()
    ensure_docker_available()
    paths = ensure_workspace_structure()
    name = get_bati_container_name()

    if _container_running(name):
        return name

    if _container_exists(name):
        p = _run_docker_cmd(["start", name])
        if p.returncode != 0:
            raise RuntimeError(f"Could not start BATI container: {p.stderr}")
        return name

    cmd = ["run", "-d", "--name", name]

    if settings.docker_platform:
        cmd.extend(["--platform", settings.docker_platform])

    cmd.extend([
        "--log-opt", "max-size=10m",
        "--log-opt", "max-file=3",
        "-v", f"{paths.root}:/home/test",
        "-w", "/home/test",
        settings.bati_image,
        "tail", "-f", "/dev/null",
    ])

    p = _run_docker_cmd(cmd)
    if p.returncode != 0:
        raise RuntimeError(f"Could not create BATI container: {p.stderr}")

    return name


def stop_bati_container() -> None:
    name = get_bati_container_name()
    if not _container_exists(name):
        return
    p = _run_docker_cmd(["stop", name])
    if p.returncode != 0:
        raise RuntimeError(f"Could not stop BATI container: {p.stderr}")


def remove_bati_container() -> None:
    name = get_bati_container_name()
    if not _container_exists(name):
        return
    p = _run_docker_cmd(["rm", "-f", name])
    if p.returncode != 0:
        raise RuntimeError(f"Could not remove BATI container: {p.stderr}")