#!/usr/bin/env python3
"""Combine .aa files from one BATI project results folder into one FASTA."""

from __future__ import annotations

import argparse
import re
from pathlib import Path


def natural_key(path: Path) -> list[object]:
    parts = re.split(r"(\d+)", path.as_posix())
    return [int(part) if part.isdigit() else part.lower() for part in parts]


def fasta_records(path: Path) -> list[str]:
    lines = [line.strip() for line in path.read_text().splitlines() if line.strip()]
    if not lines:
        return []

    if lines[0].startswith(">"):
        return ["\n".join(lines)]

    return [f">{path.stem}\n" + "\n".join(lines)]


def combine_results(project: str, workspace: Path, output: str) -> Path:
    results_dir = workspace / project / "results"
    if not results_dir.is_dir():
        raise SystemExit(f"Results folder not found: {results_dir}")

    output_path = results_dir / output
    aa_files = sorted(
        (
            path
            for path in results_dir.rglob("*.aa")
            if path.resolve() != output_path.resolve()
        ),
        key=natural_key,
    )

    if not aa_files:
        raise SystemExit(f"No .aa files found under: {results_dir}")

    records: list[str] = []
    for aa_file in aa_files:
        records.extend(fasta_records(aa_file))

    output_path.write_text("\n\n".join(records) + "\n")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Combine all .aa files in workspace/<project>/results into a FASTA file."
    )
    parser.add_argument("project", help="Project folder name, e.g. estur_perf_human")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "workspace",
        help="Workspace folder containing project folders.",
    )
    parser.add_argument(
        "--output",
        default="combined_results.fasta",
        help="Output filename inside the project's results folder.",
    )
    args = parser.parse_args()

    output_path = combine_results(args.project, args.workspace, args.output)
    print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
