from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException

from apps.api.bati_api.routes.common import http_error
from apps.api.bati_api.services import bsniffer_service, genetuner_service
from apps.api.bati_api.services.ensembl_import_service import species_prefix

BSNIFFER_SCREEN = """
a01h_bace
Contig: a01h_bace2.tbn
Combination: 0
Raw score: 1136
1, 3, 4, 5
"""


class BSnifferServiceTests(unittest.TestCase):
    def test_parse_screen(self) -> None:
        state = bsniffer_service.parse_bsniffer_stdout(BSNIFFER_SCREEN)
        self.assertEqual(state["gene"], "a01h_bace")
        self.assertEqual(state["contig"], "a01h_bace2.tbn")
        self.assertEqual(state["combination"], 0)
        self.assertEqual(state["raw_score"], "1136")
        self.assertEqual(state["combination_hits"], [1, 3, 4, 5])
        self.assertIsNone(bsniffer_service.parse_bsniffer_stdout("Loading...")["gene"])

    def _session(self, alive: bool):
        return SimpleNamespace(transcript=BSNIFFER_SCREEN, process=Mock(isalive=Mock(return_value=alive)))

    def test_unknown_action_is_rejected_before_sending(self) -> None:
        with patch.object(bsniffer_service, "get_bsniffer_session", return_value=self._session(True)), \
             patch.object(bsniffer_service, "send_bsniffer_action") as send:
            with self.assertRaises(ValueError):
                bsniffer_service.apply_action("p", "s1", "explode")
            with self.assertRaises(ValueError):
                bsniffer_service.apply_action("p", "s1", "enter_manually", manual_combination="")
        send.assert_not_called()

    def test_accept_records_what_was_on_screen_and_reports_finished_gene(self) -> None:
        with patch.object(bsniffer_service, "get_bsniffer_session", return_value=self._session(False)), \
             patch.object(bsniffer_service, "send_bsniffer_action") as send, \
             patch.object(bsniffer_service, "record_bsniffer_acceptance") as record, \
             patch.object(bsniffer_service, "stop_bsniffer_session") as stop:
            outcome = bsniffer_service.apply_action("p", "s1", "enter_manually", manual_combination="2-5, 7")

        send.assert_called_once_with("s1", "6", manual_combination="2-5, 7")
        record.assert_called_once()
        self.assertEqual(record.call_args.kwargs["combination_hits"], [2, 5, 7])
        self.assertEqual(record.call_args.kwargs["contig_tbn"], "a01h_bace2.tbn")
        stop.assert_called_once_with("s1")
        self.assertEqual((outcome.finished_gene, outcome.verb), ("a01h_bace", "Accepted"))

    def test_navigation_keeps_session_open(self) -> None:
        with patch.object(bsniffer_service, "get_bsniffer_session", return_value=self._session(True)), \
             patch.object(bsniffer_service, "send_bsniffer_action") as send, \
             patch.object(bsniffer_service, "record_bsniffer_acceptance") as record:
            outcome = bsniffer_service.apply_action("p", "s1", "next_combination")
        send.assert_called_once_with("s1", "3", manual_combination=None)
        record.assert_not_called()
        self.assertIsNone(outcome.finished_gene)

    def test_gene_without_hits_is_marked_and_skipped(self) -> None:
        with patch.object(bsniffer_service, "start_bsniffer_session", side_effect=ValueError("NO_HITS_FOUND: x")), \
             patch.object(bsniffer_service, "load_project_metadata", return_value=None), \
             patch.object(bsniffer_service, "mark_gene_no_hits") as mark:
            self.assertIsNone(bsniffer_service.open_gene("p", "p.gt", "geneA"))
        mark.assert_called_once_with("p", "geneA")


class GeneTunerChoiceTests(unittest.TestCase):
    def _choose(self, genes: dict, requested=None):
        with patch.object(genetuner_service, "get_project_state", return_value={"genes": genes}):
            return genetuner_service.choose_gene("p", requested)

    def test_choice_rules(self) -> None:
        ready = {"ready_for_genetuner": True}
        self.assertIsNone(self._choose({}).gene)
        self.assertEqual(self._choose({"a": ready}).gene, "a")
        two = {"a": ready, "b": ready}
        self.assertTrue(self._choose(two).needs_user_choice)
        self.assertEqual(self._choose(two, "b").gene, "b")
        self.assertEqual(self._choose({"a": ready, "b": {**ready, "genetuner_draft": {"x": 1}}}).gene, "b")
        self.assertIsNone(self._choose({"a": {**ready, "genetuner_completed": True}}).gene)


class TbexJobTests(unittest.TestCase):
    def test_several_projects_can_run_tbex_at_once(self) -> None:
        from apps.api.bati_api.services import tbex_service

        with patch.dict(tbex_service._tbex_jobs, clear=True), \
             patch.object(tbex_service.threading, "Thread") as thread:
            self.assertEqual(tbex_service.start_tbex_job("p__a", "p__a.gt")["status"], "running")
            self.assertEqual(tbex_service.start_tbex_job("p__b", "p__b.gt")["status"], "running")
            self.assertEqual(thread.call_count, 2)
            self.assertTrue(tbex_service.is_tbex_running("p__a"))
            self.assertTrue(tbex_service.is_tbex_running("p__b"))
            # The same project is not started twice.
            self.assertIn("already running", tbex_service.start_tbex_job("p__a", "p__a.gt")["message"])
            self.assertEqual(thread.call_count, 2)


class SmallHelpersTests(unittest.TestCase):
    def test_species_prefix(self) -> None:
        self.assertEqual(species_prefix("homo_sapiens"), "hsa")
        self.assertEqual(species_prefix("Danio_rerio"), "dre")
        self.assertEqual(species_prefix("ab"), "ab")

    def test_http_error_mapping(self) -> None:
        cases = [
            (ValueError("bad"), 400),
            (PermissionError("no"), 403),
            (FileNotFoundError("missing"), 404),
            (KeyError("unknown session"), 404),
            (FileExistsError("dup"), 409),
            (RuntimeError("boom"), 500),
        ]
        for exc, status in cases:
            with self.subTest(exc=exc):
                err = http_error(exc)
                self.assertIsInstance(err, HTTPException)
                self.assertEqual(err.status_code, status)
        self.assertEqual(http_error(KeyError("unknown session")).detail, "unknown session")


if __name__ == "__main__":
    unittest.main()
