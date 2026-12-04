/*
 * GeneTuner overview helpers.
 *
 * Pure functions over the GeneTuner web state (the JSON printed by
 * export_web_state in the patched genetuner): which exons have warnings,
 * the region strip above the editor and the full-region map, laid out like
 * the map.html that GeneTuner writes when a gene is saved (60 bp per line,
 * coordinates, complementary strand, three frames, exons and warnings), but
 * built from the live state so it always shows the current exons.
 *
 * No DOM access here; genetuner_view.js puts the HTML on the page and wires
 * the clicks. Loaded in the browser as window.GTOverview and in Node (tests)
 * through module.exports.
 */
(function (root) {
  'use strict';

  const CODONS = {
    ATA: 'I', ATC: 'I', ATT: 'I', ATG: 'M', ACA: 'T', ACC: 'T', ACG: 'T', ACT: 'T',
    AAC: 'N', AAT: 'N', AAA: 'K', AAG: 'K', AGC: 'S', AGT: 'S', AGA: 'R', AGG: 'R',
    CTA: 'L', CTC: 'L', CTG: 'L', CTT: 'L', CCA: 'P', CCC: 'P', CCG: 'P', CCT: 'P',
    CAC: 'H', CAT: 'H', CAA: 'Q', CAG: 'Q', CGA: 'R', CGC: 'R', CGG: 'R', CGT: 'R',
    GTA: 'V', GTC: 'V', GTG: 'V', GTT: 'V', GCA: 'A', GCC: 'A', GCG: 'A', GCT: 'A',
    GAC: 'D', GAT: 'D', GAA: 'E', GAG: 'E', GGA: 'G', GGC: 'G', GGG: 'G', GGT: 'G',
    TCA: 'S', TCC: 'S', TCG: 'S', TCT: 'S', TTC: 'F', TTT: 'F', TTA: 'L', TTG: 'L',
    TAC: 'Y', TAT: 'Y', TAA: '*', TAG: '*', TGC: 'C', TGT: 'C', TGA: '*', TGG: 'W',
  };
  const COMPLEMENT = { A: 'T', T: 'A', C: 'G', G: 'C', N: 'N' };
  const LINE_BP = 60;
  // Runs of at least this many lines without exons fold into one bar.
  const MIN_FOLDED_LINES = 4;

  function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, ch => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
    ));
  }

  function realpos(state, internal) {
    const contig = state && state.contig;
    if (!contig || contig.from == null) return internal;
    return Number(state.strand) === -1 ? Number(contig.to) - internal : Number(contig.from) + internal;
  }

  /** Exons in gene order (5' → 3'), numbered from 1 like map.html. */
  function sortedExons(state) {
    return [...((state && state.exons) || [])]
      .map(ex => ({ ...ex, start: Math.min(ex.from, ex.to), end: Math.max(ex.from, ex.to) }))
      .sort((a, b) => a.start - b.start)
      .map((ex, i) => ({ ...ex, number: i + 1, warnings: (ex.warnings || []).filter(Boolean) }));
  }

  function warningExons(state) {
    return sortedExons(state).filter(ex => ex.warnings.length > 0);
  }

  /**
   * The exon with warnings after (direction 1) or before (-1) the cursor,
   * wrapping around at the ends. When the cursor is inside an exon, that
   * exon counts as the current one. Null if no exon has warnings.
   */
  function findWarningExon(state, direction) {
    const flagged = warningExons(state);
    if (!flagged.length) return null;
    const cpos = Number(state.current_position) || 0;
    const here = sortedExons(state).find(ex => cpos >= ex.start && cpos <= ex.end);
    const ref = here ? here.start : cpos;
    if (direction < 0) {
      const before = flagged.filter(ex => ex.start < ref);
      return before.length ? before[before.length - 1] : flagged[flagged.length - 1];
    }
    return flagged.find(ex => ex.start > ref) || flagged[0];
  }

  /**
   * Codon starts of the coding sequence: internal position → amino acid.
   * The phase carries over from exon to exon, as in the spliced protein.
   */
  function codingCodons(state) {
    const seq = ((state && state.full_seq) || '').toUpperCase();
    const codons = new Map();
    let carry = 0;
    for (const ex of sortedExons(state)) {
      for (let p = ex.start + ((3 - carry) % 3); p + 2 <= ex.end; p += 3) {
        codons.set(p, CODONS[seq.substr(p, 3)] || 'X');
      }
      carry = (carry + ex.end - ex.start + 1) % 3;
    }
    return codons;
  }

  function exonAt(exons, pos) {
    return exons.find(ex => pos >= ex.start && pos <= ex.end) || null;
  }

  function pct(value, total) {
    return `${Math.max(0, Math.min(100, (value / total) * 100)).toFixed(3)}%`;
  }

  /**
   * The whole region as one strip: exons (red outline when they have
   * warnings), TBlastN hits, the window shown in the editor and the cursor.
   * Every block carries data-jump (internal position) for clicks.
   */
  function buildStripHtml(state, visible) {
    const total = ((state && state.full_seq) || '').length;
    if (!total) return '';
    const cpos = Number(state.current_position) || 0;
    const current = exonAt(sortedExons(state), cpos);
    let html = '<div class="gt-strip-axis"></div>';
    for (const hit of state.tblastn_hits || []) {
      const s = Math.min(hit.from, hit.to);
      const e = Math.max(hit.from, hit.to);
      html += `<div class="gt-strip-hit" style="left:${pct(s, total)};width:${pct(e - s + 1, total)}" data-jump="${s}"`
        + ` title="TBlastN ${realpos(state, s)}-${realpos(state, e)}"></div>`;
    }
    if (visible && visible.end > visible.start) {
      html += `<div class="gt-strip-window" style="left:${pct(visible.start, total)};`
        + `width:${pct(visible.end - visible.start, total)}" title="Shown in the editor"></div>`;
    }
    for (const ex of sortedExons(state)) {
      const classes = ['gt-strip-exon'];
      if (ex.warnings.length) classes.push('has-warning');
      if (current && current.index === ex.index) classes.push('is-current');
      const title = `Exon ${ex.number}: ${realpos(state, ex.start)}-${realpos(state, ex.end)}`
        + (ex.warnings.length ? ` — ${ex.warnings.join('; ')}` : '');
      html += `<div class="${classes.join(' ')}" style="left:${pct(ex.start, total)};width:${pct(ex.end - ex.start + 1, total)}"`
        + ` data-jump="${ex.start}" title="${escapeHtml(title)}">`
        + `<span>${ex.number}${ex.warnings.length ? '!' : ''}</span></div>`;
    }
    html += `<div class="gt-strip-cursor" style="left:${pct(cpos, total)}"></div>`;
    return html;
  }

  function frameRow(seq, start, end, frame, coding) {
    let row = '';
    let p = start;
    while (p < end) {
      if (p % 3 === frame && p + 2 < seq.length) {
        const aa = CODONS[seq.substr(p, 3)] || 'X';
        const inFrame = coding.has(p);
        const cls = (inFrame ? 'gt-map-cds' : '') + (aa === '*' ? ' gt-map-stop' : '');
        const width = Math.min(3, end - p);
        const cell = aa + '&nbsp;'.repeat(width - 1);
        row += cls.trim() ? `<span class="${cls.trim()}">${cell}</span>` : cell;
        p += width;
      } else {
        row += '&nbsp;';
        p += 1;
      }
    }
    return row;
  }

  function mapLine(state, start, end, ctx) {
    const { seq, exons, coding, cpos, current, showFrames } = ctx;
    let forward = '';
    let complement = '';
    let warnings = '';
    let anchors = '';
    for (let p = start; p < end; p++) {
      const ex = exonAt(exons, p);
      const classes = [];
      if (ex) classes.push(current && ex.index === current.index ? 'gt-map-exon is-current' : 'gt-map-exon');
      if (p === cpos) classes.push('gt-map-cursor');
      forward += `<span data-jump="${p}"${classes.length ? ` class="${classes.join(' ')}"` : ''}>${seq[p]}</span>`;
      complement += COMPLEMENT[seq[p]] || seq[p];
      if (ex && ex.start === p) {
        anchors += `<span id="gt-map-exon-${ex.number}"></span>`;
        if (ex.warnings.length) {
          warnings += `<div class="gt-map-warning">Exon ${ex.number}: ${ex.warnings.map(escapeHtml).join('<br>')}</div>`;
        }
      }
    }
    const coord = String(realpos(state, start)).padStart(10, ' ');
    const ruler = '---------+'.repeat(Math.ceil((end - start) / 10)).slice(0, end - start);
    let html = `<div class="gt-map-line">${anchors}${warnings}`
      + `<div class="gt-map-genome">${' '.repeat(11)}${forward}</div>`
      + `<div class="gt-map-sep">${coord} ${ruler}</div>`
      + `<div class="gt-map-rev">${' '.repeat(11)}${complement}</div>`;
    if (showFrames) {
      for (const frame of [0, 1, 2]) {
        html += `<div class="gt-map-frame">${' '.repeat(11)}${frameRow(seq, start, end, frame, coding)}</div>`;
      }
    }
    return html + '</div>';
  }

  /**
   * The full-region map. Options: foldIntrons (fold long stretches without
   * exons into a bar, like "Hide long introns" in map.html), expanded (Set
   * of fold ids opened by the user) and showFrames.
   */
  function buildMapHtml(state, options = {}) {
    const seq = ((state && state.full_seq) || '').toUpperCase();
    if (!seq) return '<p class="gt-map-empty">No sequence loaded.</p>';
    const exons = sortedExons(state);
    const cpos = Number(state.current_position) || 0;
    const ctx = {
      seq, exons, cpos,
      coding: codingCodons(state),
      current: exonAt(exons, cpos),
      showFrames: options.showFrames !== false,
    };
    const expanded = options.expanded || new Set();

    const lines = [];
    for (let start = 0; start < seq.length; start += LINE_BP) {
      const end = Math.min(seq.length, start + LINE_BP);
      const hasExon = exons.some(ex => ex.start < end && ex.end >= start);
      lines.push({ start, end, hasExon: hasExon || (cpos >= start && cpos < end) });
    }

    let html = '';
    let i = 0;
    while (i < lines.length) {
      if (lines[i].hasExon || options.foldIntrons === false) {
        html += mapLine(state, lines[i].start, lines[i].end, ctx);
        i += 1;
        continue;
      }
      let j = i;
      while (j < lines.length && !lines[j].hasExon) j += 1;
      const run = lines.slice(i, j);
      const foldId = `fold-${run[0].start}`;
      if (run.length < MIN_FOLDED_LINES || expanded.has(foldId)) {
        if (run.length >= MIN_FOLDED_LINES) {
          html += `<div class="gt-map-fold is-open" data-fold="${foldId}">Hide ${run.length * LINE_BP} bp without exons</div>`;
        }
        for (const line of run) html += mapLine(state, line.start, line.end, ctx);
      } else {
        // The first and last lines of the stretch stay visible.
        const hidden = run.slice(1, -1);
        const from = realpos(state, hidden[0].start);
        const to = realpos(state, hidden[hidden.length - 1].end - 1);
        const bp = hidden[hidden.length - 1].end - hidden[0].start;
        html += mapLine(state, run[0].start, run[0].end, ctx);
        html += `<div class="gt-map-fold" data-fold="${foldId}">··· ${bp} bp without exons hidden`
          + ` (${from}…${to}) — click to show</div>`;
        html += mapLine(state, run[run.length - 1].start, run[run.length - 1].end, ctx);
      }
      i = j;
    }
    return html;
  }

  const api = {
    LINE_BP, sortedExons, warningExons, findWarningExon, codingCodons,
    buildStripHtml, buildMapHtml, realpos,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.GTOverview = api;
})(typeof window !== 'undefined' ? window : globalThis);
