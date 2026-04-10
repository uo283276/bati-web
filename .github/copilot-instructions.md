# BATI Web — AI Assistant Instructions

**Project**: BATI Web MVP — Genome Annotation Workflow Orchestration  
**Domain**: Bioinformatics • FastAPI • Docker • Python 3.9+  
**Owner's Context**: Master's thesis (TFM) research project

---

## Quick Start

### Run the Application
```bash
cd /Users/maria/Documents/Code/TFM/bati-web
export WORKSPACE_DIR=$(pwd)/workspace
export DOCKER_PLATFORM=linux/amd64  # Apple Silicon only
python -m uvicorn apps.api.bati_api.main:app --reload --host 0.0.0.0 --port 8000
```
- Server runs on **http://localhost:8000**
- Templates: [templates/](templates/)
- API entry point: [apps/api/bati_api/main.py](apps/api/bati_api/main.py)

### Prerequisites
- Docker daemon running (with BATI image `mohingudino/bati:multiv1` pulled/built)
- Python 3.9+ with FastAPI, uvicorn, pexpect, Jinja2
- See "Development Setup" section below

### Debug TBEX Tool
```bash
python debug_tbex.py
```

---

## Architecture Overview

### High-Level Design
```
bati-web/
├── apps/api/bati_api/
│   ├── main.py             # FastAPI app initialization & config
│   ├── settings.py         # Environment variable configuration (immutable dataclass)
│   ├── routes/             # HTTP endpoints → business logic
│   ├── services/           # Business logic (project, container, execution management)
│   ├── adapters/           # Infrastructure (Docker CLI)
│   └── schemas/            # Pydantic request/response models
├── templates/              # Jinja2 templates + Tailwind CSS
├── workspace/              # Data directory (projects, runs, shared genomes)
└── debug_tbex.py           # Testing utility
```

### Core Components

**HTTP Routes** (`apps/api/bati_api/routes/`):
| Route | Responsibility |
|-------|---|
| `home.py` | Project list with progress tracking |
| `projects.py` | Create/update project metadata |
| `tbex.py` | Genome loading (TBEX tool) |
| `bsniffer.py` | Interactive gene sniffer sessions |
| `genetuner.py` | Interactive gene tuner sessions |
| `runs.py`, `bgmix.py`, `local_fs.py` | Utility endpoints |

**Service Layer** (`apps/api/bati_api/services/`):
- **`bati_runner.py`** — Execution engine; runs tools via `docker exec`, manages interactive sessions
- **`container_service.py`** — Manages single persistent BATI container lifecycle
- **`project_service.py`** — `.gt` project file management & metadata persistence
- **`workspace_service.py`** — Centralized path resolution ($WORKSPACE_DIR)
- **`run_service.py`** — Execution logs & metadata storage
- **`gt_service.py`** — `.gt` config file parsing
- **`project_state_service.py`** — Gene analysis progress tracking (accepted/skipped/pending)

**Infrastructure**:
- **`adapters/docker_runner.py`** — Docker CLI wrapper with timeout handling
- **`settings.py`** — Frozen dataclass for environment-based config

### Data Structure
```
workspace/
├── projects/               # .gt config files + .json metadata
├── runs/                  # Execution logs (stdout/stderr per run)
├── shared/                # Reference genomes (ref_genome.seq + BLAST DBs)
└── test/                  # Test fixtures (proteins, sequences, results)
```

---

## Key Conventions & Patterns

### Architecture Patterns
- **Service isolation**: Business logic completely decoupled from HTTP and Docker layers
- **Single responsibility**: Each module owns specific concerns (no mixing)
- **Container abstraction**: Docker details isolated to `container_service.py` and `docker_runner.py`
- **Path normalization**: All paths use workspace-relative format for Docker compatibility
- **In-memory session management**: Interactive sessions stored in module-level dicts with timeout tracking

### Code Conventions
- **Comprehensive docstrings**: Every module includes "Purpose" and "Why this file exists" sections
- **Type hints throughout**: Use `list[str]`, `Optional[int]`, `dict[str, Any]`, etc.
- **Frozen dataclasses**: Immutable configuration objects
- **Environment-driven**: No hardcoded values; use `settings.py` for all configuration
- **Error handling**: Explicit try-catch patterns with informative error messages

### File Naming
- `*_service.py` — Business logic/orchestration
- `*_runner.py` — Execution/CLI interaction
- Routes follow tool name: `tbex.py`, `bsniffer.py`, etc.

---

## Configuration & Environment

### Environment Variables
All configuration is externalized to environment variables with defaults:

| Variable | Default | Purpose |
|----------|---------|---------|
| `WORKSPACE_DIR` | `"workspace"` | Root directory for projects, runs, shared resources |
| `BATI_IMAGE` | `"mohingudino/bati:multiv1"` | Docker image name/tag |
| `DOCKER_PLATFORM` | Not set | Linux platform preference (e.g., `"linux/amd64"` on Apple Silicon) |
| `DEFAULT_RUN_TIMEOUT_S` | `300` | Default timeout for tool execution (seconds) |
| `TBEX_TIMEOUT_S` | `120` | TBEX-specific timeout override |

**Loading**: All config read at startup from `settings.py` (frozen dataclass)

### File Configuration Formats
- **`.gt` files**: JSON project configuration (parsed by `gt_service.py`)
- **`.json` metadata**: Project metadata and state persistence
- **Workspace paths**: Always relative to `$WORKSPACE_DIR` for Docker compatibility

---

## Development Setup

### 1. Prerequisites
```bash
# Verify Python version
python --version  # 3.9+

# Verify Docker
docker ps  # should list containers

# Verify BATI image
docker images | grep bati  # should show mohingudino/bati:multiv1
```

### 2. Install Python Dependencies
```bash
# Recommended: use conda
conda activate bati-web  # or create environment if needed

# Install packages (no requirements.txt yet—needs reconstruction)
pip install fastapi uvicorn pexpect jinja2 starlette
```

### 3. Set Environment Variables
```bash
export WORKSPACE_DIR=$(pwd)/workspace
export BATI_IMAGE=mohingudino/bati:multiv1
export DOCKER_PLATFORM=linux/amd64  # macOS Apple Silicon only
```

### 4. Run the Application
```bash
python -m uvicorn apps.api.bati_api.main:app --reload --host 0.0.0.0 --port 8000
```

### 5. Troubleshooting
- **"Cannot connect to Docker daemon"** → Start Docker Desktop
- **"BATI image not found"** → `docker pull mohingudino/bati:multiv1` or build it
- **"Container creation fails"** → Check `DOCKER_PLATFORM` on Mac with Apple Silicon
- **"Import errors"** → Ensure conda environment is activated

---

## Testing & Debugging

### Debug TBEX Directly
```bash
python debug_tbex.py
```

### Test Status Checks
- Open browser: **http://localhost:8000**
- Navigate projects and check progress tracking
- Inspect `workspace/runs/` for execution logs

### Common Development Issues
1. **Interactive session timeouts** → Increase `DEFAULT_RUN_TIMEOUT_S`
2. **Docker volume mount failures** → Verify `WORKSPACE_DIR` is absolute path
3. **Pexpect hanging** → Check if tool process is stuck in Docker container

---

## Key Files to Know

| File | Purpose |
|------|---------|
| [apps/api/bati_api/main.py](apps/api/bati_api/main.py) | FastAPI app initialization |
| [apps/api/bati_api/settings.py](apps/api/bati_api/settings.py) | Environment config (immutable dataclass) |
| [apps/api/bati_api/services/bati_runner.py](apps/api/bati_api/services/bati_runner.py) | Core execution engine |
| [apps/api/bati_api/services/container_service.py](apps/api/bati_api/services/container_service.py) | Docker container lifecycle |
| [apps/api/bati_api/services/project_service.py](apps/api/bati_api/services/project_service.py) | Project file management |
| [templates/base.html](templates/base.html) | Base template (Jinja2 + Tailwind) |
| [debug_tbex.py](debug_tbex.py) | Debug utility for TBEX tool |

---

## AI Assistant Priorities

When working on this project, prioritize:

1. **Service layer isolation** — Keep routes thin; logic in services
2. **Type safety** — Use full type hints to prevent runtime errors
3. **Path handling** — Always normalize to workspace-relative paths for Docker
4. **Documentation** — Maintain docstrings when adding functions/modules
5. **Docker compatibility** — Test with containerized tools; verify path mounts
6. **Environment config** — Never hardcode values; use `settings.py`
7. **Error messages** — Include context (e.g., project ID, tool name) in exceptions

---

## Related Resources

See project-specific documentation (when added):
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Detailed architecture decisions
- [docs/API.md](docs/API.md) — API endpoint documentation
- [CONTRIBUTING.md](CONTRIBUTING.md) — Contribution guidelines

---

**Last Updated**: April 2026  
**Owner**: Maria (TFM Research)
