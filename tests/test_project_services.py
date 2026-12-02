from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


from apps.api.bati_api.infrastructure.docker_containers import _external_mount_destination
from apps.api.bati_api.services.file_browser_service import list_directory
from apps.api.bati_api.services.bgmix_service import (
    copy_bgmix_output_from_container as _copy_bgmix_output_from_container,
    copy_bgmix_output_to_results as _copy_bgmix_output_to_results,
    find_blast_summary_path as _find_blast_summary_path,
    join_wrapped_blast_headers as _join_wrapped_blast_headers,
)
from apps.api.bati_api.services.gt_service import get_tbn_dir, read_gt
from apps.api.bati_api.services.project_service import (
    ProjectCreateInput,
    add_project_note,
    create_gt_project,
    delete_project_note,
    get_project_metadata,
    list_project_notes,
)
from apps.api.bati_api.services.project_registry import (
    get_project_gt_path,
    get_project_registry_path,
    list_gt_projects,
)
from apps.api.bati_api.services.gene_service import rename_project_gene
from apps.api.bati_api.services.summary_service import run_project_summary
from apps.api.bati_api.services.project_state_service import (
    get_all_bsniffer_genes,
    get_project_state_path,
    mark_genetuner_completed,
    mark_genetuner_started,
)
from apps.api.bati_api.services.run_service import log_project_error
from apps.api.bati_api.services.useful_links_service import add_useful_link, list_useful_links
from apps.api.bati_api.infrastructure.paths import (
    bind_mount_spec,
    to_container_accessible_path,
    to_user_visible_path,
)


class ProjectServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.default_workspace = self.root / "default-workspace"
        self.project_workspace = self.root / "project-workspace"
        self.default_workspace.mkdir()
        self.project_workspace.mkdir()
        self.env_patch = patch.dict(
            os.environ,
            {
                "WORKSPACE_DIR": str(self.default_workspace),
                "PROJECTS_DIR": str(self.default_workspace / "projects"),
                "PROJECTS_HOST_DIR": "",
                "HOST_MOUNT_DIR": "",
                "HOST_ROOT_DIR": "/",
            },
        )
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

        actual_gt = self.default_workspace / "projects" / "demo.gt"
        actual_json = self.default_workspace / "projects" / "demo.json"
        actual_state = self.default_workspace / "projects" / "demo.state.json"
        registry_path = self.default_workspace / "projects" / "index.json"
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
        self.assertTrue(indexed_gt.exists())
        self.assertTrue(global_json.exists())
        self.assertTrue(global_state.exists())
        self.assertIn("demo.gt", list_gt_projects())
        self.assertEqual(os.path.realpath(get_project_gt_path("demo.gt")), os.path.realpath(actual_gt))
        registry = json.loads(Path(get_project_registry_path()).read_text(encoding="utf-8"))
        self.assertEqual(registry["version"], 2)
        self.assertEqual(registry["projects"]["demo"]["gt_path"], "demo.gt")
        self.assertEqual(registry["projects"]["demo"]["state_path"], "demo.state.json")

        gt = read_gt("demo")
        self.assertEqual(gt["tbnpath"], "tbn/")
        self.assertEqual(get_tbn_dir("demo"), str(self.project_workspace / "tbn"))

    def test_project_notes_are_persisted_in_metadata(self) -> None:
        create_gt_project(self._create_project_inputs())

        note = add_project_note("demo", "Check exon 3 after BGmix.")

        notes = list_project_notes("demo")
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["id"], note["id"])
        self.assertEqual(notes[0]["text"], "Check exon 3 after BGmix.")
        metadata = get_project_metadata("demo")
        self.assertEqual(metadata["project_notes"][0]["text"], "Check exon 3 after BGmix.")

        delete_project_note("demo", note["id"])

        self.assertEqual(list_project_notes("demo"), [])
        self.assertEqual(get_project_metadata("demo")["project_notes"], [])

    def test_useful_links_are_persisted_with_nickname(self) -> None:
        link = add_useful_link("Genome Browser", "https://example.org/browser")

        self.assertEqual(link.nickname, "Genome Browser")
        self.assertEqual(link.url, "https://example.org/browser")
        self.assertEqual(list_useful_links(), [link])

    def test_useful_links_reject_duplicate_nickname_and_invalid_url(self) -> None:
        add_useful_link("Genome Browser", "https://example.org/browser")

        with self.assertRaisesRegex(ValueError, "nickname"):
            add_useful_link("genome browser", "https://example.org/other")

        with self.assertRaisesRegex(ValueError, "http:// or https://"):
            add_useful_link("Local file", "file:///tmp/example.html")

    def test_project_errors_are_logged_inside_project_logs(self) -> None:
        create_gt_project(self._create_project_inputs())

        try:
            raise RuntimeError("example failure")
        except RuntimeError as exc:
            log_path = log_project_error(
                "demo",
                context="unit.test",
                error=exc,
                details={"step": "review"},
            )

        self.assertIsNotNone(log_path)
        assert log_path is not None
        self.assertTrue(Path(log_path).exists())
        self.assertEqual(Path(log_path).parent.name, "errors")
        self.assertEqual(Path(log_path).parent.parent.name, "logs")
        payload = json.loads(Path(log_path).read_text(encoding="utf-8"))
        self.assertEqual(payload["project_name"], "demo")
        self.assertEqual(payload["context"], "unit.test")
        self.assertEqual(payload["exception_type"], "RuntimeError")
        self.assertIn("example failure", payload["traceback"])

    def test_rename_project_gene_repairs_files_and_state(self) -> None:
        create_gt_project(self._create_project_inputs())
        tbn_dir = self.project_workspace / "tbn"
        prots_dir = self.project_workspace / "prots"
        results_dir = self.project_workspace / "results"
        (tbn_dir / "geneA.tbn").write_text("geneA\n0 <--- *geneA*\n", encoding="utf-8")
        (prots_dir / "geneA.aa").write_text(">geneA\nM\n", encoding="utf-8")
        gene_dir = results_dir / "geneA_pseudo"
        gene_dir.mkdir()
        (gene_dir / "geneA.gff").write_text("ctg\tGeneTuner\texon\t1\t3\t.\t+\t0\tgeneA\n", encoding="utf-8")
        (gene_dir / "geneA.seq").write_text(">geneA\nATG\n", encoding="utf-8")

        state_path = Path(get_project_state_path("demo"))
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["genes"] = {
            "geneA": {
                "status": "accepted",
                "gene_dir": str(results_dir / "geneA"),
                "xml_path": str(results_dir / "geneA" / "geneA.xml"),
            }
        }
        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

        result = rename_project_gene("demo", "geneA", "geneA_pseudo")

        self.assertEqual(result["new_gene_name"], "geneA_pseudo")
        self.assertFalse((tbn_dir / "geneA.tbn").exists())
        self.assertTrue((tbn_dir / "geneA_pseudo.tbn").exists())
        self.assertTrue((prots_dir / "geneA_pseudo.aa").exists())
        self.assertTrue((gene_dir / "geneA_pseudo.gff").exists())
        self.assertIn("geneA_pseudo", (gene_dir / "geneA_pseudo.gff").read_text(encoding="utf-8"))
        updated_state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertIn("geneA_pseudo", updated_state["genes"])
        self.assertNotIn("geneA", updated_state["genes"])
        self.assertIn("geneA_pseudo", updated_state["genes"]["geneA_pseudo"]["xml_path"])

    def test_bsniffer_genes_use_natural_sorting(self) -> None:
        create_gt_project(self._create_project_inputs())
        tbn_dir = self.project_workspace / "tbn"
        for name in ("oryLat1_hcXA_10", "oryLat1_hcXA_2", "oryLat1_hcXA_9"):
            (tbn_dir / f"{name}.tbn").write_text(f"{name}\n", encoding="utf-8")

        genes = get_all_bsniffer_genes("demo")

        self.assertEqual([gene["name"] for gene in genes], [
            "oryLat1_hcXA_2",
            "oryLat1_hcXA_9",
            "oryLat1_hcXA_10",
        ])

    def test_registry_file_is_created_in_projects_dir(self) -> None:
        missing_workspace = self.root / "missing-default-workspace"
        with patch.dict(
            os.environ,
            {
                "WORKSPACE_DIR": str(missing_workspace),
                "PROJECTS_DIR": str(missing_workspace / "projects"),
            },
        ):
            registry_path = Path(get_project_registry_path())

            self.assertEqual(registry_path, missing_workspace / "projects" / "index.json")
            self.assertTrue((missing_workspace / "projects").exists())
            self.assertEqual(list_gt_projects(), [])
            self.assertTrue(registry_path.exists())

    def test_project_listing_repairs_stale_registry(self) -> None:
        projects_dir = self.default_workspace / "projects"
        projects_dir.mkdir()
        (projects_dir / "orphan.gt").write_text(
            "tbnpath=tbn/\nppath=prots/\ndbpath=ref.db\nbasepath=results/\n",
            encoding="utf-8",
        )
        (projects_dir / "index.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "projects": {
                        "missing": {
                            "name": "missing",
                            "workspace_root": str(self.project_workspace),
                            "gt_path": str(projects_dir / "missing.gt"),
                            "metadata_path": str(projects_dir / "missing.json"),
                            "state_path": str(projects_dir / "missing.state.json"),
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

        self.assertEqual(list_gt_projects(), ["orphan.gt"])

        registry = json.loads((projects_dir / "index.json").read_text(encoding="utf-8"))
        self.assertNotIn("missing", registry["projects"])
        self.assertIn("orphan", registry["projects"])

    def test_host_workspace_translation_supports_windows_paths(self) -> None:
        with patch.dict(
            os.environ,
            {
                "HOST_MOUNT_DIR": "/host-workspace",
                "HOST_ROOT_DIR": r"C:\Users\maria\BATI-data",
                "PROJECTS_DIR": "/bati-projects",
                "PROJECTS_HOST_DIR": r"C:\Users\maria\BATI-projects",
            },
        ):
            self.assertEqual(
                to_container_accessible_path(r"C:\Users\maria\BATI-data\inputs"),
                "/host-workspace/inputs",
            )
            self.assertEqual(
                to_user_visible_path("/host-workspace/inputs"),
                r"C:\Users\maria\BATI-data\inputs",
            )
            self.assertEqual(
                bind_mount_spec("/bati-projects/demo.gt")[1],
                r"C:\Users\maria\BATI-projects\demo.gt",
            )

    def test_host_workspace_translation_supports_macos_home_mounts(self) -> None:
        with patch.dict(
            os.environ,
            {
                "HOST_MOUNT_DIR": "/host-workspace",
                "HOST_ROOT_DIR": "/Users/maria",
                "PROJECTS_DIR": "/bati-projects",
                "PROJECTS_HOST_DIR": "/Users/maria/BATI/bati-projects",
            },
        ):
            self.assertEqual(
                to_container_accessible_path("/Users/maria/Documents/BATI-data/inputs"),
                "/host-workspace/Documents/BATI-data/inputs",
            )
            self.assertEqual(
                to_user_visible_path("/host-workspace/Documents/BATI-data/inputs"),
                "/Users/maria/Documents/BATI-data/inputs",
            )
            self.assertEqual(
                bind_mount_spec("/bati-projects/demo.gt")[1],
                "/Users/maria/BATI/bati-projects/demo.gt",
            )
            self.assertEqual(
                bind_mount_spec("/host-workspace/Documents/BATI-data/ref.fa")[1],
                "/Users/maria/Documents/BATI-data/ref.fa",
            )

    def test_create_project_accepts_windows_paths_from_mapped_workspace(self) -> None:
        mount_root = self.root / "host-workspace"
        projects_dir = self.root / "bati-projects"
        for dirname in ("results", "tbn", "prots"):
            (mount_root / dirname).mkdir(parents=True, exist_ok=True)
        db_path = mount_root / "ref.db"
        db_path.write_text("db\n", encoding="utf-8")

        with patch.dict(
            os.environ,
            {
                "WORKSPACE_DIR": str(mount_root),
                "PROJECTS_DIR": str(projects_dir),
                "PROJECTS_HOST_DIR": r"C:\Users\maria\BATI-projects",
                "HOST_MOUNT_DIR": str(mount_root),
                "HOST_ROOT_DIR": r"C:\Users\maria\BATI-data",
            },
        ):
            result = create_gt_project(
                ProjectCreateInput(
                    project_name="win_demo",
                    workspace_root=r"C:\Users\maria\BATI-data",
                    results_path=r"C:\Users\maria\BATI-data\results",
                    tbn_path=r"C:\Users\maria\BATI-data\tbn",
                    prots_path=r"C:\Users\maria\BATI-data\prots",
                    aa_ext="aa",
                    nucs_path="",
                    nt_ext="nt",
                    dbpath=r"C:\Users\maria\BATI-data\ref.db",
                )
            )

            gt_text = Path(result["gt_path"]).read_text(encoding="utf-8")
            self.assertIn("basepath=results/", gt_text)
            self.assertIn("dbpath=ref.db", gt_text)
            self.assertEqual(
                get_project_metadata("win_demo")["workspace_root"],
                r"C:\Users\maria\BATI-data",
            )

    def test_file_browser_stops_at_mapped_windows_workspace_root(self) -> None:
        mount_root = self.root / "host-workspace"
        projects_dir = self.root / "bati-projects"
        inputs_dir = mount_root / "inputs"
        inputs_dir.mkdir(parents=True, exist_ok=True)

        with patch.dict(
            os.environ,
            {
                "WORKSPACE_DIR": str(mount_root),
                "PROJECTS_DIR": str(projects_dir),
                "PROJECTS_HOST_DIR": r"C:\Users\maria\BATI-projects",
                "HOST_MOUNT_DIR": str(mount_root),
                "HOST_ROOT_DIR": r"C:\Users\maria\BATI-data",
            },
        ):
            root_listing = list_directory(None)
            child_listing = list_directory(r"C:\Users\maria\BATI-data\inputs")

            self.assertEqual(root_listing["current_path"], r"C:\Users\maria\BATI-data")
            self.assertIsNone(root_listing["parent_path"])
            self.assertEqual(child_listing["current_path"], r"C:\Users\maria\BATI-data\inputs")
            self.assertEqual(child_listing["parent_path"], r"C:\Users\maria\BATI-data")

            with self.assertRaises(PermissionError):
                list_directory("/")

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks are not supported on this platform")
    def test_project_creation_tracks_workspace_symlink_targets_as_external_mounts(self) -> None:
        for dirname in ("results", "tbn", "prots"):
            (self.project_workspace / dirname).mkdir()
        external_genomes = self.root / "external-genomes"
        external_genomes.mkdir()
        real_db = external_genomes / "huge_ref.fa"
        real_db.write_text(">ref\nACGT\n", encoding="utf-8")
        db_link = self.project_workspace / "ref.fa"
        os.symlink(real_db, db_link)

        result = create_gt_project(
            ProjectCreateInput(
                project_name="symlink_demo",
                workspace_root=str(self.project_workspace),
                results_path=str(self.project_workspace / "results"),
                tbn_path=str(self.project_workspace / "tbn"),
                prots_path=str(self.project_workspace / "prots"),
                aa_ext="aa",
                nucs_path="",
                nt_ext="nt",
                dbpath=str(db_link),
            )
        )

        gt_text = Path(result["gt_path"]).read_text(encoding="utf-8")
        self.assertIn("dbpath=ref.fa", gt_text)
        self.assertEqual(result["external_links"], {"ref.fa": str(real_db)})
        self.assertEqual(_external_mount_destination("ref.fa"), "/home/test/project-workspace/ref.fa")

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks are not supported on this platform")
    def test_genome_outside_workspace_links_its_whole_folder(self) -> None:
        for dirname in ("results", "tbn", "prots"):
            (self.project_workspace / dirname).mkdir()
        genome_dir = self.root / "genomes"
        genome_dir.mkdir()
        genome = genome_dir / "huso.fna"
        genome.write_text(">chr1\nACGT\n", encoding="utf-8")
        (genome_dir / "huso.fna.nsq").write_text("index\n", encoding="utf-8")

        result = create_gt_project(
            ProjectCreateInput(
                project_name="external_genome",
                workspace_root=str(self.project_workspace),
                results_path=str(self.project_workspace / "results"),
                tbn_path=str(self.project_workspace / "tbn"),
                prots_path=str(self.project_workspace / "prots"),
                aa_ext="aa",
                nucs_path="",
                nt_ext="nt",
                dbpath=str(genome),
            )
        )

        gt = read_gt("external_genome")
        link_key, link_target = next(iter(result["external_links"].items()))
        self.assertEqual(os.path.realpath(link_target), os.path.realpath(genome_dir))
        self.assertEqual(gt["dbpath"], f"{link_key}/huso.fna")
        # Existing BLAST indexes next to the genome are visible through the link.
        projects_dir = self.default_workspace / "projects"
        linked = projects_dir / link_key.removeprefix("projects/")
        self.assertTrue((linked / "huso.fna.nsq").exists())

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
        external_projects = self.default_workspace / "projects"
        default_projects = self.default_workspace / "projects"
        external_projects.mkdir()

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
        self.assertTrue((default_projects / "external.gt").exists())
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

    def test_bgmix_output_is_copied_to_project_results_folder(self) -> None:
        create_gt_project(self._create_project_inputs())
        generated_path = self.project_workspace / "projects" / "demo" / "blast_summary.html"
        generated_path.parent.mkdir(parents=True, exist_ok=True)
        generated_path.write_text("<html>generated</html>", encoding="utf-8")

        stored_path = _copy_bgmix_output_to_results("demo", str(generated_path))

        expected_path = self.project_workspace / "results" / "blast_summary.html"
        self.assertEqual(stored_path, str(expected_path))
        self.assertEqual(expected_path.read_text(encoding="utf-8"), "<html>generated</html>")
        self.assertEqual(_find_blast_summary_path("demo"), str(expected_path))

    def test_bgmix_output_is_copied_without_web_annotations(self) -> None:
        create_gt_project(self._create_project_inputs())
        state_path = Path(get_project_state_path("demo"))
        state_path.write_text(
            json.dumps(
                {
                    "project_name": "demo",
                    "genes": {
                        "gene1": {
                            "status": "accepted",
                            "combination_hits": [3],
                            "contig_tbn": "chr1",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        generated_html = (
            '<html><style>  .exon{\n    background-color: #ffff88;\n  }</style>'
            '<div id="h_3chr1" class="exon">3  --&gt;  query <br /></div></html>'
        )
        generated_path = self.project_workspace / "projects" / "demo" / "blast_summary.html"
        generated_path.parent.mkdir(parents=True, exist_ok=True)
        generated_path.write_text(generated_html, encoding="utf-8")

        stored_path = _copy_bgmix_output_to_results("demo", str(generated_path))

        self.assertIsNotNone(stored_path)
        self.assertEqual(Path(stored_path).read_text(encoding="utf-8"), generated_html)

    @patch("subprocess.run")
    def test_bgmix_container_copy_rejects_stale_root_summary(self, subprocess_run) -> None:
        create_gt_project(self._create_project_inputs())
        subprocess_run.side_effect = [
            Mock(returncode=0),
            Mock(returncode=0, stdout="100\n"),
        ]

        stored_path = _copy_bgmix_output_from_container("demo", "container", started_at=200)

        self.assertIsNone(stored_path)
        self.assertEqual(subprocess_run.call_count, 2)

    def test_bgmix_header_normalization_joins_wrapped_blast_subjects(self) -> None:
        blast_text = (
            ">NC_088830.1 Poecilia reticulata chromosome 1, P_reticulata-male-v2, \n"
            "whole genome shotgun sequence\n"
            "Length=34604865\n\n"
            " Score = 257 bits\n"
        )

        normalized = _join_wrapped_blast_headers(blast_text)

        self.assertIn(
            ">NC_088830.1 Poecilia reticulata chromosome 1, P_reticulata-male-v2, whole genome shotgun sequence\n",
            normalized,
        )
        self.assertNotIn("P_reticulata-male-v2, \nwhole genome shotgun sequence", normalized)

    @patch("subprocess.run")
    @patch("apps.api.bati_api.services.summary_service.exec_prefix")
    def test_run_project_summary_moves_summary_txt_to_results_folder(
        self,
        docker_exec_base_cmd,
        subprocess_run,
    ) -> None:
        create_gt_project(self._create_project_inputs())
        (self.project_workspace / "results" / "summary.txt").write_text("ok\n", encoding="utf-8")
        docker_exec_base_cmd.return_value = ["docker", "exec", "-i", "-w", "/home/test/workspace", "container"]
        subprocess_run.return_value.returncode = 0
        subprocess_run.return_value.stdout = "Done!"
        subprocess_run.return_value.stderr = ""

        result = run_project_summary("demo")

        shell_command = subprocess_run.call_args.args[0][-1]
        self.assertEqual(result["status"], "success")
        self.assertIn("perl /home/blib/lib/vBIO/summary.pl /home/test/workspace/projects/demo.gt", shell_command)
        self.assertIn("mv -f summary.txt /home/test/workspace/results/summary.txt", shell_command)
        self.assertNotIn("cd /home/test/workspace/results", shell_command)

    @patch("subprocess.run")
    @patch("apps.api.bati_api.services.summary_service.exec_prefix")
    def test_run_project_summary_errors_when_summary_txt_is_missing(
        self,
        docker_exec_base_cmd,
        subprocess_run,
    ) -> None:
        create_gt_project(self._create_project_inputs())
        docker_exec_base_cmd.return_value = ["docker", "exec", "-i", "-w", "/home/test/workspace", "container"]
        subprocess_run.return_value.returncode = 0
        subprocess_run.return_value.stdout = "Done!"
        subprocess_run.return_value.stderr = ""

        result = run_project_summary("demo")

        self.assertEqual(result["status"], "error")
        self.assertIn("summary.txt was not created", result["message"])


if __name__ == "__main__":
    unittest.main()
