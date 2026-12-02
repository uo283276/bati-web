"""
BATI runner: run the BATI command-line tools.

Purpose
-------
Execute the BATI tools inside the project's container and talk to the
interactive ones:

- ``run_shell`` / ``run_tbex_load``: one-shot commands (TBEX), with run logs;
- BSniffer, GeneTuner and BGmix sessions: ``pexpect`` keeps a ``docker exec
  -it`` process open per session, sends keys and collects output. Sessions
  are kept in memory by id and closed after 30 minutes idle.

Why this file exists
--------------------
The Perl tools are menu-driven terminal programs written for humans. This
module hides that (prompts, TTYs, retries) behind plain functions; the
workflow services (``tbex_service``, ``bsniffer_service``, ...) decide what
to do with the results.

Things to know
--------------
- Always pass ``<project>.gt``, never the bare name: a project with external
  folders also has a ``projects/<project>/`` folder that BATI would open.
- Interactive tools need a TTY (``docker exec -it``); BSniffer prints nothing
  without one.
- GeneTuner is the patched copy in ``bati_refactors/genetuner`` (``--webout``
  JSON mode), copied into the container before each session.
- ``exec_prefix`` / ``interactive_exec_prefix`` end with the container name.
"""

from __future__ import annotations

import shutil
import subprocess
import time
import uuid
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, Sequence
import pexpect

from ..settings import BASE_DIR, get_settings
from ..infrastructure.docker_containers import bati_exec_user_args, ensure_bati_container
from .run_service import RunInfo, create_run, finish_run, write_text


@dataclass(frozen=True)
class RunResult:
    """Outcome of a one-shot command, with the id of its run logs."""
    run_id: str
    step: str
    returncode: int
    stdout: str
    stderr: str
    run_dir: str


@dataclass
class BSnifferSession:
    """An open BSniffer process and everything it printed so far."""
    session_id: str
    project_name: str
    gt_filename: str
    process: pexpect.spawn
    transcript: str = ""
    created_at: float = field(default_factory=time.time)
    last_activity_at: float = field(default_factory=time.time)

@dataclass
class GeneTunerSession:
    """An open GeneTuner (``--webout``) process and its last JSON answer."""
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
    """An open BGmix process, its output and the container it runs in."""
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


def ensure_patched_genetuner(project_metadata: Optional[dict] = None) -> None:
    """Copy the locally patched genetuner script into the running BATI container."""
    workspace_root, external_mounts = _extract_container_info(project_metadata)
    container_name = ensure_bati_container(
        workspace_root=workspace_root,
        external_mounts=external_mounts,
    )
    _copy_patched_genetuner(container_name)


# summary.pl ships unmodified inside the BATI image; run it from there.
BATI_SUMMARY_SCRIPT = "/home/blib/lib/vBIO/summary.pl"


def exec_prefix(project_metadata: Optional[dict] = None) -> list[str]:
    """``docker exec -i ... <container>`` for the project's container (ends with its name)."""
    workspace_root, external_mounts = _extract_container_info(project_metadata)
    container_name = ensure_bati_container(
        workspace_root=workspace_root,
        external_mounts=external_mounts,
    )
    return ["docker", "exec", "-i", *bati_exec_user_args(workspace_root), "-w", "/home/test/workspace", container_name]

 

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

def interactive_exec_prefix(project_metadata: Optional[dict] = None) -> list[str]:
    """Like ``exec_prefix`` but with a TTY (``-it``), for the menu-driven tools."""
    workspace_root, external_mounts = _extract_container_info(project_metadata)
    container_name = ensure_bati_container(
        workspace_root=workspace_root,
        external_mounts=external_mounts,
    )
    # Always request a TTY: pexpect gives the docker CLI a pseudo-terminal, and
    # BSniffer's Term::Screen UI prints nothing without one (also when BATI Web
    # itself runs inside Docker).
    return ["docker", "exec", "-it", *bati_exec_user_args(workspace_root), "-w", "/home/test/workspace", container_name]


def _append_pexpect_output(session: BSnifferSession) -> None:
    before = session.process.before
    after = session.process.after

    before_text = before if isinstance(before, str) else ""
    after_text = after if isinstance(after, str) else ""

    session.transcript += before_text + after_text
    session.last_activity_at = time.time()


def refresh_bsniffer_session_output(session_id: str, timeout_s: float = 0.5) -> str:
    """Read any new BSniffer output and return the whole transcript."""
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
    """Close BSniffer sessions idle for longer than ``max_idle_s``."""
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
    """Close GeneTuner sessions idle for longer than ``max_idle_s``."""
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
    """Run a shell command in the project's container and store its run logs."""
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

    cmd = exec_prefix(project_metadata=project_metadata) + ["sh", "-lc", shell_cmd]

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
    """Run TBEX for a project (answers its menu: load project, then quit)."""
    settings = get_settings()
    timeout = settings.tbex_timeout_s

    # TBEX asks "which project to load" and looks the answer up in projects/
    # (e.g. "test.gt" or "test", not "projects/test.gt"). Wrong input causes it
    # to spin in a tight error-loop consuming all remaining stdin until timeout.
    base_name = project_name[:-3] if project_name.endswith(".gt") else project_name
    
    if stdin_attempts is None:
        stdin_attempts = (
            # .gt filename first: a bare name would open the projects/<name>/
            # links folder of projects with external links.
            f"2\n{base_name}.gt\n3\n",
            f"2\n{base_name}\n3\n",      # fallback for older BATI images
        )

    run = create_run(
        project_name=project_name,
        step="tbex_load",
        image=settings.bati_image,
        command="tbex",
        project_ref=f"{base_name}.gt",
        timeout_s=timeout,
    )

    cmd = exec_prefix(project_metadata=project_metadata) + ["tbex"]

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
    """Open BSniffer on a gene; raise ValueError("NO_HITS_FOUND...") if it has none."""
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
        cmd = interactive_exec_prefix(project_metadata=project_metadata) + ["bsniffer", project_ref, gene_name]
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
    cmd = interactive_exec_prefix(project_metadata=project_metadata) + ["bsniffer"]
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
    """Session by id (KeyError if unknown)."""
    session = _BSNIFFER_SESSIONS.get(session_id)
    if session is None:
        raise KeyError(f"Unknown BSniffer session: {session_id}")
    return session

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
    """Send a menu key to BSniffer and wait for its next screen."""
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
    """Quit BSniffer and forget the session."""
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
    """Open the patched GeneTuner on a gene; return ``(session_id, first JSON)``."""
    settings = get_settings()
    timeout = timeout_s or max(settings.default_run_timeout_s, 20)

    cleanup_stale_genetuner_sessions()

    # GeneTuner CLI takes: genetuner [project] [gene] --webout and resolves the
    # project inside projects/. Pass the .gt filename, not the bare name: a
    # project with external links also has a projects/<name>/ folder, and
    # BATI would pick that folder instead of projects/<name>.gt.
    project_ref = gt_filename if gt_filename.endswith(".gt") else f"{gt_filename}.gt"
    prefix = interactive_exec_prefix(project_metadata=project_metadata)
    _copy_patched_genetuner(prefix[-1])  # the prefix ends with the container name
    cmd = prefix + ["genetuner", project_ref, gene, "--webout"]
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
    """Session by id (KeyError if unknown)."""
    session = _GENETUNER_SESSIONS.get(session_id)
    if session is None:
        raise KeyError(f"Unknown GeneTuner session: {session_id}")
    return session

def send_genetuner_action(session_id: str, action_input: str, *, timeout_s: Optional[int] = None) -> str:
    """Send a command to GeneTuner and return its JSON answer."""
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
    """Quit GeneTuner and forget the session."""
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
    prefix = interactive_exec_prefix(project_metadata=project_metadata)
    cmd = prefix + ["bgmix"]
    process = pexpect.spawn(cmd[0], cmd[1:], encoding="utf-8", timeout=timeout)

    session_id = str(uuid.uuid4())[:8]
    session = BgmixSession(
        session_id=session_id,
        project_name=project_name,
        gt_filename=gt_filename,
        process=process,
        container_name=prefix[-1],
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

        # Send the .gt filename: with a bare name BATI's load_project() would
        # open the projects/<name>/ links folder of projects with external links.
        process.sendline(gt_filename)
        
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
