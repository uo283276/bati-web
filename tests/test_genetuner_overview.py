"""GeneTuner overview helpers (scripts/genetuner_overview.js), run with Node."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "genetuner_overview.js"

# Exon 1 (internal 2-13) and exon 2 (417-425) are given out of order, as the
# Perl hash keys may be; the contig is on the minus strand.
STATE = {
    "full_seq": "ccatgaaatttgggtaa" + "c" * 400 + "ATGCCCTAG",
    "strand": -1,
    "contig": {"chr": "c1", "from": 1000, "to": 2000},
    "current_position": 0,
    "exons": [
        {"index": 1, "from": 417, "to": 425, "warnings": ["Large extension until stop codon"]},
        {"index": 0, "from": 2, "to": 13, "warnings": []},
        {"index": 2, "from": 300, "to": 305, "warnings": ["Query does not start at 1"]},
    ],
    "tblastn_hits": [{"from": 2, "to": 13}],
}


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class GeneTunerOverviewTests(unittest.TestCase):
    def run_js(self, body: str, state: dict | None = None):
        program = (
            f"const o = require({json.dumps(str(SCRIPT))});\n"
            f"const state = {json.dumps(state or STATE)};\n"
            f"console.log(JSON.stringify((() => {{ {body} }})()));"
        )
        result = subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def test_exons_are_numbered_in_gene_order(self) -> None:
        self.assertEqual(
            self.run_js("return o.sortedExons(state).map(e => [e.number, e.index]);"),
            [[1, 0], [2, 2], [3, 1]],
        )

    def test_warning_navigation_moves_between_flagged_exons_and_wraps(self) -> None:
        body = """
          const at = pos => ({...state, current_position: pos});
          const n = (pos, dir) => o.findWarningExon(at(pos), dir).number;
          return [n(0, 1), n(0, -1), n(302, 1), n(302, -1), n(420, 1), n(420, -1)];
        """
        # From the start: next is exon 2, previous wraps to exon 3. Inside an
        # exon, that exon is the current one.
        self.assertEqual(self.run_js(body), [2, 3, 3, 3, 2, 2])

    def test_no_warnings_means_nothing_to_visit(self) -> None:
        state = {**STATE, "exons": [{**e, "warnings": []} for e in STATE["exons"]]}
        self.assertIsNone(self.run_js("return o.findWarningExon(state, 1);", state))

    def test_coding_frame_carries_the_phase_across_exons(self) -> None:
        # Exon 1 is 12 bp (4 codons); exon 2 (6 bp) starts in phase 0 too, and
        # exon 3 then starts in phase 0 again: 12 + 6 = 18.
        codons = self.run_js("return [...o.codingCodons(state)];")
        self.assertEqual(codons[:4], [[2, "M"], [5, "K"], [8, "F"], [11, "G"]])
        self.assertEqual(codons[-3:], [[417, "M"], [420, "P"], [423, "*"]])

    def test_map_shows_warnings_and_folds_long_stretches_without_exons(self) -> None:
        html = self.run_js("return o.buildMapHtml(state, {});")
        self.assertIn("Exon 3: Large extension until stop codon", html)
        self.assertIn("Exon 2: Query does not start at 1", html)
        self.assertIn('id="gt-map-exon-1"', html)
        self.assertIn("without exons hidden", html)
        # Minus strand: the first line starts at contig.to.
        self.assertIn(" " * 6 + "2000 ---------+", html)

        unfolded = self.run_js("return o.buildMapHtml(state, {foldIntrons: false});")
        self.assertNotIn("without exons hidden", unfolded)
        self.assertEqual(unfolded.count('class="gt-map-line"'), 8)  # 426 bp / 60

    def test_strip_marks_exons_with_warnings(self) -> None:
        html = self.run_js("return o.buildStripHtml(state, {start: 0, end: 100});")
        self.assertEqual(html.count("gt-strip-exon has-warning"), 2)
        self.assertIn("gt-strip-window", html)
        self.assertIn('data-jump="417"', html)


if __name__ == "__main__":
    unittest.main()
