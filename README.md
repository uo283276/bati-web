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

- `WORKSPACE_DIR`: default discovery index. Defaults to `./workspace` in this
  repository. User projects can live in any workspace root selected in the UI.
- `BATI_IMAGE`: Docker image used for BATI tools. Defaults to
  `mohingudino/bati:multiv1`.
- `DOCKER_PLATFORM`: optional Docker platform override.
- `DEFAULT_RUN_TIMEOUT_S`: default command timeout in seconds.
- `TBEX_TIMEOUT_S`: TBEX timeout in seconds.

## Project And Workspace Model

Project discovery is stored in `${WORKSPACE_DIR}/index.json`, but this
is not the project data store unless the user chooses that folder as the
workspace root.

Legacy projects can store their real `{project}.gt` file directly there. Newer
projects can use a user-selected workspace root; in that case BATI Web stores:

- the real `.gt` file in `{workspace_root}/projects/{project}.gt`
- project metadata in `{workspace_root}/projects/{project}.json`
- workflow state in `{workspace_root}/projects/{project}.state.json`
- a registry entry in `${WORKSPACE_DIR}/index.json` with the project
  name, workspace root, and the paths above

This split lets the UI find projects from one index while BATI tools and all
workflow state remain inside the user-selected workspace root.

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
