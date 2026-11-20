# BATI Web — AI Assistant Instructions

BATI Web is a FastAPI web interface for the BATI genome-annotation pipeline
(TBEX, BSniffer, GeneTuner, BGmix, `summary.pl`). The Perl tools are not part
of this repository: they run unchanged inside the Docker image
`mohingudino/bati:multiv3`, and BATI Web drives them with `docker exec`.
Keep changes to the Perl tools to a minimum; the only patched tool is
`genetuner` (see `apps/api/bati_api/bati_refactors/README.md`).

See `README.md` for installation, configuration and the project model.

## Run and test

```bash
conda activate bati-web
pip install -r requirements.txt
./start.sh                                  # http://127.0.0.1:8000
python -m unittest discover -s tests        # standard-library unittest
```

Docker is required in both modes: the BATI tools always run in containers.

## Layout

```
apps/api/bati_api/
├── main.py              FastAPI app and router registration
├── settings.py          environment configuration (frozen dataclass)
├── routes/              HTTP endpoints and templates; keep them thin
│   └── common.py        helpers shared by routes
├── services/
│   ├── bati_runner.py          runs the tools (subprocess / pexpect sessions)
│   ├── container_service.py    BATI tool containers: mounts, labels, reuse, user
│   ├── host_mounts.py          host ↔ container path table (DATA_n, docker inspect)
│   ├── workspace_service.py    path translation, external-folder links
│   ├── project_service.py      .gt creation, registry (index.json), metadata
│   ├── project_state_service.py workflow state per gene
│   ├── gt_service.py           .gt parsing
│   └── run_service.py          run logs and error logs
└── bati_refactors/      the patched genetuner and its diff
templates/               Jinja2 pages
scripts/                 front-end JavaScript
tests/                   unittest suite
```

## Things to keep in mind

- **Three spellings of a path.** The host path the user sees and stores
  (`C:\Users\ana\x`, `/Users/ana/x`), the path inside bati-web (`/data/1/x`)
  and the Docker daemon's bind source. Translate only through
  `workspace_service` / `host_mounts`; never build mount sources by hand.
- **Portable project files.** `index.json` stores paths relative to the
  projects folder; `{project}.state.json` stores `.gt`-style relative paths;
  user folders are stored as host paths. Do not write absolute container paths
  into project files.
- **Pass `<name>.gt` to the BATI tools**, never the bare name: a project with
  external folders also has a `projects/<name>/` folder that BATI would open.
- **External folders** (e.g. a genome in another `DATA_n`) are linked from
  `projects/<name>/<folder>_<id>` and mounted at that path in the BATI
  container, so BLAST indexes stay next to the genome.
- **BATI containers are reused.** Changing how they are set up requires bumping
  `BATI_CONTAINER_REVISION` in `container_service.py`.
- **Interactive tools need a TTY**: use `docker exec -it` with pexpect.
- **Supported platforms**: macOS and Linux natively or in Docker; Windows only
  through Docker Desktop.

## Conventions

- Business logic in services, not in routes.
- Type hints and module docstrings ("Purpose" / "Why this file exists").
- Configuration through environment variables read in `settings.py`.
- Error messages include the project name and the tool involved.
- Add or update tests in `tests/` for behaviour changes.
