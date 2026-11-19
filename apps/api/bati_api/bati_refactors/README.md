# Patched BATI scripts

BATI Web runs the BATI tools exactly as shipped in the `BATI_IMAGE`
(`mohingudino/bati:multiv3` by default), with a single exception:
**`genetuner`**. The file in this folder is copied over
`/usr/local/bin/genetuner` in each BATI container before GeneTuner runs
(see `services/bati_runner.py`).

`tbex`, `bsniffer`, `bgmix` and `summary.pl` are **not** patched. Earlier
versions of BATI Web also copied `bsniffer` and `summary.pl` from here; the
`bsniffer` copy was older than the one in `multiv3` and undid upstream fixes,
and `summary.pl` was byte-identical to `/home/blib/lib/vBIO/summary.pl`, which
is now run directly.

## What the `genetuner` patch changes

`genetuner.patch` is the unified diff against the `genetuner` shipped in
`mohingudino/bati:multiv3` (image built 2026-05-27). It contains:

1. **Web mode (required by BATI Web)**
   - New `--webout` and `--batch` command-line options.
   - `GT_Web_Screen`: a screen driver that, instead of drawing with
     `Term::Screen`, prints the current state as JSON followed by
     `---WEBOUT_SYNC---`, and reads one command per line from stdin
     (`ctrlz`, `ctrlf:<pattern>`, `ctrlg:<pos>`, `w:<message>`, ...).
   - `GT_Null_Screen` and a batch path that computes splice frames and saves
     results without any UI.
   - `export_web_state()`, which builds the JSON snapshot.
2. **Bug fixes to upstream code** (worth proposing upstream)
   - The blastn defaults used the tblastn-only option `seg`; they now use
     `dust`, and options that do not apply to each program are skipped.
   - `resolve_chromosome_name()`: when the contig name taken from the `.tbn`
     file does not exactly match a FASTA header in the genome (e.g. BLAST
     truncated or wrapped the header), it falls back to the first word or to
     the matching full header in `dbpath`.

## Updating

If a new BATI image includes a newer `genetuner`, re-apply `genetuner.patch`
on top of it, regenerate the patch, and bump `BATI_CONTAINER_REVISION` in
`services/container_service.py` so existing containers pick up the new copy.
