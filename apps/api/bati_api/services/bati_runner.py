"""
BATI runner.

Purpose
-------
Execute BATI tools inside the configured Docker image using the fixed local
workspace mounted into the container.

Why this file exists
--------------------
The application must isolate Docker/BATI execution details from both the HTTP
layer and the project/run persistence logic.

Responsibilities
----------------
- build Docker commands for BATI execution
- run non-interactive shell commands inside the BATI container
- automate the minimal stdin interaction required for TBEX project loading
- automate the minimal stdin interaction required for BSniffer project loading

Non-responsibilities
--------------------
- it does not create project `.gt` files
- it does not decide workspace structure
- it does not own run metadata format
"""

from __future__ import annotations

import os
import shutil
import select
import subprocess
import time
import uuid
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, Sequence
import pexpect

from ..settings import BASE_DIR, get_settings
from .container_service import ensure_bati_container
from .run_service import RunInfo, create_run, finish_run, write_text
from .workspace_service import (
    get_workspace_paths,
    to_container_path,
    get_all_external_mounts,
)


@dataclass(frozen=True)
class RunResult:
    run_id: str
    step: str
    returncode: int
    stdout: str
    stderr: str
    run_dir: str


@dataclass
class BSnifferSession:
    session_id: str
    project_name: str
    gt_filename: str
    process: pexpect.spawn
    transcript: str = ""
    created_at: float = field(default_factory=time.time)
    last_activity_at: float = field(default_factory=time.time)

@dataclass
class GeneTunerSession:
    session_id: str
    project_name: str
    gt_filename: str
    gene: str
    process: pexpect.spawn
    last_json: str = ""
    created_at: float = field(default_factory=time.time)
    last_activity_at: float = field(default_factory=time.time)

@dataclass
class BgmixSession:
    session_id: str
    project_name: str
    gt_filename: str
    process: pexpect.spawn
    container_name: str
    transcript: str = ""
    created_at: float = field(default_factory=time.time)
    last_activity_at: float = field(default_factory=time.time)

_BSNIFFER_SESSIONS: dict[str, BSnifferSession] = {}
_GENETUNER_SESSIONS: dict[str, GeneTunerSession] = {}
_BGMIX_SESSIONS: dict[str, BgmixSession] = {}


def _extract_container_info(project_metadata: Optional[dict]) -> tuple[Optional[str], Optional[dict[str, str]]]:
    """
    Extract workspace_root and external_mounts from project metadata.
    
    Returns:
        (workspace_root, external_mounts) tuple. Both may be None.
    """
    if not project_metadata:
        return None, None
    
    workspace_root = project_metadata.get("workspace_root")
    external_links = project_metadata.get("external_links", {})
    
    return workspace_root, external_links or None


def _patched_genetuner_path() -> Path:
    return BASE_DIR / "apps" / "api" / "bati_api" / "bati_refactors" / "genetuner"


def _copy_executable_to_container(local_path: Path, container_name: str, destination: str) -> None:
    if not local_path.exists():
        return

    if not shutil.which("docker"):
        raise RuntimeError("Docker CLI is not available in PATH")

    subprocess.run(
        ["docker", "cp", str(local_path), f"{container_name}:{destination}"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["docker", "exec", container_name, "chmod", "+x", destination],
        check=True,
        capture_output=True,
        text=True,
    )


def _copy_patched_genetuner(container_name: str) -> None:
    _copy_executable_to_container(_patched_genetuner_path(), container_name, "/usr/local/bin/genetuner")


def _copy_patched_bsniffer(container_name: str) -> None:
    _copy_executable_to_container(_patched_bsniffer_path(), container_name, "/usr/local/bin/bsniffer")


def ensure_patched_genetuner(project_metadata: Optional[dict] = None) -> None:
    """Copy the locally patched genetuner script into the running BATI container."""
    workspace_root, external_mounts = _extract_container_info(project_metadata)
    container_name = ensure_bati_container(
        workspace_root=workspace_root,
        external_mounts=external_mounts,
    )
    _copy_patched_genetuner(container_name)


def _patched_bsniffer_path() -> Path:
    return BASE_DIR / "apps" / "api" / "bati_api" / "bati_refactors" / "bsniffer"


def ensure_patched_bsniffer(project_metadata: Optional[dict] = None) -> None:
    """Copy the locally patched bsniffer script into the running BATI container."""
    workspace_root, external_mounts = _extract_container_info(project_metadata)
    container_name = ensure_bati_container(
        workspace_root=workspace_root,
        external_mounts=external_mounts,
    )
    _copy_patched_bsniffer(container_name)


def _patched_summary_path() -> Path:
    return BASE_DIR / "apps" / "api" / "bati_api" / "bati_refactors" / "summary.pl"


def ensure_patched_summary(
    project_metadata: Optional[dict] = None,
    *,
    container_name: str | None = None,
) -> None:
    """Copy the locally patched summary.pl script into the running BATI container."""
    if container_name is None:
        workspace_root, external_mounts = _extract_container_info(project_metadata)
        container_name = ensure_bati_container(
            workspace_root=workspace_root,
            external_mounts=external_mounts,
        )
    local_path = _patched_summary_path()

    if not local_path.exists():
        raise FileNotFoundError(f"Local summary.pl patch not found: {local_path}")

    if not shutil.which("docker"):
        raise RuntimeError("Docker CLI is not available in PATH")

    destination = "/tmp/bati-summary.pl"
    subprocess.run(
        ["docker", "cp", str(local_path), f"{container_name}:{destination}"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["docker", "exec", container_name, "test", "-s", destination],
        check=True,
        capture_output=True,
        text=True,
    )


def _docker_exec_base_cmd(project_metadata: Optional[dict] = None) -> list[str]:
    workspace_root, external_mounts = _extract_container_info(project_metadata)
    container_name = ensure_bati_container(
        workspace_root=workspace_root,
        external_mounts=external_mounts,
    )
    return ["docker", "exec", "-i", "-w", "/home/test/workspace", container_name]

 

def _finalize_run(run: RunInfo, *, rc: int, stdout: str, stderr: str) -> RunResult:
    write_text(run.stdout_path, stdout)
    write_text(run.stderr_path, stderr)
    finish_run(run, status="DONE" if rc == 0 else "ERROR")

    return RunResult(
        run_id=run.run_id,
        step="",
        returncode=rc,
        stdout=stdout,
        stderr=stderr,
        run_dir=run.run_dir,
    )

def _docker_exec_interactive_cmd(project_metadata: Optional[dict] = None) -> list[str]:
    workspace_root, external_mounts = _extract_container_info(project_metadata)
    container_name = ensure_bati_container(
        workspace_root=workspace_root,
        external_mounts=external_mounts,
    )
    # Always request a TTY: pexpect gives the docker CLI a pseudo-terminal, and
    # BSniffer's Term::Screen UI prints nothing without one (also when BATI Web
    # itself runs inside Docker).
    return ["docker", "exec", "-it", "-w", "/home/test/workspace", container_name]


def _append_pexpect_output(session: BSnifferSession) -> None:
    before = session.process.before
    after = session.process.after

    before_text = before if isinstance(before, str) else ""
    after_text = after if isinstance(after, str) else ""

    session.transcript += before_text + after_text
    session.last_activity_at = time.time()


def refresh_bsniffer_session_output(session_id: str, timeout_s: float = 0.5) -> str:
    session = get_bsniffer_session(session_id)
    session.process.timeout = timeout_s
    try:
        session.process.expect([r"Please type option number", pexpect.TIMEOUT], timeout=timeout_s)
        _append_pexpect_output(session)
    except pexpect.TIMEOUT:
        pass
    except pexpect.EOF:
        _append_pexpect_output(session)

    return session.transcript


def cleanup_stale_bsniffer_sessions(max_idle_s: float = 1800.0) -> None:
    now = time.time()
    stale_ids: list[str] = []

    for session_id, session in list(_BSNIFFER_SESSIONS.items()):
        if not session.process.isalive():
            stale_ids.append(session_id)
            continue
        if now - session.last_activity_at > max_idle_s:
            stale_ids.append(session_id)

    for session_id in stale_ids:
        stop_bsniffer_session(session_id)

def cleanup_stale_genetuner_sessions(max_idle_s: float = 1800.0) -> None:
    now = time.time()
    stale_ids: list[str] = []

    for session_id, session in list(_GENETUNER_SESSIONS.items()):
        if not session.process.isalive():
            stale_ids.append(session_id)
            continue
        if now - session.last_activity_at > max_idle_s:
            stale_ids.append(session_id)

    for session_id in stale_ids:
        stop_genetuner_session(session_id)


def run_shell(
    project_name: str,
    step: str,
    shell_cmd: str,
    *,
    timeout_s: Optional[int] = None,
    project_metadata: Optional[dict] = None,
) -> RunResult:
    settings = get_settings()
    timeout = timeout_s or settings.default_run_timeout_s

    if "genetuner" in shell_cmd:
        ensure_patched_genetuner(project_metadata=project_metadata)

    run = create_run(
        project_name=project_name,
        step=step,
        image=settings.bati_image,
        command=f"sh -lc {shell_cmd}",
        timeout_s=timeout,
    )

    cmd = _docker_exec_base_cmd(project_metadata=project_metadata) + ["sh", "-lc", shell_cmd]

    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        stdout, stderr, rc = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        stdout, stderr, rc = "", f"Timed out after {timeout}s", 124

    result = _finalize_run(run, rc=rc, stdout=stdout, stderr=stderr)
    return RunResult(
        run_id=result.run_id,
        step=step,
        returncode=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
        run_dir=result.run_dir,
    )


def run_tbex_load(
    project_name: str,
    gt_filename: str,
    *,
    stdin_attempts: Optional[Sequence[str]] = None,
    project_metadata: Optional[dict] = None,
) -> RunResult:
    settings = get_settings()
    timeout = settings.tbex_timeout_s

    # TBEX expects just the bare project name when asked "which project to load"
    # (e.g. "test", not "projects/test.gt"). Wrong input causes it to spin
    # in a tight error-loop consuming all remaining stdin until timeout.
    base_name = project_name[:-3] if project_name.endswith(".gt") else project_name
    
    if stdin_attempts is None:
        stdin_attempts = (
            f"2\n{base_name}\n3\n",       # bare name — what TBEX actually expects
            f"2\n{base_name}.gt\n3\n",   # fallback with .gt extension
        )

    run = create_run(
        project_name=project_name,
        step="tbex_load",
        image=settings.bati_image,
        command="tbex",
        project_ref=f"{base_name}.gt",
        timeout_s=timeout,
    )

    cmd = _docker_exec_base_cmd(project_metadata=project_metadata) + ["tbex"]

    last_stdout, last_stderr, last_rc = "", "", 1

    for stdin_text in stdin_attempts:
        try:
            p = subprocess.run(
                cmd,
                input=stdin_text,
                text=True,
                capture_output=True,
                timeout=timeout,
            )
            last_stdout, last_stderr, last_rc = p.stdout, p.stderr, p.returncode
        except subprocess.TimeoutExpired:
            last_stdout, last_stderr, last_rc = "", f"TBEX timed out after {timeout}s", 124

        if last_rc == 0:
            break

    result = _finalize_run(run, rc=last_rc, stdout=last_stdout, stderr=last_stderr)
    return RunResult(
        run_id=result.run_id,
        step="tbex_load",
        returncode=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
        run_dir=result.run_dir,
    )



def start_bsniffer_session(
    project_name: str,
    gt_filename: str,
    gene_name: str | None = None,
    *,
    timeout_s: Optional[int] = None,
    project_metadata: Optional[dict] = None,
) -> tuple[str, str]:
    if "/" in gt_filename or "\\" in gt_filename or not gt_filename.endswith(".gt"):
        raise ValueError("Invalid project filename")

    cleanup_stale_bsniffer_sessions()

    settings = get_settings()
    timeout = timeout_s or settings.default_run_timeout_s

    # If a gene_name is given, use the CLI shortcut: bsniffer [project_file] [gene_name]
    # This jumps directly to that gene without the welcome screen.
    # Current BATI images expect the .gt filename here; older versions accepted the bare name.
    if gene_name:
        project_ref = gt_filename if gt_filename.endswith(".gt") else f"{gt_filename}.gt"
        cmd = _docker_exec_interactive_cmd(project_metadata=project_metadata) + ["bsniffer", project_ref, gene_name]
        _copy_patched_bsniffer(cmd[5])
        process = pexpect.spawn(cmd[0], cmd[1:], encoding="utf-8", timeout=timeout)

        session_id = str(uuid.uuid4())[:8]
        session = BSnifferSession(
            session_id=session_id,
            project_name=project_name,
            gt_filename=gt_filename,
            process=process,
        )
        _BSNIFFER_SESSIONS[session_id] = session
        session.last_activity_at = time.time()

        try:
            process.expect(r"Please type option number")
            _append_pexpect_output(session)
        except pexpect.EOF as e:
            _append_pexpect_output(session)
            if "No hits found" in session.transcript:
                raise ValueError(f"NO_HITS_FOUND:{gene_name}") from e
            raise RuntimeError(
                f"BSniffer process ended unexpectedly for gene '{gene_name}'.\n\n"
                f"Captured output:\n{session.transcript[-4000:]}"
            ) from e
        except pexpect.TIMEOUT as e:
            raise RuntimeError(
                f"BSniffer did not reach the interactive prompt for gene '{gene_name}'.\n\n"
                f"Captured output:\n{session.transcript[-4000:]}"
            ) from e
            
        try:
            # Automatically mark used hits when gene is explicitly loaded
            process.sendline("7")
            process.expect(r"Please type option number", timeout=timeout)
            _append_pexpect_output(session)
        except Exception:
            pass

        return session_id, session.transcript

    # Default path: launch bsniffer interactively and select the existing project
    # before returning the session.
    cmd = _docker_exec_interactive_cmd(project_metadata=project_metadata) + ["bsniffer"]
    _copy_patched_bsniffer(cmd[5])
    process = pexpect.spawn(cmd[0], cmd[1:], encoding="utf-8", timeout=timeout)

    session_id = str(uuid.uuid4())[:8]
    session = BSnifferSession(
        session_id=session_id,
        project_name=project_name,
        gt_filename=gt_filename,
        process=process,
    )
    _BSNIFFER_SESSIONS[session_id] = session
    session.last_activity_at = time.time()

    try:
        process.expect(r"Please, choose an option:")
        _append_pexpect_output(session)

        process.sendline("2")
        process.expect(r"Which project do you want to open\?")
        _append_pexpect_output(session)

        project_ref = gt_filename if gt_filename.endswith(".gt") else f"{gt_filename}.gt"
        process.sendline(project_ref)
        process.expect(r"Please type option number", timeout=timeout)
        _append_pexpect_output(session)
        
        # Automatically mark used hits when project is loaded (defaults to first gene)
        process.sendline("7")
        process.expect(r"Please type option number", timeout=timeout)
        _append_pexpect_output(session)
    except pexpect.TIMEOUT as e:
        raise RuntimeError(
            "BSniffer did not reach the interactive prompt.\n\n"
            f"Captured output:\n{session.transcript[-4000:]}"
        ) from e

    return session_id, session.transcript



def get_bsniffer_session(session_id: str) -> BSnifferSession:
    session = _BSNIFFER_SESSIONS.get(session_id)
    if session is None:
        raise KeyError(f"Unknown BSniffer session: {session_id}")
    return session

def run_mark_used_hits_standalone(project_name: str, gt_filename: str, gene_name: str, timeout_s: Optional[int] = 10) -> None:
    """
    Spawns a temporary BSniffer session just to run option '7' (Mark used hits) and exit.
    This guarantees that the .tbn file is fully updated with any freshly saved XML state
    without changing the Perl script or disrupting the active interactive session.
    """
    from .project_service import get_project_metadata
    try:
        project_metadata = get_project_metadata(project_name)
    except FileNotFoundError:
        return

    project_ref = gt_filename if gt_filename.endswith(".gt") else f"{gt_filename}.gt"
    cmd = _docker_exec_interactive_cmd(project_metadata=project_metadata) + ["bsniffer", project_ref, gene_name]
    _copy_patched_bsniffer(cmd[5])
    
    try:
        process = pexpect.spawn(cmd[0], cmd[1:], encoding="utf-8", timeout=timeout_s)
        process.expect(r"Please type option number")
        
        process.sendline("7")
        process.expect(r"Please type option number")
        
        process.sendline("9") # Quit
        process.close()
    except Exception as e:
        print(f"Failed to automatically mark used hits for {gene_name}: {e}")


def _mark_used_hits_in_active_bsniffer_session(session: BSnifferSession, timeout: int) -> None:
    try:
        session.process.sendline("7")
        session.process.expect(r"Please type option number", timeout=timeout)
        _append_pexpect_output(session)
    except Exception:
        # Marking used hits is an annotation aid. Keep the interactive session
        # usable even if the BATI script cannot refresh the marks.
        pass



def send_bsniffer_action(session_id: str, action_input: str, *, timeout_s: Optional[int] = None, manual_combination: Optional[str] = None) -> str:
    settings = get_settings()
    timeout = timeout_s or max(settings.default_run_timeout_s, 20)

    session = get_bsniffer_session(session_id)
    process = session.process
    process.timeout = timeout

    try:
        if action_input == "pass_gene":
            process.sendline("8")

            process.expect(
                [
                    r"Next sequence\?\s*\[y/n\]",
                    r"Next sequence\?\s*\(y/n\)",
                    r".*\?.*",
                    r".*\[y/n\].*",
                    r".*\(y/n\).*",
                    r".*yes/no.*",
                    r".*Y/N.*",
                ],
                timeout=timeout,
            )
            _append_pexpect_output(session)

            process.sendline("y")
            try:
                process.expect(r"Please type option number", timeout=timeout)
                _append_pexpect_output(session)
            except pexpect.EOF:
                # BSniffer exits instead of redrawing the menu after passing the
                # final available gene. That is a successful pass action, not a
                # crash, so preserve the transcript and let the route update state.
                _append_pexpect_output(session)
                return session.transcript

        elif action_input == "7":
            process.sendline("7")
            process.expect(r"Please type option number", timeout=timeout)
            _append_pexpect_output(session)

        elif action_input == "6":
            if not manual_combination:
                raise ValueError("manual_combination string is required for action_input '6'")
            process.sendline("6")
            process.expect(r"Enter combination", timeout=timeout)
            _append_pexpect_output(session)
            process.sendline(manual_combination)
            idx = process.expect(
                [
                    r"Next sequence\?\s*\[y/n\]",
                    r"Next sequence\?\s*\(y/n\)",
                    r"Please type option number",
                ],
                timeout=timeout,
            )
            _append_pexpect_output(session)
            if idx in (0, 1):
                process.sendline("y")
                try:
                    process.expect(r"Please type option number", timeout=timeout)
                    _append_pexpect_output(session)
                    _mark_used_hits_in_active_bsniffer_session(session, timeout)
                except pexpect.EOF:
                    _append_pexpect_output(session)
                    return session.transcript

        elif action_input == "1":
            process.sendline("1")

            idx = process.expect(
                [
                    r"Next sequence\?\s*\[y/n\]",
                    r"Next sequence\?\s*\(y/n\)",
                    r"Please type option number",
                ],
                timeout=timeout,
            )
            _append_pexpect_output(session)

            if idx in (0, 1):
                process.sendline("y")
                try:
                    process.expect(r"Please type option number", timeout=timeout)
                    _append_pexpect_output(session)
                    _mark_used_hits_in_active_bsniffer_session(session, timeout)
                except pexpect.EOF:
                    _append_pexpect_output(session)
                    return session.transcript

        else:
            process.sendline(action_input)
            process.expect(r"Please type option number", timeout=timeout)
            _append_pexpect_output(session)

    except pexpect.TIMEOUT as e:
        raise RuntimeError(
            "BSniffer action did not return to the interactive prompt.\n\n"
            f"Captured output:\n{session.transcript[-4000:]}"
        ) from e
    except pexpect.EOF as e:
        raise RuntimeError(
            "BSniffer process ended unexpectedly.\n\n"
            f"Captured output:\n{session.transcript[-4000:]}"
        ) from e

    return session.transcript


def stop_bsniffer_session(session_id: str) -> None:
    session = _BSNIFFER_SESSIONS.pop(session_id, None)
    if session is None:
        return

    try:
        if session.process.isalive():
            session.process.sendline("9")
    except Exception:
        pass

    try:
        session.process.close(force=True)
    except Exception:
        pass

def _extract_genetuner_json(raw_output: str) -> str:
    json_start = raw_output.find("{")
    sync_idx = raw_output.find("---WEBOUT_SYNC---")
    if json_start != -1:
        end_idx = sync_idx if sync_idx != -1 else len(raw_output)
        return raw_output[json_start:end_idx].strip()
    return ""

def start_genetuner_session(
    project_name: str,
    gt_filename: str,
    gene: str,
    *,
    timeout_s: Optional[int] = None,
    project_metadata: Optional[dict] = None,
) -> tuple[str, str]:
    settings = get_settings()
    timeout = timeout_s or max(settings.default_run_timeout_s, 20)

    cleanup_stale_genetuner_sessions()

    # GeneTuner CLI takes: genetuner [project_name] [gene] --webout
    # It resolves the .gt file from the projects/ folder internally.
    base_name = gt_filename[:-3] if gt_filename.endswith(".gt") else gt_filename
    cmd = _docker_exec_interactive_cmd(project_metadata=project_metadata) + ["genetuner", base_name, gene, "--webout"]
    _copy_patched_genetuner(cmd[5])
    process = pexpect.spawn(cmd[0], cmd[1:], encoding="utf-8", timeout=timeout)

    session_id = str(uuid.uuid4())[:8]
    session = GeneTunerSession(
        session_id=session_id,
        project_name=project_name,
        gt_filename=gt_filename,
        gene=gene,
        process=process,
    )
    _GENETUNER_SESSIONS[session_id] = session
    session.last_activity_at = time.time()

    try:
        process.expect([r"---WEBOUT_SYNC---", pexpect.EOF], timeout=timeout)
        raw_output = process.before if isinstance(process.before, str) else ""
        session.last_json = _extract_genetuner_json(raw_output)
    except pexpect.TIMEOUT as e:
        raw_output = process.before if isinstance(process.before, str) else ""
        raise RuntimeError(
            "GeneTuner did not output initial JSON successfully.\n\n"
            f"Captured output:\n{raw_output[-4000:]}"
        ) from e

    return session_id, session.last_json

def get_genetuner_session(session_id: str) -> GeneTunerSession:
    session = _GENETUNER_SESSIONS.get(session_id)
    if session is None:
        raise KeyError(f"Unknown GeneTuner session: {session_id}")
    return session

def send_genetuner_action(session_id: str, action_input: str, *, timeout_s: Optional[int] = None) -> str:
    settings = get_settings()
    timeout = timeout_s or max(settings.default_run_timeout_s, 20)

    session = get_genetuner_session(session_id)
    process = session.process
    process.timeout = timeout

    try:
        process.sendline(action_input)
        
        if action_input == "q":
            process.expect(pexpect.EOF, timeout=timeout)
            session.last_json = '{"status": "closed"}'
        else:
            process.expect([r"---WEBOUT_SYNC---", pexpect.EOF], timeout=timeout)
            raw_output = process.before if isinstance(process.before, str) else ""
            extracted = _extract_genetuner_json(raw_output)
            if extracted:
                session.last_json = extracted
            
        session.last_activity_at = time.time()
    except pexpect.TIMEOUT as e:
        raw_output = process.before if isinstance(process.before, str) else ""
        raise RuntimeError(
            f"GeneTuner action '{action_input}' timed out.\n\n"
            f"Captured output:\n{raw_output[-4000:]}"
        ) from e

    return session.last_json

def stop_genetuner_session(session_id: str) -> None:
    session = _GENETUNER_SESSIONS.pop(session_id, None)
    if session is None:
        return

    try:
        if session.process.isalive():
            session.process.sendline("q")
    except Exception:
        pass

    try:
        session.process.close(force=True)
    except Exception:
        pass


def _append_bgmix_output(session: BgmixSession) -> None:
    """Append pexpect output to BGmix session transcript."""
    before = session.process.before
    after = session.process.after

    before_text = before if isinstance(before, str) else ""
    after_text = after if isinstance(after, str) else ""

    session.transcript += before_text + after_text
    session.last_activity_at = time.time()


def start_bgmix_session(
    project_name: str,
    gt_filename: str,
    *,
    timeout_s: Optional[int] = None,
    project_metadata: Optional[dict] = None,
) -> tuple[str, str]:
    """
    Start a BGmix session that loads an existing project.
    
    Returns:
        Tuple of (session_id, initial_transcript)
    """
    if "/" in gt_filename or "\\" in gt_filename or not gt_filename.endswith(".gt"):
        raise ValueError("Invalid project filename")

    cleanup_stale_bgmix_sessions()

    settings = get_settings()
    timeout = timeout_s or settings.default_run_timeout_s

    # BGmix is launched interactively and prompts for menu selection
    cmd = _docker_exec_interactive_cmd(project_metadata=project_metadata) + ["bgmix"]
    process = pexpect.spawn(cmd[0], cmd[1:], encoding="utf-8", timeout=timeout)

    session_id = str(uuid.uuid4())[:8]
    session = BgmixSession(
        session_id=session_id,
        project_name=project_name,
        gt_filename=gt_filename,
        process=process,
        container_name=cmd[5],
    )
    _BGMIX_SESSIONS[session_id] = session
    session.last_activity_at = time.time()

    try:
        # Wait for the welcome menu
        process.expect(r"Please, choose an option:")
        _append_bgmix_output(session)

        # Select option 2: Load a project
        process.sendline("2")
        process.expect(r"Which project do you want to open\?")
        _append_bgmix_output(session)

        # Send project name (bare name, without .gt extension)
        base_name = gt_filename[:-3] if gt_filename.endswith(".gt") else gt_filename
        process.sendline(base_name)
        
        # Wait for BGmix to process or ask for continuation
        try:
            process.expect([r"Continue\? \(y/n\)", r"Done", pexpect.TIMEOUT], timeout=timeout)
        except pexpect.TIMEOUT:
            pass
        
        _append_bgmix_output(session)

        # If asked for continuation, answer yes
        if "Continue?" in session.transcript or "(y/n)" in session.transcript:
            process.sendline("y")
            try:
                process.expect(r"Done", timeout=timeout * 2)
            except pexpect.TIMEOUT:
                pass
            _append_bgmix_output(session)

    except pexpect.TIMEOUT as e:
        raise RuntimeError(
            "BGmix did not reach expected prompt.\n\n"
            f"Captured output:\n{session.transcript[-4000:]}"
        ) from e

    return session_id, session.transcript


def get_bgmix_session(session_id: str) -> BgmixSession:
    """Get an existing BGmix session by ID."""
    session = _BGMIX_SESSIONS.get(session_id)
    if session is None:
        raise KeyError(f"Unknown BGmix session: {session_id}")
    return session


def send_bgmix_action(session_id: str, action_input: str, *, timeout_s: Optional[int] = None) -> str:
    """
    Send an action to an active BGmix session (e.g., answer interactive prompts).
    
    Returns:
        Updated transcript
    """
    settings = get_settings()
    timeout = timeout_s or settings.default_run_timeout_s

    session = get_bgmix_session(session_id)
    process = session.process
    process.timeout = timeout

    try:
        process.sendline(action_input)
        
        # Wait for various possible response patterns
        try:
            process.expect([r"Done", r"Continue\? \(y/n\)", r"Please, choose", pexpect.TIMEOUT], timeout=timeout)
        except pexpect.TIMEOUT:
            pass
        
        _append_bgmix_output(session)

    except pexpect.EOF as e:
        raise RuntimeError(
            "BGmix process ended unexpectedly.\n\n"
            f"Captured output:\n{session.transcript[-4000:]}"
        ) from e

    return session.transcript


def refresh_bgmix_session_output(session_id: str, timeout_s: float = 0.5) -> str:
    """
    Refresh the output from an active BGmix session (for polling live output).
    
    Returns:
        Current transcript
    """
    session = get_bgmix_session(session_id)
    session.process.timeout = timeout_s
    try:
        session.process.expect([r"Done", pexpect.TIMEOUT], timeout=timeout_s)
        _append_bgmix_output(session)
    except pexpect.TIMEOUT:
        pass
    except pexpect.EOF:
        _append_bgmix_output(session)

    return session.transcript


def stop_bgmix_session(session_id: str) -> None:
    """Stop and clean up a BGmix session."""
    session = _BGMIX_SESSIONS.pop(session_id, None)
    if session is None:
        return

    try:
        if session.process.isalive():
            session.process.sendline("3")  # Try exit option if available
    except Exception:
        pass

    try:
        session.process.close(force=True)
    except Exception:
        pass


def cleanup_stale_bgmix_sessions(max_idle_s: float = 1800.0) -> None:
    """Clean up stale BGmix sessions (idle > max_idle_s or dead processes)."""
    now = time.time()
    stale_ids: list[str] = []

    for session_id, session in list(_BGMIX_SESSIONS.items()):
        if not session.process.isalive():
            stale_ids.append(session_id)
            continue
        if now - session.last_activity_at > max_idle_s:
            stale_ids.append(session_id)

    for session_id in stale_ids:
        stop_bgmix_session(session_id)
