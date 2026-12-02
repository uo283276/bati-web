from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.api.bati_api.services import project_registry
from apps.api.bati_api.services.project_service import ProjectCreateInput, create_gt_project
from apps.api.bati_api.services.project_registry import (
    get_project_gt_path,
    get_project_record,
    get_project_registry_path,
    list_gt_projects,
)
from apps.api.bati_api.services.project_state_service import (
    get_bgmix_state,
    get_project_state,
    get_project_state_path,
    mark_genetuner_started,
)


class PortablePathTests(unittest.TestCase):
    """Project files written by one setup (local, Docker, another PC) keep working."""

    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.tempdir.name))
        self.projects = self.root / "projects"
        self.workspace = self.root / "ws"
        self.external = self.root / "elsewhere" / "genomes"
        for folder in ("results", "tbn", "prots"):
            (self.workspace / folder).mkdir(parents=True)
        self.external.mkdir(parents=True)
        (self.external / "huso.fna").write_text(">c\nACGT\n", encoding="utf-8")
        self.env_patch = patch.dict(
            os.environ,
            {
                "WORKSPACE_DIR": str(self.workspace),
                "PROJECTS_DIR": str(self.projects),
                "PROJECTS_HOST_DIR": "",
                "HOST_MOUNT_DIR": "",
                "HOST_ROOT_DIR": "/",
            },
        )
        self.env_patch.start()
        project_registry._REPAIRED_LINKS.clear()
        create_gt_project(
            ProjectCreateInput(
                project_name="demo",
                workspace_root=str(self.workspace),
                results_path=str(self.workspace / "results"),
                tbn_path=str(self.workspace / "tbn"),
                prots_path=str(self.workspace / "prots"),
                aa_ext="aa",
                nucs_path="",
                nt_ext="nt",
                dbpath=str(self.external / "huso.fna"),
            )
        )

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.tempdir.cleanup()

    def test_v1_registry_with_paths_from_another_setup_is_migrated(self) -> None:
        registry_path = Path(get_project_registry_path())
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        record = registry["projects"]["demo"]
        # As written by BATI Web running in Docker with the old layout.
        record.update(
            gt_path="/workspace/projects/demo.gt",
            metadata_path="/workspace/projects/demo.json",
            state_path="/workspace/projects/demo.state.json",
        )
        registry["version"] = 1
        registry_path.write_text(json.dumps(registry), encoding="utf-8")

        self.assertIn("demo.gt", list_gt_projects())
        self.assertEqual(get_project_gt_path("demo"), str(self.projects / "demo.gt"))
        migrated = json.loads(registry_path.read_text(encoding="utf-8"))
        self.assertEqual(migrated["version"], 2)
        self.assertEqual(migrated["projects"]["demo"]["gt_path"], "demo.gt")
        self.assertEqual(migrated["projects"]["demo"]["metadata_path"], "demo.json")
        self.assertEqual(migrated["projects"]["demo"]["created_at"], record["created_at"])

    def test_legacy_absolute_state_paths_are_rebuilt_and_stored_relative(self) -> None:
        old_root = "/Users/someone/old-place/ws/results"
        (self.workspace / "results" / "blast_summary.html").write_text("<html/>", encoding="utf-8")
        state_path = Path(get_project_state_path("demo"))
        state_path.write_text(
            json.dumps(
                {
                    "project_name": "demo",
                    "bgmix_summary_path": f"{old_root}/blast_summary.html",
                    "genes": {
                        "geneA": {
                            "status": "accepted",
                            "gene_dir": f"{old_root}/geneA",
                            "xml_path": f"{old_root}/geneA/geneA.xml",
                            "info_path": f"{old_root}/geneA/info.txt",
                            "seq_path": f"{old_root}/geneA/geneA.seq",
                        },
                        "geneB": {"status": "skipped"},
                    },
                }
            ),
            encoding="utf-8",
        )

        results = self.workspace / "results"
        state = get_project_state("demo")
        self.assertEqual(state["genes"]["geneA"]["xml_path"], str(results / "geneA" / "geneA.xml"))
        self.assertNotIn("xml_path", state["genes"]["geneB"])
        self.assertEqual(get_bgmix_state("demo")["summary_path"], str(results / "blast_summary.html"))

        mark_genetuner_started("demo", "geneA")
        stored = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["genes"]["geneA"]["xml_path"], "results/geneA/geneA.xml")
        self.assertEqual(stored["genes"]["geneA"]["gene_dir"], "results/geneA")
        self.assertEqual(stored["bgmix_summary_path"], "results/blast_summary.html")
        self.assertTrue(stored["genes"]["geneA"]["genetuner_started"])

    def test_external_folder_links_are_repointed(self) -> None:
        metadata = json.loads((self.projects / "demo.json").read_text(encoding="utf-8"))
        (key, host_path), = metadata["external_links"].items()
        link = self.projects / key.removeprefix("projects/")
        self.assertEqual(os.readlink(link), str(self.external))

        # As left by the other mode (e.g. Docker's /data/2 seen from local mode).
        os.unlink(link)
        os.symlink("/data/2/genomes", link)
        project_registry._REPAIRED_LINKS.clear()

        self.assertIsNotNone(get_project_record("demo"))
        self.assertEqual(os.readlink(link), str(self.external))
        self.assertTrue((link / "huso.fna").exists())


if __name__ == "__main__":
    unittest.main()
