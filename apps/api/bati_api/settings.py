import os
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    workspace_dir: str

def get_settings() -> Settings:
    base = os.getenv("WORKSPACE_DIR", "workspace")
    os.makedirs(base, exist_ok=True)
    return Settings(workspace_dir=base)