from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from apps.api.bati_api.routes.common import project_name_from_gt_filename
from apps.api.bati_api.routes.projects import create_project_route
from apps.api.bati_api.services import bati_runner
from apps.api.bati_api.services.project_registry import get_project_gt_path, list_gt_projects


class GtFilenameTests(unittest.TestCase):
    def test_valid_and_invalid_names(self) -> None:
        self.assertEqual(project_name_from_gt_filename("demo.gt"), "demo")
        for bad in ("demo", "../demo.gt", "a/b.gt", r"a\b.gt"):
            with self.subTest(bad=bad), self.assertRaises(HTTPException) as ctx:
                project_name_from_gt_filename(bad)
            self.assertEqual(ctx.exception.status_code, 400)


class DockerExecCommandTests(unittest.TestCase):
    """The exec prefix ends with the container name (GeneTuner/BGmix rely on it)."""

    def test_exec_prefixes(self) -> None:
        meta = {"workspace_root": "/data/1/ws", "external_links": {}}
        with patch.object(bati_runner, "ensure_bati_container", return_value="bati-c1"), \
             patch.object(bati_runner, "bati_exec_user_args", return_value=["--user", "1000:1000"]):
            interactive = bati_runner.interactive_exec_prefix(meta)
            batch = bati_runner.exec_prefix(meta)

        self.assertEqual(
            interactive,
            ["docker", "exec", "-it", "--user", "1000:1000", "-w", "/home/test/workspace", "bati-c1"],
        )
        self.assertEqual(batch[:3], ["docker", "exec", "-i"])
        self.assertEqual(batch[-1], "bati-c1")

    def test_exec_prefix_without_user(self) -> None:
        with patch.object(bati_runner, "ensure_bati_container", return_value="bati-c1"), \
             patch.object(bati_runner, "bati_exec_user_args", return_value=[]):
            cmd = bati_runner.interactive_exec_prefix({"workspace_root": "/ws"})
        self.assertEqual(cmd, ["docker", "exec", "-it", "-w", "/home/test/workspace", "bati-c1"])


class CreateProjectRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.tempdir.name))
        self.ws = self.root / "ws"
        for folder in ("results", "tbn", "prots"):
            (self.ws / folder).mkdir(parents=True)
        (self.ws / "genome.fna").write_text(">c\nACGT\n", encoding="utf-8")
        self.env_patch = patch.dict(
            os.environ,
            {
                "WORKSPACE_DIR": str(self.ws),
                "PROJECTS_DIR": str(self.root / "projects"),
                "PROJECTS_HOST_DIR": "",
                "HOST_MOUNT_DIR": "",
                "HOST_ROOT_DIR": "/",
            },
        )
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.tempdir.cleanup()

    def _form(self, **overrides) -> dict:
        form = dict(
            project_name="webdemo",
            workspace_root=str(self.ws),
            results_path=str(self.ws / "results"),
            tbn_path=str(self.ws / "tbn"),
            aa_ext="aa",
            nt_ext="nt",
            dbpath=str(self.ws / "genome.fna"),
            sequence_mode="upload",
            genome_mode="single",
            genome_labels=[],
            genome_paths=[],
            prots_path=str(self.ws / "prots"),
            nucs_path="",
            ensembl_species="",
            ensembl_genes="",
            ensembl_prots_path="",
            ensembl_nucs_path="",
        )
        form.update(overrides)
        return form

    def test_upload_mode_creates_project(self) -> None:
        create_project_route(**self._form())
        self.assertIn("webdemo.gt", list_gt_projects())
        gt = Path(get_project_gt_path("webdemo")).read_text(encoding="utf-8")
        self.assertIn("dbpath=genome.fna", gt)
        self.assertIn("basepath=results/", gt)

    def test_rejects_empty_or_root_workspace(self) -> None:
        for root in ("", "/"):
            with self.subTest(root=root), self.assertRaises(HTTPException) as ctx:
                create_project_route(**self._form(workspace_root=root))
            self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
