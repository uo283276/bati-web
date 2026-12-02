"""
Application layer: what BATI Web does.

One module per area: projects and their registry, genes, the workflow state,
one service per BATI step (TBEX, BSniffer, GeneTuner, BGmix, summary), the
Ensembl import, the home overview and run/error logs. Services use the
infrastructure layer and never import from ``routes``.
"""
