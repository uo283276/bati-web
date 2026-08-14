# BATI Web

BATI Web is a FastAPI interface for BATI genome annotation workflows. It wraps
project creation, TBEX, BSniffer, GeneTuner, BGmix, run logs, and local
workspace browsing in a browser UI while keeping BATI execution inside Docker.

## Run Locally

Activate the conda environment first:

```bash
conda activate bati-web
./start.sh
```

By default the app starts at <http://127.0.0.1:8000>. You can override the host
or port:

```bash
HOST=0.0.0.0 PORT=8010 ./start.sh
```

`start.sh` stops any process currently listening on the selected port before it
starts uvicorn with reload enabled.

## Configuration

## Run From Docker Hub

Users do not need the source repository. They only need Docker Desktop and a
small `docker-compose.yml` launcher file that defines the host folder mounts.
They can save this file anywhere, for example in `~/BATI`, then run:

```bash
mkdir -p ~/BATI/bati-projects
cd ~/BATI
docker compose up -d
```

The launcher uses the published image `mgpereira/bati-web:latest`. The
`~/BATI/bati-projects` folder stores only BATI project info. Input files and
results can be selected from the user's home folder in the Browse dialog.

By default on macOS and Linux, the launcher opens Browse at the user's home
folder. To expose a narrower or different host folder, set `HOST_WORKSPACE`
before starting:

```bash
export HOST_WORKSPACE=/Users/name/Documents
docker compose up -d
```

On Windows, set `HOST_WORKSPACE` to a Windows absolute path such as
`C:\Users\name\Documents\BATI-data`. BATI Web exposes that folder at
`/host-workspace` internally and translates paths back when launching BATI tool
containers.

For a one-command test without compose:

```bash
docker run -d --name bati-web \
  -p 8000:8000 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$HOME/BATI/bati-projects:/bati-projects" \
  -v "$HOME:/host-workspace" \
  -e WORKSPACE_DIR=/host-workspace \
  -e PROJECTS_DIR=/bati-projects \
  -e PROJECTS_HOST_DIR="$HOME/BATI/bati-projects" \
  -e HOST_MOUNT_DIR=/host-workspace \
  -e HOST_ROOT_DIR="$HOME" \
  -e BATI_IMAGE=mohingudino/bati:multiv3 \
  mgpereira/bati-web:latest
```

Then open <http://localhost:8000>.

The backend reads configuration from environment variables:

- `WORKSPACE_DIR`: default folder shown by the file browser. Defaults to
  `./workspace` locally and `/host-workspace` in Docker Compose.
- `PROJECTS_DIR`: fixed BATI projects-info folder containing the registry,
  `.gt` files, metadata, workflow state, and project-owned symlinks.
- `PROJECTS_HOST_DIR`: host path for `PROJECTS_DIR` when BATI Web runs inside
  Docker and talks to the host Docker socket. Required for direct `docker run`.
- `BATI_IMAGE`: Docker image used for BATI tools. Defaults to
  `mohingudino/bati:multiv3`.
- `BATI_PLATFORM`: optional platform override for BATI tool containers. Set it
  to `linux/amd64` only if the BATI tool image is not available for your native
  CPU architecture.
- `DOCKER_PLATFORM`: optional Docker platform override.
- `DEFAULT_RUN_TIMEOUT_S`: default command timeout in seconds.
- `TBEX_TIMEOUT_S`: TBEX timeout in seconds.

## Project And Workspace Model

Project discovery and project sidecars are stored in the fixed
`${PROJECTS_DIR}` folder. Each project metadata JSON stores its own
`workspace_root`, so different BATI projects can point at different user
document folders.

For each new project BATI Web stores:

- `${PROJECTS_DIR}/index.json`: the app registry
- `${PROJECTS_DIR}/{project}.gt`: the BATI project file
- `${PROJECTS_DIR}/{project}.json`: metadata including `workspace_root`
- `${PROJECTS_DIR}/{project}.state.json`: workflow state
- `${PROJECTS_DIR}/{project}/...`: project-owned links for folders outside the
  selected workspace root

In Docker Compose, the configured host workspace folder is mounted inside
`bati-web` at `/host-workspace`, and Browse translates that back to the host
path shown to the user. At runtime the BATI tools container mounts the selected
workspace at `/home/test/workspace`, mounts `${PROJECTS_DIR}` at
`/home/test/workspace/projects`, and mounts any out-of-workspace folders at
the project paths recorded in the `.gt` file.

## Backend Organization

- `apps/api/bati_api/main.py`: FastAPI app and router registration.
- `apps/api/bati_api/routes/`: HTTP endpoints and template rendering.
- `apps/api/bati_api/services/project_service.py`: project metadata, `.gt`
  creation, project discovery, and gene-copy helpers.
- `apps/api/bati_api/services/gt_service.py`: `.gt` parsing and path resolution.
- `apps/api/bati_api/services/project_state_service.py`: BSniffer, GeneTuner,
  and BGmix workflow state.
- `apps/api/bati_api/services/bati_runner.py`: Docker/pexpect orchestration for
  BATI commands.
- `apps/api/bati_api/services/container_service.py`: long-lived BATI Docker
  container lifecycle.
- `templates/`: Jinja templates for the browser UI.
- `scripts/`: static JavaScript loaded by templates through `/scripts/...`.

## Tests

The project currently uses standard-library `unittest` so the `bati-web` conda
environment does not need extra test dependencies:

```bash
conda run -n bati-web python -m unittest discover -s tests -v
conda run -n bati-web python -m compileall -q apps tests
```

The regression tests cover custom workspace project discovery, `.gt` lookup,
legacy project compatibility, GeneTuner state updates, and BGmix result lookup.
