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

Three layers; a module only imports from its own layer or the ones below
(`tests/test_architecture.py` enforces it):

```
apps/api/bati_api/
├── main.py              app, static files, router registration
├── settings.py          environment configuration
├── routes/              presentation: one module per UI area; no logic,
│                        errors mapped with routes/common.py:http_error
├── services/            application logic
│   ├── project_registry.py     index.json, where project files live, migrations
│   ├── project_service.py      create/delete projects, metadata, notes
│   ├── gene_service.py         rename / copy genes
│   ├── project_state_service.py workflow state (<project>.state.json)
│   ├── gt_service.py           .gt parsing, project folders
│   ├── multigenome_service.py  projects with several genomes (one .gt per genome)
│   ├── bati_runner.py          runs the Perl tools (subprocess / pexpect)
│   ├── tbex_service.py, bsniffer_service.py, genetuner_service.py,
│   │   bgmix_service.py, summary_service.py   one per BATI step
│   ├── overview_service.py     home page cards
│   ├── ensembl_import_service.py, file_browser_service.py,
│   │   useful_links_service.py, run_service.py, system_checks.py,
│   │   validation.py
├── infrastructure/
│   ├── docker_containers.py    BATI tool containers: mounts, labels, reuse, user
│   ├── host_mounts.py          host ↔ container mount table (DATA_n, docker inspect)
│   ├── paths.py                path translation, external-folder links
│   └── ensembl_client.py       Ensembl REST API
└── bati_refactors/      the patched genetuner and its diff
templates/  scripts/  icons/   front end
tests/                         unittest suite
docs/guia-del-codigo.md        code walk-through (Spanish)
```

## Things to keep in mind

- **Three spellings of a path.** The host path the user sees and stores
  (`C:\Users\ana\x`, `/Users/ana/x`), the path inside bati-web (`/data/1/x`)
  and the Docker daemon's bind source. Translate only through
  `infrastructure/paths.py` / `host_mounts.py`; never build mount sources by hand.
- **Portable project files.** `index.json` stores paths relative to the
  projects folder; `{project}.state.json` stores `.gt`-style relative paths;
  user folders are stored as host paths. Do not write absolute container paths
  into project files.
- **Multi-genome projects** are groups of ordinary BATI projects
  (`<group>__<genome>.gt`), recorded under `"groups"` in `index.json`. BATI
  reads one genome per `.gt`; do not try to put several genomes in one.
  Each genome has its own copy of the query proteins (`<genome>/prots`),
  because BATI finds a gene's query by file name and copy counts differ.
- **Pass `<name>.gt` to the BATI tools**, never the bare name: a project with
  external folders also has a `projects/<name>/` folder that BATI would open.
- **External folders** (e.g. a genome in another `DATA_n`) are linked from
  `projects/<name>/<folder>_<id>` and mounted at that path in the BATI
  container, so BLAST indexes stay next to the genome.
- **BATI containers are reused.** Changing how they are set up requires bumping
  `BATI_CONTAINER_REVISION` in `infrastructure/docker_containers.py`.
- **Interactive tools need a TTY**: use `docker exec -it` with pexpect.
- **Supported platforms**: macOS and Linux natively or in Docker; Windows only
  through Docker Desktop.

## Conventions

- Business logic in services, not in routes; services raise standard
  exceptions (ValueError, FileNotFoundError, PermissionError, KeyError) and
  routes turn them into HTTP errors with `http_error`.
- Type hints and module docstrings ("Purpose" / "Why this file exists").
- Configuration through environment variables read in `settings.py`.
- Error messages include the project name and the tool involved.
- Add or update tests in `tests/` for behaviour changes.
