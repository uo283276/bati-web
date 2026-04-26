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

The backend reads configuration from environment variables:

- `WORKSPACE_DIR`: default discovery workspace. Defaults to `./workspace` in
  this repository.
- `BATI_IMAGE`: Docker image used for BATI tools. Defaults to
  `mohingudino/bati:multiv1`.
- `DOCKER_PLATFORM`: optional Docker platform override.
- `DEFAULT_RUN_TIMEOUT_S`: default command timeout in seconds.
- `TBEX_TIMEOUT_S`: TBEX timeout in seconds.

## Project And Workspace Model

Project discovery is indexed in `${WORKSPACE_DIR}/projects`.

Legacy projects can store their real `{project}.gt` file directly there. Newer
projects can use a user-selected workspace root; in that case BATI Web stores:

- the real `.gt` file in `{workspace_root}/projects/{project}.gt`
- project metadata in `${WORKSPACE_DIR}/projects/{project}.json`
- a backup metadata copy in `{workspace_root}/projects/{project}.json`
- workflow state in `${WORKSPACE_DIR}/projects/{project}.state.json`

This split lets the UI find projects from one index while BATI tools run inside
the correct mounted workspace.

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
