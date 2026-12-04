# BATI Web

BATI Web is a FastAPI interface for BATI genome annotation workflows. It wraps
project creation, TBEX, BSniffer, GeneTuner, BGmix, run logs, and local
workspace browsing in a browser UI while keeping BATI execution inside Docker
(`mohingudino/bati:multiv3`).

| Platform | Docker (recommended) | Local (`start.sh`) |
|----------|----------------------|--------------------|
| macOS    | yes                  | yes                |
| Linux    | yes                  | yes                |
| Windows  | yes (Docker Desktop) | no (pexpect needs a Unix pty) |

## Run With Docker

Users only need Docker Desktop (or Docker Engine on Linux) and two small files
in one folder, for example `~/BATI`:

- `docker-compose.yml` from this repository;
- `.env`, copied from [`.env.example`](.env.example) and edited.

In `.env`, list the host folders BATI Web may use as `DATA_1` … `DATA_5`:

```dotenv
DATA_1=/Users/ana/BATI-data
DATA_2=/Volumes/Genomes        # e.g. genomes on an external disk
```

On Windows use Windows paths, such as `DATA_1=C:\Users\ana\BATI-data` or
`DATA_2=D:\genomes`. Then start it:

```bash
docker compose up -d
```

and open <http://localhost:8000>. To update: `docker compose pull && docker compose up -d`.

How the folders work:

- Only the `DATA_n` folders are visible in the Browse dialog. When there are
  several, Browse starts with the list of them.
- A project can take its inputs, genome and results from different `DATA_n`
  folders, so large genomes never need to be copied. Paths are always shown
  and stored as host paths.
- The folders must be writable: TBEX writes BLAST indexes next to the genome.
- BATI project files (registry, `.gt`, workflow state) live in the Docker
  volume `bati-projects`. Set `BATI_PROJECTS=/some/host/folder` in `.env` to
  keep them in a host folder instead.
- On macOS, Docker Desktop must be allowed to share the folders (Settings →
  Resources → File sharing; `/Users` and `/Volumes` are shared by default).

## Run Locally (macOS / Linux, for development)

```bash
conda activate bati-web
./start.sh
```

By default the app starts at <http://127.0.0.1:8000> with auto-reload. You can
override the host or port with `HOST=0.0.0.0 PORT=8010 ./start.sh`. `start.sh`
stops any process currently listening on the selected port first.

Locally BATI Web sees the whole filesystem and starts BATI tool containers with
host paths directly, so `DATA_n` is not needed; Browse is limited to
`WORKSPACE_DIR` (default `./workspace`).

## Configuration

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATA_1` … `DATA_5` | — | Host folders shared with BATI Web (Docker). Compose mounts them at `/data/1` … `/data/5`. |
| `BATI_PROJECTS` | `bati-projects` volume | Compose only: where project files are stored. |
| `PROJECTS_DIR` | `./workspace/projects` (`/bati-projects` in Docker) | Project registry, `.gt` files, metadata, workflow state and project-owned links. |
| `WORKSPACE_DIR` | `./workspace` (`/data` in Docker) | Browse root when running locally. |
| `BATI_IMAGE` | `mohingudino/bati:multiv3` | Image used for the BATI tools. |
| `DOCKER_PLATFORM` / `BATI_PLATFORM` | — | Set to `linux/amd64` only if the BATI image has no build for your CPU. |
| `BATI_USER` | `auto` | User the BATI tools run as. `auto`: on a plain Linux Docker daemon, the owner of the project's workspace folder, so results and BLAST indexes are not root-owned; nothing changes with Docker Desktop. Also `uid:gid` or `root`. |
| `DEFAULT_RUN_TIMEOUT_S` | `300` | Default timeout for BATI commands (seconds). |
| `TBEX_TIMEOUT_S` | `120` | TBEX timeout (seconds). |
| `BATI_SELF_CONTAINER` | container hostname | Name of the bati-web container, used to inspect its own mounts. |

Older launchers used a single `HOST_WORKSPACE` folder (`HOST_MOUNT_DIR`,
`HOST_ROOT_DIR`, `PROJECTS_HOST_DIR`). Those variables are still understood,
so existing projects keep working; new setups should use `DATA_n`.

## How Paths Reach The BATI Tools

When BATI Web runs in Docker it creates the BATI tool containers through the
host's Docker socket, so their bind mounts must use paths the Docker daemon
understands. BATI Web keeps a table of its own mounts
(`infrastructure/host_mounts.py`), built from `DATA_n` and from `docker inspect` of
its own container, and translates between three spellings of each path:

- the host path shown to and typed by the user (`C:\Users\ana\BATI-data\x`);
- the path inside bati-web (`/data/1/x`);
- the bind source the Docker daemon needs (taken from `docker inspect`, which
  is what makes Windows drives work).

Each BATI tool container mounts the project's workspace root at
`/home/test/project-workspace` and `PROJECTS_DIR` at `/home/test/bati-projects`,
links both into `/home/test/workspace`, and mounts any folder outside the
workspace root (for example a genome in another `DATA_n`) at the path recorded
in the project's `.gt` file. One container is kept per workspace root and set
of external folders, and reused between calls.

## Project And Workspace Model

For each project BATI Web stores, in `PROJECTS_DIR`:

- `index.json`: the app registry
- `{project}.gt`: the BATI project file
- `{project}.json`: metadata including `workspace_root`
- `{project}.state.json`: workflow state
- `{project}/...`: project-owned links to folders outside the workspace root
- `useful_links.json`: links shown on the home page

Each project's metadata stores its own `workspace_root`, so different projects
can point at different folders.

### Projects with several genomes

To annotate the same genes in several genomes, choose **Several genomes** in
the new-project form and give each genome a short name and its FASTA file
(more can be added later with **+ Add genome**). BATI reads one genome per
`.gt` file, so each genome becomes an ordinary BATI project,
`<project>__<genome>.gt`, and the group is recorded in `index.json`
(`"groups"`). Each genome gets its own folder in the workspace root,
`<genome>/prots` (a copy of the query proteins, so gene copies stay
per genome), `<genome>/seqs`, `<genome>/tbn` and `<genome>/results`.

The home page shows one card per genome and a table of gene copies per
genome; BSniffer's gene navigator and the GeneTuner chooser list the genes
of every genome, and BSniffer continues with the next genome when one is
finished.

These files hold no paths that depend on how BATI Web is run: the registry
stores names relative to `PROJECTS_DIR`, the workflow state stores paths like
the `.gt` file does (`results/geneA/geneA.xml`), and the user's folders are
kept as host paths. The same projects folder therefore works in local mode and
in Docker; links in `{project}/` are re-pointed automatically when the mode
changes. Files written by older versions (absolute paths) are migrated on
first use.

## Code Organization

The backend (`apps/api/bati_api/`) has three layers; each one only imports
the layers below it (checked by `tests/test_architecture.py`):

```
routes/          presentation: HTTP endpoints, Jinja pages, error → HTTP status
   │
services/        application logic: projects, genes, workflow state, one
   │             service per BATI step (TBEX, BSniffer, GeneTuner, BGmix, summary)
   │
infrastructure/  Docker containers, host folders and path translation, Ensembl API
   │
settings.py      configuration from environment variables
```

Front-end files: `templates/` (Jinja pages), `scripts/` (browser JavaScript,
served at `/scripts/...`) and `icons/`. The only patched BATI tool,
`genetuner`, is in `apps/api/bati_api/bati_refactors/` with its own README.

A walk-through of every module, in Spanish, is in
[`docs/guia-del-codigo.md`](docs/guia-del-codigo.md).

## Build And Publish The Image

```bash
docker login
./build.sh 1.0.0      # builds linux/amd64 + linux/arm64, pushes :1.0.0 and :latest
```

## Tests

The tests use the standard-library `unittest`:

```bash
conda run -n bati-web python -m unittest discover -s tests -v
conda run -n bati-web python -m compileall -q apps tests
```
