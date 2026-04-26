from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.api.bati_api.routes.bgmix import _find_blast_summary_path
from apps.api.bati_api.services.gt_service import get_tbn_dir, read_gt
from apps.api.bati_api.services.project_service import (
    ProjectCreateInput,
    create_gt_project,
    get_project_gt_path,
    get_project_registry_path,
    list_gt_projects,
)
from apps.api.bati_api.services.project_state_service import (
    get_project_state_path,
    mark_genetuner_completed,
    mark_genetuner_started,
)


class ProjectServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.default_workspace = self.root / "default-workspace"
        self.project_workspace = self.root / "project-workspace"
        self.default_workspace.mkdir()
        self.project_workspace.mkdir()
        self.env_patch = patch.dict(os.environ, {"WORKSPACE_DIR": str(self.default_workspace)})
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.tempdir.cleanup()

    def _create_project_inputs(self) -> ProjectCreateInput:
        for dirname in ("results", "tbn", "prots", "seqs"):
            (self.project_workspace / dirname).mkdir()
        db_path = self.project_workspace / "ref.db"
        db_path.write_text("db\n", encoding="utf-8")

        return ProjectCreateInput(
            project_name="demo",
            workspace_root=str(self.project_workspace),
            results_path=str(self.project_workspace / "results"),
            tbn_path=str(self.project_workspace / "tbn"),
            prots_path=str(self.project_workspace / "prots"),
            aa_ext="aa",
            nucs_path=str(self.project_workspace / "seqs"),
            nt_ext="nt",
            dbpath=str(db_path),
        )

    def test_custom_workspace_projects_are_discoverable_and_readable(self) -> None:
        result = create_gt_project(self._create_project_inputs())

        actual_gt = self.project_workspace / "projects" / "demo.gt"
        actual_json = self.project_workspace / "projects" / "demo.json"
        actual_state = self.project_workspace / "projects" / "demo.state.json"
        registry_path = self.default_workspace / "index.json"
        indexed_gt = self.default_workspace / "projects" / "demo.gt"
        global_json = self.default_workspace / "projects" / "demo.json"
        global_state = self.default_workspace / "projects" / "demo.state.json"

        self.assertEqual(result["gt_path"], str(actual_gt))
        self.assertEqual(result["json_path"], str(actual_json))
        self.assertEqual(os.path.realpath(result["state_path"]), os.path.realpath(actual_state))
        self.assertTrue(actual_gt.exists())
        self.assertTrue(actual_json.exists())
        self.assertTrue(actual_state.exists())
        self.assertTrue(registry_path.exists())
        self.assertFalse(indexed_gt.exists())
        self.assertFalse(global_json.exists())
        self.assertFalse(global_state.exists())
        self.assertIn("demo.gt", list_gt_projects())
        self.assertEqual(os.path.realpath(get_project_gt_path("demo.gt")), os.path.realpath(actual_gt))
        registry = json.loads(Path(get_project_registry_path()).read_text(encoding="utf-8"))
        self.assertEqual(os.path.realpath(registry["projects"]["demo"]["gt_path"]), os.path.realpath(actual_gt))

        gt = read_gt("demo")
        self.assertEqual(gt["tbnpath"], "tbn/")
        self.assertEqual(get_tbn_dir("demo"), str(self.project_workspace / "tbn"))

    def test_registry_file_is_created_at_workspace_root(self) -> None:
        missing_workspace = self.root / "missing-default-workspace"
        with patch.dict(os.environ, {"WORKSPACE_DIR": str(missing_workspace)}):
            registry_path = Path(get_project_registry_path())

            self.assertEqual(registry_path, missing_workspace / "index.json")
            self.assertTrue(missing_workspace.exists())
            self.assertEqual(list_gt_projects(), [])
            self.assertTrue(registry_path.exists())
            self.assertFalse((missing_workspace / "projects" / "index.json").exists())

    def test_legacy_global_gt_projects_still_work(self) -> None:
        projects_dir = self.default_workspace / "projects"
        projects_dir.mkdir()
        (projects_dir / "legacy.gt").write_text(
            "tbnpath=tbn/\nppath=prots/\ndbpath=ref.db\nbasepath=results/\n",
            encoding="utf-8",
        )

        self.assertEqual(list_gt_projects(), ["legacy.gt"])
        self.assertEqual(read_gt("legacy")["basepath"], "results/")

    def test_legacy_external_metadata_migrates_to_registry(self) -> None:
        external_projects = self.project_workspace / "projects"
        default_projects = self.default_workspace / "projects"
        external_projects.mkdir()
        default_projects.mkdir()

        (external_projects / "external.gt").write_text(
            "tbnpath=tbn/\nppath=prots/\ndbpath=ref.db\nbasepath=results/\n",
            encoding="utf-8",
        )
        (default_projects / "external.json").write_text(
            json.dumps(
                {
                    "project_name": "external",
                    "workspace_root": str(self.project_workspace),
                    "external_links": {},
                }
            ),
            encoding="utf-8",
        )
        (default_projects / "external.state.json").write_text(
            json.dumps({"project_name": "external", "genes": {}}),
            encoding="utf-8",
        )

        self.assertIn("external.gt", list_gt_projects())
        self.assertFalse((default_projects / "external.gt").exists())
        self.assertTrue((external_projects / "external.state.json").exists())
        self.assertEqual(os.path.realpath(get_project_gt_path("external")), os.path.realpath(external_projects / "external.gt"))
        registry = json.loads(Path(get_project_registry_path()).read_text(encoding="utf-8"))
        self.assertEqual(registry["projects"]["external"]["workspace_root"], os.path.abspath(self.project_workspace))

    def test_genetuner_state_helpers_update_existing_gene(self) -> None:
        state_path = Path(get_project_state_path("demo"))
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps(
                {
                    "project_name": "demo",
                    "genes": {
                        "gene1": {
                            "ready_for_genetuner": True,
                            "genetuner_draft": {"exons": []},
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

        mark_genetuner_started("demo", "gene1")
        mark_genetuner_completed("demo", "gene1")

        data = json.loads(state_path.read_text(encoding="utf-8"))
        gene = data["genes"]["gene1"]
        self.assertTrue(gene["genetuner_started"])
        self.assertTrue(gene["genetuner_completed"])
        self.assertNotIn("genetuner_draft", gene)

    def test_bgmix_summary_search_uses_project_workspace_root(self) -> None:
        projects_dir = self.default_workspace / "projects"
        projects_dir.mkdir()
        (projects_dir / "demo.json").write_text(
            json.dumps(
                {
                    "project_name": "demo",
                    "workspace_root": str(self.project_workspace),
                    "external_links": {},
                }
            ),
            encoding="utf-8",
        )

        summary_path = self.project_workspace / "projects" / "demo" / "blast_summary.html"
        summary_path.parent.mkdir(parents=True)
        summary_path.write_text("<html>ok</html>", encoding="utf-8")

        self.assertEqual(_find_blast_summary_path("demo"), str(summary_path))


if __name__ == "__main__":
    unittest.main()
