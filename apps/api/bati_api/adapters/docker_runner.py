import subprocess
from dataclasses import dataclass
from typing import List, Optional

@dataclass
class DockerResult:
    returncode: int
    stdout: str
    stderr: str

def run_docker(cmd: List[str], timeout_s: Optional[int] = 60) -> DockerResult:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    return DockerResult(returncode=p.returncode, stdout=p.stdout, stderr=p.stderr)