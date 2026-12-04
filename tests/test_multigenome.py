"""Multi-genome projects: one BATI project per genome, grouped in index.json."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.api.bati_api.routes.projects import add_genome_route, create_project_route
from apps.api.bati_api.services import multigenome_service
from apps.api.bati_api.services.bsniffer_service import next_pending_gene
from apps.api.bati_api.services.gene_service import add_gene_copy, rename_project_gene
from apps.api.bati_api.services.genetuner_service import ready_genes_by_genome
from apps.api.bati_api.services.gt_service import read_gt
from apps.api.bati_api.services.multigenome_service import (
    GenomeInput,
    MultiGenomeCreateInput,
    add_genome,
    build_copy_table,
    create_multigenome_project,
    display_name,
    gene_root,
    group_genomes,
)
from apps.api.bati_api.services.overview_service import list_home_entries
from apps.api.bati_api.services.project_registry import get_group_record, get_project_record, list_gt_projects
from apps.api.bati_api.services.project_service import ProjectCreateInput, create_gt_project
from apps.api.bati_api.services.project_state_service import mark_gene_skipped, record_bsniffer_acceptance


class MultiGenomeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        base = Path(self.tempdir.name)
        self.ws = base / "ws"
        self.external = base / "other-disk" / "guppy"
        for folder in (self.ws / "queries", self.ws / "nucs", self.ws / "estur" / "ref_gen", self.external):
            folder.mkdir(parents=True)
        (self.ws / "queries" / "hsa_PRF1.aa").write_text(">p\nMK\n")
        (self.ws / "queries" / "hsa_GZMB.aa").write_text(">g\nMK\n")
        (self.ws / "queries" / "notes.txt").write_text("not a protein\n")
        (self.ws / "nucs" / "hsa_PRF1.seq").write_text(">n\nATG\n")
        (self.ws / "estur" / "ref_gen" / "huso.fna").write_text(">c1\nACGT\n")
        (self.external / "guppy.fna").write_text(">c1\nACGT\n")
        self.env = patch.dict(os.environ, {
            "WORKSPACE_DIR": str(self.ws),
            "PROJECTS_DIR": str(base / "projects"),
            "PROJECTS_HOST_DIR": "",
            "HOST_MOUNT_DIR": "",
            "HOST_ROOT_DIR": "/",
        })
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.tempdir.cleanup()

    def _create(self, name: str = "perf", genomes=None) -> dict:
        genomes = genomes or (
            GenomeInput("estur", str(self.ws / "estur" / "ref_gen" / "huso.fna")),
            GenomeInput("guppy", str(self.external / "guppy.fna")),
        )
        return create_multigenome_project(MultiGenomeCreateInput(
            project_name=name, workspace_root=str(self.ws), prots_path=str(self.ws / "queries"),
            nucs_path=str(self.ws / "nucs"), aa_ext="aa", nt_ext="seq", genomes=tuple(genomes),
        ))

    def _add_tbn(self, label: str, gene: str) -> None:
        (self.ws / label / "tbn" / f"{gene}.tbn").write_text(">c1\n1 ---> hit\n")

    # ── creation ────────────────────────────────────────────────────────────

    def test_each_genome_is_a_bati_project_with_its_own_folders(self) -> None:
        group = self._create()

        self.assertEqual([g["project"] for g in group["genomes"]], ["perf__estur", "perf__guppy"])
        self.assertEqual(get_group_record("perf")["genomes"], group["genomes"])
        self.assertEqual(list_gt_projects(), ["perf__estur.gt", "perf__guppy.gt"])

        estur = read_gt("perf__estur")
        self.assertEqual(estur["ppath"], "estur/prots/")
        self.assertEqual(estur["tbnpath"], "estur/tbn/")
        self.assertEqual(estur["basepath"], "estur/results/")
        self.assertEqual(estur["npath"], "estur/seqs/")
        self.assertEqual(estur["dbpath"], "estur/ref_gen/huso.fna")
        # A genome outside the workspace root is linked like in single projects.
        self.assertTrue(read_gt("perf__guppy")["dbpath"].startswith("projects/perf__guppy/guppy_"))

        for label in ("estur", "guppy"):
            self.assertEqual(sorted(os.listdir(self.ws / label / "prots")), ["hsa_GZMB.aa", "hsa_PRF1.aa"])
            self.assertEqual(os.listdir(self.ws / label / "seqs"), ["hsa_PRF1.seq"])
            self.assertTrue((self.ws / label / "tbn").is_dir())
            self.assertTrue((self.ws / label / "results").is_dir())

    def test_validation_happens_before_anything_is_written(self) -> None:
        huso = str(self.ws / "estur" / "ref_gen" / "huso.fna")
        cases = {
            "twice": (GenomeInput("a", huso), GenomeInput("A", huso)),
            "not found": (GenomeInput("a", str(self.ws / "missing.fna")),),
            "Invalid genome name": (GenomeInput("bad name", huso),),
            "cannot contain": (GenomeInput("a__b", huso),),
        }
        for message, genomes in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self._create(genomes=genomes)
        empty = self.ws / "empty"
        empty.mkdir()
        with self.assertRaisesRegex(ValueError, "No .aa files"):
            create_multigenome_project(MultiGenomeCreateInput(
                "perf", str(self.ws), str(empty), "", "aa", "seq", (GenomeInput("a", huso),)))
        with self.assertRaisesRegex(ValueError, "at least one genome"):
            create_multigenome_project(MultiGenomeCreateInput(
                "perf", str(self.ws), str(self.ws / "queries"), "", "aa", "seq", ()))
        self.assertEqual(list_gt_projects(), [])
        self.assertFalse((self.ws / "a").exists())

    def test_names_cannot_clash_with_single_projects(self) -> None:
        (self.ws / "results").mkdir()
        (self.ws / "tbn").mkdir()
        create_gt_project(ProjectCreateInput(
            "perf", str(self.ws), str(self.ws / "results"), str(self.ws / "tbn"), str(self.ws / "queries"),
            "aa", "", "seq", str(self.ws / "estur" / "ref_gen" / "huso.fna")))
        with self.assertRaises(FileExistsError):
            self._create("perf")
        self._create("other")
        with self.assertRaises(FileExistsError):
            create_gt_project(ProjectCreateInput(
                "other", str(self.ws), str(self.ws / "results"), str(self.ws / "tbn"), str(self.ws / "queries"),
                "aa", "", "seq", str(self.ws / "estur" / "ref_gen" / "huso.fna")))

    def test_failure_halfway_removes_the_genomes_already_created(self) -> None:
        real = multigenome_service.create_gt_project
        calls = []

        def fail_on_second(data):
            calls.append(data.project_name)
            if len(calls) == 2:
                raise ValueError("boom")
            return real(data)

        with patch.object(multigenome_service, "create_gt_project", side_effect=fail_on_second), \
             self.assertRaisesRegex(ValueError, "boom"):
            self._create()
        self.assertIsNone(get_group_record("perf"))
        self.assertIsNone(get_project_record("perf__estur"))
        self.assertFalse((self.ws / "guppy").exists())
        self.assertFalse((self.ws / "estur" / "prots").exists())
        self.assertTrue((self.ws / "estur" / "ref_gen" / "huso.fna").exists())  # user data untouched

    # ── genomes are independent ─────────────────────────────────────────────

    def test_gene_copies_stay_in_their_genome_and_new_genomes_start_clean(self) -> None:
        self._create()
        self._add_tbn("estur", "hsa_PRF1")
        self.assertEqual(add_gene_copy("perf__estur", "hsa_PRF1"), "hsa_PRF1_2")
        self.assertIn("hsa_PRF1_2.aa", os.listdir(self.ws / "estur" / "prots"))
        self.assertNotIn("hsa_PRF1_2.aa", os.listdir(self.ws / "guppy" / "prots"))
        self.assertNotIn("hsa_PRF1_2.aa", os.listdir(self.ws / "queries"))

        other = self.ws / "turq.fna"
        other.write_text(">c\nA\n")
        self.assertEqual(add_genome("perf", GenomeInput("turq", str(other))), "perf__turq")
        self.assertEqual(sorted(os.listdir(self.ws / "turq" / "prots")), ["hsa_GZMB.aa", "hsa_PRF1.aa"])
        self.assertEqual([g["label"] for g in group_genomes("perf__turq")], ["estur", "guppy", "turq"])
        with self.assertRaises(FileExistsError):
            add_genome("perf", GenomeInput("TURQ", str(other)))

    def test_rename_only_touches_its_own_genome(self) -> None:
        self._create()
        self._add_tbn("estur", "hsa_PRF1")
        self._add_tbn("guppy", "hsa_PRF1")
        rename_project_gene("perf__estur", "hsa_PRF1", "hsa_PRF1a")

        self.assertEqual(sorted(os.listdir(self.ws / "estur" / "prots")), ["hsa_GZMB.aa", "hsa_PRF1a.aa"])
        self.assertEqual(os.listdir(self.ws / "estur" / "tbn"), ["hsa_PRF1a.tbn"])
        self.assertEqual(sorted(os.listdir(self.ws / "guppy" / "prots")), ["hsa_GZMB.aa", "hsa_PRF1.aa"])
        self.assertEqual(os.listdir(self.ws / "guppy" / "tbn"), ["hsa_PRF1.tbn"])
        self.assertIn("hsa_PRF1.aa", os.listdir(self.ws / "queries"))  # original untouched

    # ── navigation and home page ────────────────────────────────────────────

    def test_navigation_moves_on_to_the_next_genome(self) -> None:
        self._create()
        self._add_tbn("estur", "hsa_PRF1")
        self._add_tbn("guppy", "hsa_PRF1")
        self._add_tbn("guppy", "hsa_GZMB")

        self.assertEqual(next_pending_gene("perf__estur"), ("perf__estur", "hsa_PRF1"))
        mark_gene_skipped("perf__estur", "hsa_PRF1")
        self.assertEqual(next_pending_gene("perf__estur"), ("perf__guppy", "hsa_GZMB"))
        self.assertEqual(display_name("perf__guppy"), "perf · guppy")

        record_bsniffer_acceptance("perf__guppy", "hsa_PRF1", selected_combination=0, combination_hits=[1],
                                   raw_score="10", contig_tbn="c1")
        sections = ready_genes_by_genome("perf__estur")
        self.assertEqual([(s["label"], s["current"]) for s in sections], [("estur", True), ("guppy", False)])
        self.assertEqual([g["name"] for g in sections[1]["genes"]], ["hsa_PRF1"])

    def test_home_page_groups_genome_cards_and_counts_copies(self) -> None:
        self._create()
        self._add_tbn("estur", "hsa_PRF1")
        self._add_tbn("guppy", "hsa_PRF1")
        add_gene_copy("perf__guppy", "hsa_PRF1")
        record_bsniffer_acceptance("perf__guppy", "hsa_PRF1_2", selected_combination=0, combination_hits=[1],
                                   raw_score="10", contig_tbn="c1")

        entries = list_home_entries()
        self.assertEqual([(e["kind"], e["name"]) for e in entries], [("group", "perf")])
        group = entries[0]
        self.assertEqual([card["genome"] for card in group["genomes"]], ["estur", "guppy"])
        self.assertEqual(group["copies"]["genomes"], ["estur", "guppy"])
        row = group["copies"]["rows"][0]
        self.assertEqual(row["gene"], "hsa_PRF1")
        self.assertEqual([(c["accepted"], c["total"]) for c in row["cells"]], [(0, 1), (1, 2)])

    def test_bgmix_does_not_run_twice_in_the_same_workspace(self) -> None:
        from apps.api.bati_api.services import bgmix_service

        self._create()
        with patch.dict(bgmix_service._bgmix_jobs, {"s1": {"project_name": "perf__estur", "status": "running"}}), \
             patch.object(bgmix_service, "start_bgmix_session") as start, \
             self.assertRaisesRegex(ValueError, "already running for perf__estur"):
            bgmix_service.start_bgmix_job("perf__guppy", "perf__guppy.gt")
        start.assert_not_called()

    # ── routes ──────────────────────────────────────────────────────────────

    def test_routes_create_a_group_and_add_a_genome(self) -> None:
        response = create_project_route(
            project_name="viaweb", workspace_root=str(self.ws), aa_ext="aa", nt_ext="seq",
            sequence_mode="upload", genome_mode="multi", results_path="", tbn_path="", dbpath="",
            genome_labels=["estur", "", "guppy"],
            genome_paths=[str(self.ws / "estur" / "ref_gen" / "huso.fna"), "", str(self.external / "guppy.fna")],
            prots_path=str(self.ws / "queries"), nucs_path="", ensembl_species="", ensembl_genes="",
            ensembl_prots_path="", ensembl_nucs_path="",
        )
        self.assertEqual(response.headers["location"], "/")
        self.assertEqual([g["label"] for g in get_group_record("viaweb")["genomes"]], ["estur", "guppy"])

        bad = add_genome_route("viaweb", genome_labels="turq", genome_paths=str(self.ws / "missing.fna"))
        self.assertIn("/groups/viaweb/genomes/new?error=", bad.headers["location"])
        other = self.ws / "turq.fna"
        other.write_text(">c\nA\n")
        add_genome_route("viaweb", genome_labels="turq", genome_paths=str(other))
        self.assertEqual(len(get_group_record("viaweb")["genomes"]), 3)


class CopyTableTests(unittest.TestCase):
    def test_gene_root_uses_known_duplicates_only(self) -> None:
        self.assertEqual(gene_root("hsa_PRF1_3", {"hsa_PRF1"}), "hsa_PRF1")
        self.assertEqual(gene_root("hsa_PRF1_3", set()), "hsa_PRF1_3")
        self.assertEqual(gene_root("hsa_PRF1_x", {"hsa_PRF1"}), "hsa_PRF1_x")
        self.assertEqual(gene_root("a_b_2", {"a", "a_b"}), "a_b")

    def test_table_counts_by_query_gene(self) -> None:
        table = build_copy_table([
            {"label": "estur", "genes": [{"name": "g1", "status": "accepted"}, {"name": "g10", "status": "pending"}],
             "duplicate_roots": []},
            {"label": "guppy", "genes": [{"name": "g1", "status": "accepted", "genetuner_completed": True},
                                         {"name": "g1_2", "status": "skipped"}],
             "duplicate_roots": ["g1"]},
        ])
        self.assertEqual(table["genomes"], ["estur", "guppy"])
        self.assertEqual([r["gene"] for r in table["rows"]], ["g1", "g10"])
        self.assertEqual(table["rows"][0]["cells"], [
            {"total": 1, "accepted": 1, "completed": 0},
            {"total": 2, "accepted": 1, "completed": 1},
        ])
        self.assertEqual(table["rows"][1]["cells"][1], {"total": 0, "accepted": 0, "completed": 0})


if __name__ == "__main__":
    unittest.main()
