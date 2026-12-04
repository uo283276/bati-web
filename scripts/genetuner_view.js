  // ===== State =====
  const genetunerScript = document.currentScript || document.querySelector('script[src$="genetuner_view.js"]');
  let sessionId = null;
  // Keep Jinja interpolation in the template; this script reads only static data attributes.
  const project = genetunerScript?.dataset.gtFilename || "";
  const gene = genetunerScript?.dataset.gene || "";

  const loader = document.getElementById('loading-indicator');
  const saveIndicator = document.getElementById('save-indicator');
  const msgEl = document.getElementById('gt-messages');
  const seqContainer = document.getElementById('sequence-container');
  const modeIndicator = document.getElementById('mode-indicator');
  const strandIndicator = document.getElementById('strand-indicator');
  const aaExtensionDisplay = document.getElementById('aa-extension-display');
  const aaGuideToggle = document.getElementById('aa-guide-toggle');
  const referenceProteinToggle = document.getElementById('reference-protein-toggle');

  let currentState = null;
  let showOtherFrames = false;
  let showReferenceProtein = localStorage.getItem('bati.showReferenceProtein') === 'true';
  let isExiting = false;
  let saveTimeout = null;
  let isColorblindMode = false;
  let showAAGuide = localStorage.getItem('bati.showAAGuide') === 'true';
  let lastRenderedRange = { start: 0, end: 0 };

  function applyAAGuideVisibility() {
    if (!aaExtensionDisplay || !aaGuideToggle) return;
    aaExtensionDisplay.classList.toggle('hidden', !showAAGuide);
    aaGuideToggle.className = showAAGuide
      ? 'text-[11px] font-bold tracking-wide uppercase px-3 py-1 bg-emerald-900/40 hover:bg-emerald-900/60 text-emerald-300 rounded-md border border-emerald-700 transition'
      : 'text-[11px] font-bold tracking-wide uppercase px-3 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-md border border-slate-700 transition';
  }

  function toggleAAGuide() {
    showAAGuide = !showAAGuide;
    localStorage.setItem('bati.showAAGuide', showAAGuide ? 'true' : 'false');
    applyAAGuideVisibility();
    updateAAGuide();
  }

  window.toggleAAGuide = toggleAAGuide;

  function buttonClass(active) {
    return active
      ? 'shrink-0 text-[11px] font-bold tracking-wide uppercase px-3 py-1 bg-emerald-900/40 hover:bg-emerald-900/60 text-emerald-300 rounded-md border border-emerald-700 transition'
      : 'shrink-0 text-[11px] font-bold tracking-wide uppercase px-3 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-md border border-slate-700 transition';
  }

  function applyReferenceProteinVisibility() {
    if (!referenceProteinToggle) return;
    referenceProteinToggle.className = buttonClass(showReferenceProtein);
  }

  function toggleReferenceProtein() {
    showReferenceProtein = !showReferenceProtein;
    localStorage.setItem('bati.showReferenceProtein', showReferenceProtein ? 'true' : 'false');
    applyReferenceProteinVisibility();
    renderSequence();
  }

  window.toggleReferenceProtein = toggleReferenceProtein;

  function fallbackCopy(text) {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.left = '-9999px';
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand('copy');
    textarea.remove();
    return ok;
  }

  async function copyText(text, label) {
    if (!text) {
      msgEl.innerText = `Nothing to copy for ${label}.`;
      return;
    }
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else if (!fallbackCopy(text)) {
        throw new Error('Clipboard copy failed');
      }
      msgEl.innerText = `Copied ${label}.`;
    } catch (e) {
      console.error(e);
      msgEl.innerText = `Could not copy ${label}.`;
    }
  }

  function copyVisibleSequence() {
    if (!currentState?.full_seq) return copyText('', 'visible DNA');
    const { start, end } = lastRenderedRange;
    copyText(currentState.full_seq.substring(start, end).toUpperCase(), 'visible DNA');
  }

  window.copyVisibleSequence = copyVisibleSequence;

  function toggleColorblindMode() {
    isColorblindMode = !isColorblindMode;
    document.getElementById('legend-active').className = isColorblindMode ? 'w-3 h-3 bg-[#0072B2] rounded-sm' : 'w-3 h-3 bg-blue-600 rounded-sm';
    document.getElementById('legend-match').className = isColorblindMode ? 'w-3 h-[3px] bg-[#009E73]' : 'w-3 h-[3px] bg-emerald-400';
    document.getElementById('legend-mismatch').className = isColorblindMode ? 'w-3 h-[3px] bg-[#E69F00]' : 'w-3 h-[3px] bg-red-400';
    document.getElementById('legend-gap').className = isColorblindMode ? 'w-3 h-[3px] border-b-[3px] border-dashed border-[#56B4E9]' : 'w-3 h-[3px] bg-amber-400';
    renderSequence();
  }

  const CODON_TABLE = {
    'ATA': 'I', 'ATC': 'I', 'ATT': 'I', 'ATG': 'M',
    'ACA': 'T', 'ACC': 'T', 'ACG': 'T', 'ACT': 'T',
    'AAC': 'N', 'AAT': 'N', 'AAA': 'K', 'AAG': 'K',
    'AGC': 'S', 'AGT': 'S', 'AGA': 'R', 'AGG': 'R',
    'CTA': 'L', 'CTC': 'L', 'CTG': 'L', 'CTT': 'L',
    'CCA': 'P', 'CCC': 'P', 'CCG': 'P', 'CCT': 'P',
    'CAC': 'H', 'CAT': 'H', 'CAA': 'Q', 'CAG': 'Q',
    'CGA': 'R', 'CGC': 'R', 'CGG': 'R', 'CGT': 'R',
    'GTA': 'V', 'GTC': 'V', 'GTG': 'V', 'GTT': 'V',
    'GCA': 'A', 'GCC': 'A', 'GCG': 'A', 'GCT': 'A',
    'GAC': 'D', 'GAT': 'D', 'GAA': 'E', 'GAG': 'E',
    'GGA': 'G', 'GGC': 'G', 'GGG': 'G', 'GGT': 'G',
    'TCA': 'S', 'TCC': 'S', 'TCG': 'S', 'TCT': 'S',
    'TTC': 'F', 'TTT': 'F', 'TTA': 'L', 'TTG': 'L',
    'TAC': 'Y', 'TAT': 'Y', 'TAA': '*', 'TAG': '*',
    'TGC': 'C', 'TGT': 'C', 'TGA': '*', 'TGG': 'W',
  };


  let VIEWPORT_BP = 500;

  function updateViewportBP() {
    const containerWidth = seqContainer.parentElement.clientWidth - 32; // subtract padding (p-4 = 16px each side)
    const cellWidth = 14; // each nucleotide cell is 14px wide
    const charsPerRow = Math.floor(containerWidth / cellWidth);
    const visibleRows = Math.floor(seqContainer.parentElement.clientHeight / 60); // ~60px per row including AA labels
    VIEWPORT_BP = charsPerRow * Math.max(visibleRows, 8); // at least 8 rows
    renderSequence();
  }

  window.addEventListener('resize', updateViewportBP);

  function toggleOtherFrames() {
    showOtherFrames = !showOtherFrames;
    renderSequence();
  }

  // ===== Coordinate conversion (mirrors Perl's realpos/localpos) =====
  function realpos(internalPos) {
    if (!currentState || !currentState.contig) return internalPos;
    if (currentState.strand == 1) {
      return currentState.contig.from + internalPos;
    } else {
      return currentState.contig.to - internalPos;
    }
  }

  // ===== Gap-aware query AA position =====
  /**
   * Given a tblastn hit and an internal (nucleotide) position within it,
   * return the approximate amino acid position in the query, correctly
   * accounting for gaps in both the query and template sequences.
   *
   * Algorithm (mirrors the orange-underline aaCol logic):
   *  1. Walk template_seq column by column.
   *     - Subject gaps ('-') are skipped: they consume no real genome nucleotides.
   *     - Each non-gap subject character advances ntCount by 3 (one codon).
   *  2. When ntCount passes the target hitOffset, we found the matching column (aaCol).
   *  3. Count non-gap characters in query_seq up to aaCol → that is the
   *     number of AAs consumed so far from the query in this hit.
   *  4. Add hit.query_from to get the absolute query AA position.
   */
  function computeQueryAA(hit, internalPos) {
    const hitOffset = internalPos - hit.from;
    const qSeq = hit.query_seq || '';
    const tSeq = hit.template_seq || '';

    if (!tSeq) {
      // Fallback: linear interpolation if no sequence data
      const hitSpan = hit.to - hit.from;
      if (hitSpan <= 0) return hit.query_from;
      return Math.round(hit.query_from + (hitOffset / hitSpan) * (hit.query_to - hit.query_from));
    }

    // Walk template_seq, counting real (non-gap) nucleotide triplets
    let ntCount = 0;   // nucleotides consumed from the genome so far
    let aaCol = -1;    // column index in the alignment sequences
    for (let c = 0; c < tSeq.length; c++) {
      if (tSeq[c] !== '-') {
        // This column represents a real codon in the genome
        if (hitOffset >= ntCount && hitOffset < ntCount + 3) {
          aaCol = c;
          break;
        }
        ntCount += 3;
      }
      // Subject gaps ('-') are skipped entirely
    }

    if (aaCol < 0) {
      // Position is beyond the last codon — clamp to query_to
      return hit.query_to;
    }

    // Count non-gap query characters up to (and including) aaCol
    let qAAs = 0;
    for (let c = 0; c <= aaCol; c++) {
      if (qSeq[c] && qSeq[c] !== '-') qAAs++;
    }

    // query_from is 1-based, qAAs counts from 1, so offset by (qAAs - 1)
    return hit.query_from + (qAAs - 1);
  }

  function buildHitProjection(hit) {
    if (!hit || hit.query_from == null || hit.query_to == null) return null;

    // Build an ordered map from subject codon starts to query AA positions.
    // Alignment gaps make this safer than assuming every three nucleotides map
    // linearly to the next query residue.
    const qSeq = hit.query_seq || '';
    const tSeq = hit.template_seq || '';
    const firstQuery = Number(hit.query_from);
    const queryStep = Number(hit.query_to) >= firstQuery ? 1 : -1;
    const codons = [];

    if (tSeq) {
      let ntCount = 0;
      let qOffset = 0;
      for (let c = 0; c < tSeq.length; c++) {
        const qChar = qSeq[c] || '';
        if (qChar && qChar !== '-') qOffset++;
        if (tSeq[c] !== '-') {
          codons.push({
            internalStart: hit.from + ntCount,
            queryAA: firstQuery + queryStep * Math.max(qOffset - 1, 0),
          });
          ntCount += 3;
        }
      }
    }

    if (codons.length === 0) {
      const start = Math.min(hit.from, hit.to);
      const end = Math.max(hit.from, hit.to);
      for (let pos = start; pos <= end; pos += 3) {
        codons.push({
          internalStart: pos,
          queryAA: firstQuery + queryStep * Math.floor((pos - start) / 3),
        });
      }
    }

    if (codons.length === 0) return null;
    codons.sort((a, b) => a.internalStart - b.internalStart);
    return { hit, codons, queryStep };
  }

  function projectQueryAA(hit, internalPos) {
    if (!hit || hit.query_from == null) return null;

    const projection = buildHitProjection(hit);
    if (!projection) return null;

    const { codons, queryStep } = projection;
    const frameOffset = ((internalPos - codons[0].internalStart) % 3 + 3) % 3;

    for (const codon of codons) {
      if (internalPos >= codon.internalStart && internalPos < codon.internalStart + 3) {
        return {
          aa: codon.queryAA,
          direct: internalPos >= hit.from && internalPos <= hit.to,
          frameOffset,
          hit,
        };
      }
    }

    const before = internalPos < codons[0].internalStart;
    const anchor = before ? codons[0] : codons[codons.length - 1];
    const deltaAA = Math.trunc((internalPos - anchor.internalStart) / 3);
    // Outside the aligned hit we keep the local reading frame and extrapolate
    // from the closest known codon, which is what helps when extending exons.
    return {
      aa: anchor.queryAA + queryStep * deltaAA,
      direct: false,
      frameOffset,
      hit,
    };
  }

  function findBestAAProjection(internalPos) {
    const hits = currentState?.tblastn_hits || [];
    let best = null;

    // Prefer the hit covering the cursor/exon boundary; otherwise use the
    // nearest hit as the projection anchor.
    for (const hit of hits) {
      if (hit.query_from == null || hit.query_to == null) continue;
      const projected = projectQueryAA(hit, internalPos);
      if (!projected) continue;

      const inHit = internalPos >= hit.from && internalPos <= hit.to;
      const distance = inHit ? 0 : Math.min(Math.abs(internalPos - hit.from), Math.abs(internalPos - hit.to));
      const score = distance;

      if (!best || score < best.score) {
        best = { ...projected, distance, score };
      }
    }

    return best;
  }

  function formatAAProjection(projection) {
    if (!projection) return 'AA: n/a';
    const source = projection.direct ? 'AA' : 'proj AA';
    const frame = projection.frameOffset === 0 ? '' : ` frame +${projection.frameOffset}`;
    const queryLength = Number(currentState?.query_length);
    const outside = queryLength && (projection.aa < 1 || projection.aa > queryLength)
      ? ` outside 1-${queryLength}`
      : '';
    return `${source} ~${projection.aa}${frame}${outside}`;
  }

  function queryProteinAt(internalPos) {
    const sequence = currentState?.query_sequence || '';
    if (!sequence) return '';
    const projected = findBestAAProjection(internalPos);
    if (!projected || !projected.direct || projected.frameOffset !== 0) return '';
    const aaIndex = Math.round(projected.aa) - 1;
    if (aaIndex < 0 || aaIndex >= sequence.length) return '';
    return sequence[aaIndex] || '';
  }

  function activeExon() {
    const exons = currentState?.exons || [];
    const idx = currentState?.current_exon;
    if (idx !== undefined && idx !== null && idx !== -1) {
      const selected = exons.find(ex => String(ex.index) === String(idx));
      if (selected) return selected;
    }
    const cpos = currentState?.current_position;
    return exons.find(ex => cpos >= Math.min(ex.from, ex.to) && cpos <= Math.max(ex.from, ex.to)) || null;
  }

  function updateAAGuide(hoverInternal = null) {
    if (!aaExtensionDisplay) return;
    if (!currentState) {
      aaExtensionDisplay.textContent = 'AA guide waiting for state';
      aaExtensionDisplay.title = 'Projected query amino acid at the cursor and current exon boundaries';
      return;
    }

    const exon = activeExon();
    const cursor = hoverInternal ?? currentState.current_position;
    const cursorProjection = findBestAAProjection(cursor);
    const hitCount = (currentState.tblastn_hits || []).filter(hit => hit.query_from != null && hit.query_to != null).length;
    const cursorLabel = cursor !== undefined && cursor !== null ? `Cursor ${realpos(cursor)}` : 'Cursor n/a';
    const lines = [`${cursorLabel} ${formatAAProjection(cursorProjection)}`];

    if (exon) {
      const fivePrime = findBestAAProjection(exon.from);
      const threePrime = findBestAAProjection(exon.to);
      lines.push(`5' ${realpos(exon.from)} -> ${formatAAProjection(fivePrime)}`);
      lines.push(`3' ${realpos(exon.to)} -> ${formatAAProjection(threePrime)}`);
    } else {
      lines.push('No active exon selected.');
    }

    if (!hitCount) {
      lines.push('No TBlastN query coordinates in this view.');
    }

    const guideText = lines.join(' | ');
    aaExtensionDisplay.textContent = guideText;
    aaExtensionDisplay.title = guideText;
  }

  // ===== Session lifecycle =====
  async function startSession() {
    loader.classList.remove('invisible');
    try {
      const data = new FormData();
      data.append('gene', gene);
      const res = await fetch(`/projects/${project}/genetuner/start`, {
        method: 'POST',
        body: data
      });
      const result = await res.json();
      if (!res.ok) {
        throw new Error(result.detail || "Error starting session");
      }
      sessionId = result.session_id;
      renderState(result.state);
    } catch (e) {
      seqContainer.innerHTML = `<div class='text-red-500 p-6'>Error starting GeneTuner: ${e.message}</div>`;
      console.error(e);
    }
    loader.classList.add('invisible');
  }

  let lastSpcTime = 0;

  async function sendAction(actionStr, options = {}) {
    if (!sessionId) return;

    if (actionStr === ' ' && !options.force) {
      // Blur FIRST so the browser can't re-fire a click on the focused button,
      // THEN check the debounce timestamp. The original code did these in the
      // wrong order — blur after the debounce check was already too late.
      if (document.activeElement && document.activeElement.blur) {
        document.activeElement.blur();
      }
      const now = Date.now();
      if (now - lastSpcTime < 300) return;
      lastSpcTime = now;
    }

    loader.classList.remove('invisible');
    try {
      const data = new FormData();
      data.append('session_id', sessionId);
      data.append('action', actionStr);

      const res = await fetch(`/projects/${project}/genetuner/action`, {
        method: 'POST',
        body: data
      });

      const result = await res.json();
      if (!res.ok) {
        throw new Error(result.detail || "Error sending action");
      }

      if (result.state && result.state.status !== "closed") {
        renderState(result.state);
        triggerAutosave(result.state);
      }
    } catch (e) {
      console.error(e);
      msgEl.innerText = "Error: " + e.message;
    }
    loader.classList.add('invisible');
  }

  function promptAction(actionKey, promptText, options = {}) {
    const val = prompt(promptText);
    if (val === null) return;
    const trimmed = val.trim();
    if (trimmed !== '' || options.allowEmpty) {
      sendAction(`${actionKey}:${trimmed}`);
    }
  }

  function undoAction() {
    sendAction('ctrlz');
  }

  // ===== Autosave =====
  function triggerAutosave(state) {
    // Debounce: wait 300ms after last action before saving
    if (saveTimeout) clearTimeout(saveTimeout);
    saveTimeout = setTimeout(() => {
      doAutosave(state);
    }, 300);
  }

  async function doAutosave(state) {
    if (!sessionId || !state) return;
    try {
      const data = new FormData();
      data.append('session_id', sessionId);
      data.append('gene', gene);
      data.append('exon_state', JSON.stringify({
        exons: state.exons,
        current_position: state.current_position,
        current_exon: state.current_exon,
        step: state.step,
      }));

      await fetch(`/projects/${project}/genetuner/autosave`, {
        method: 'POST',
        body: data
      });

      // Flash "Saved" indicator
      saveIndicator.classList.remove('invisible');
      setTimeout(() => saveIndicator.classList.add('invisible'), 1500);
    } catch (e) {
      console.error('Autosave failed:', e);
    }
  }

  // ===== Jumps, warnings and overview =====
  async function jumpTo(internalPos) {
    if (!currentState) return;
    // In exon editing mode a jump would drag the exon boundary along, so
    // leave that mode first (not subject to the space-bar debounce).
    if (currentState.step === 3) await sendAction(' ', { force: true });
    if (currentState.step === 3) {
      msgEl.innerText = 'Finish editing the exon (space) before jumping.';
      return false;
    }
    await sendAction(`ctrlg:${realpos(internalPos)}`);
    return true;
  }

  async function gotoWarning(direction) {
    const exon = currentState && GTOverview.findWarningExon(currentState, direction);
    if (!exon) {
      msgEl.innerText = 'No exon has warnings.';
      return;
    }
    if (!(await jumpTo(exon.start))) return;
    msgEl.innerText = `Exon ${exon.number}: ${exon.warnings.join('; ')}`;
  }

  function updateWarningSummary() {
    const summary = document.getElementById('warning-summary');
    const flagged = currentState ? GTOverview.warningExons(currentState) : [];
    document.querySelectorAll('[data-warning-nav]').forEach(btn => { btn.disabled = flagged.length === 0; });
    if (!summary) return;
    summary.textContent = flagged.length
      ? `Warnings in exon${flagged.length > 1 ? 's' : ''} ${flagged.map(ex => ex.number).join(', ')}.`
      : 'No exon has warnings.';
  }

  const regionStrip = document.getElementById('region-strip');
  const overviewModal = document.getElementById('overview-modal');
  const overviewMap = document.getElementById('overview-map');
  const overviewExpanded = new Set();

  function renderStrip() {
    if (regionStrip) regionStrip.innerHTML = currentState ? GTOverview.buildStripHtml(currentState, lastRenderedRange) : '';
  }

  function overviewOpen() {
    return overviewModal && !overviewModal.classList.contains('hidden');
  }

  function renderOverview() {
    if (!currentState || !overviewModal) return;
    const scrollTop = overviewMap.scrollTop;
    const exons = GTOverview.sortedExons(currentState);
    const contig = currentState.contig || {};
    document.getElementById('overview-subtitle').textContent =
      `${contig.chr || ''} (${Number(currentState.strand) === -1 ? '-' : '+'} strand), `
      + `${currentState.full_seq.length} bp, ${exons.length} exon${exons.length === 1 ? '' : 's'}`;
    document.getElementById('overview-strip').innerHTML = GTOverview.buildStripHtml(currentState, lastRenderedRange);
    document.getElementById('overview-exons').innerHTML = exons.map(ex =>
      `<a href="#gt-map-exon-${ex.number}" data-exon-link="${ex.number}" class="px-2 py-0.5 rounded border `
      + (ex.warnings.length ? 'border-red-300 bg-red-50 text-red-700' : 'border-slate-200 bg-slate-50 text-slate-700')
      + ` hover:brightness-95" title="${ex.warnings.join("; ").replace(/"/g, "&quot;")}">Exon ${ex.number}${ex.warnings.length ? ' ⚠' : ''}</a>`
    ).join('') || '<span class="text-slate-400">No exons yet.</span>';
    overviewMap.innerHTML = GTOverview.buildMapHtml(currentState, {
      foldIntrons: document.getElementById('overview-fold').checked,
      showFrames: document.getElementById('overview-frames').checked,
      expanded: overviewExpanded,
    });
    overviewMap.scrollTop = scrollTop;
  }

  function scrollOverviewTo(internalPos) {
    const target = overviewMap.querySelector(`[data-jump="${internalPos}"]`)
      || [...overviewMap.querySelectorAll('[data-jump]')].reduce((best, el) => {
        const d = Math.abs(Number(el.dataset.jump) - internalPos);
        return !best || d < best.d ? { el, d } : best;
      }, null)?.el;
    if (target) target.scrollIntoView({ block: 'center' });
  }

  function openOverview() {
    if (!currentState) return;
    overviewModal.classList.remove('hidden');
    renderOverview();
    scrollOverviewTo(currentState.current_position || 0);
  }

  function closeOverview() {
    overviewModal.classList.add('hidden');
  }

  regionStrip?.addEventListener('click', (e) => {
    const block = e.target.closest('[data-jump]');
    if (block) return jumpTo(Number(block.dataset.jump));
    // A click on the axis moves to that point of the region.
    if (!currentState?.full_seq) return;
    const rect = regionStrip.getBoundingClientRect();
    jumpTo(Math.round(((e.clientX - rect.left) / rect.width) * (currentState.full_seq.length - 1)));
  });

  document.getElementById('overview-strip')?.addEventListener('click', (e) => {
    const block = e.target.closest('[data-jump]');
    if (block) scrollOverviewTo(Number(block.dataset.jump));
  });

  document.getElementById('overview-exons')?.addEventListener('click', (e) => {
    const link = e.target.closest('[data-exon-link]');
    if (!link) return;
    e.preventDefault();
    document.getElementById(`gt-map-exon-${link.dataset.exonLink}`)?.scrollIntoView({ block: 'center' });
  });

  overviewMap?.addEventListener('click', async (e) => {
    const fold = e.target.closest('[data-fold]');
    if (fold) {
      const id = fold.dataset.fold;
      if (overviewExpanded.has(id)) overviewExpanded.delete(id); else overviewExpanded.add(id);
      renderOverview();
      return;
    }
    const base = e.target.closest('[data-jump]');
    if (!base) return;
    closeOverview();
    await jumpTo(Number(base.dataset.jump));
  });

  window.gotoWarning = gotoWarning;
  window.openOverview = openOverview;
  window.closeOverview = closeOverview;
  window.renderOverview = renderOverview;

  // ===== Exit Flow =====
  function exitGenetuner() {
    document.getElementById('exit-gene-name').textContent = gene;
    document.getElementById('exit-modal').classList.remove('hidden');
  }

  function closeExitModal() {
    document.getElementById('exit-modal').classList.add('hidden');
  }

  async function completeAndExit() {
    isExiting = true;
    closeExitModal();
    loader.classList.remove('invisible');

    // Tell Perl to save (q command runs set_splice_frames + savegene)
    await sendAction("q");

    // Close session and mark as complete
    const data = new FormData();
    data.append('session_id', sessionId);
    data.append('gene', gene);
    data.append('completed', 'true');

    try {
      await fetch(`/projects/${project}/genetuner/close`, { method: 'POST', body: data });
    } catch (e) { console.error(e); }

    // Navigate to auto-select next gene
    window.location.href = `/projects/${project}/genetuner/auto`;
  }

  async function draftAndExit() {
    isExiting = true;
    closeExitModal();
    loader.classList.remove('invisible');

    // Do a final autosave
    if (currentState) {
      await doAutosave(currentState);
    }

    // Close session without marking complete
    const data = new FormData();
    data.append('session_id', sessionId);
    data.append('gene', gene);
    data.append('completed', 'false');

    try {
      await fetch(`/projects/${project}/genetuner/close`, { method: 'POST', body: data });
    } catch (e) { console.error(e); }

    window.location.href = '/';
  }

  // ===== Rendering =====
  function renderState(state) {
    if (!state) return;
    currentState = state;

    if (state.web_message) {
      msgEl.innerText = state.web_message;
    } else {
      msgEl.innerText = "";
    }

    // Mode indicator
    if (state.step === 3) {
      modeIndicator.textContent = 'Exon Editing';
      modeIndicator.className = 'text-[10px] font-mono px-2 py-0.5 rounded-full border border-blue-500 text-blue-400 bg-blue-900/30';
    } else {
      modeIndicator.textContent = 'Normal';
      modeIndicator.className = 'text-[10px] font-mono px-2 py-0.5 rounded-full border border-slate-700 text-slate-400';
    }

    if (strandIndicator) {
      const strandLabel = Number(state.strand) === -1 ? '-' : '+';
      strandIndicator.textContent = `Strand: ${strandLabel}`;
      strandIndicator.className = Number(state.strand) === -1
        ? 'text-[10px] font-mono px-2 py-0.5 rounded-full border border-amber-700 text-amber-300 bg-amber-900/30'
        : 'text-[10px] font-mono px-2 py-0.5 rounded-full border border-emerald-700 text-emerald-300 bg-emerald-900/30';
    }

    updateAAGuide();
    updateWarningSummary();
    renderSequence();
    if (overviewOpen()) renderOverview();
  }

  /**
   * Determine the "aligned" reading frame for a given internal position.
   * This is the frame where exon.from % 3 matches, so the translation
   * aligns with the exon's coding sequence.
   * Between exons, we carry the frame from the most recent upstream exon.
   */
  function getAlignedFrame(internalPos, exons) {
    if (!exons || exons.length === 0) return 0;

    // Find the exon this position is inside, or the nearest upstream exon
    let bestExon = null;
    for (const ex of exons) {
      if (internalPos >= ex.from && internalPos <= ex.to) {
        bestExon = ex;
        break;
      }
      if (ex.from <= internalPos) {
        if (!bestExon || ex.from > bestExon.from) {
          bestExon = ex;
        }
      }
    }

    if (bestExon) {
      return bestExon.from % 3;
    }

    // If before all exons, use the first exon's frame
    const sorted = [...exons].sort((a, b) => a.from - b.from);
    return sorted[0].from % 3;
  }

  function renderSequence() {
    if (!currentState || !currentState.full_seq) {
      seqContainer.innerHTML = `<div class='text-amber-500 p-6'>Waiting for sequence data from backend...</div>`;
      return;
    }

    const cpos = currentState.current_position || 0;
    const seqLen = currentState.full_seq.length;
    const half = Math.floor(VIEWPORT_BP / 2);

    // Calculate viewport window (in internal coordinates)
    const containerWidth = seqContainer.parentElement.clientWidth - 32;
    const cellWidth = 14; // each nucleotide cell is 14px wide
    const charsPerRow = Math.floor(containerWidth / cellWidth) || 1;

    let startIdx = Math.max(0, cpos - half);

    // Center the cursor horizontally in the row
    if (charsPerRow > 1) {
      const targetCol = Math.floor(charsPerRow / 2);
      // Find the startIdx nearest to 'half' upstream that puts cpos at targetCol
      const rowsOffset = Math.floor((cpos - startIdx - targetCol) / charsPerRow);
      startIdx = cpos - (rowsOffset * charsPerRow) - targetCol;
      if (startIdx < 0) startIdx = 0;
    }

    let endIdx = Math.min(seqLen, startIdx + VIEWPORT_BP);
    if (endIdx - startIdx < VIEWPORT_BP && startIdx > 0) {
      startIdx = Math.max(0, endIdx - VIEWPORT_BP);
    }
    lastRenderedRange = { start: startIdx, end: endIdx };

    const slice = currentState.full_seq.substring(startIdx, endIdx).toUpperCase();
    const fullUpper = currentState.full_seq.toUpperCase();

    // Pre-compute exon lookup
    const exons = currentState.exons || [];
    const activeExonIdx = currentState.current_exon;
    const tblastnHits = currentState.tblastn_hits || [];

    // Compute 3-frame translations for the visible window
    let alignedFrameAAs = [];
    let otherFrameAAs = [[], []];

    for (let i = 0; i < slice.length; i++) {
      const globalIdx = startIdx + i;
      const alignedFrame = getAlignedFrame(globalIdx, exons);

      // Aligned frame — always shown
      if ((globalIdx % 3) === alignedFrame && globalIdx + 2 < seqLen) {
        const codon = fullUpper.substr(globalIdx, 3);
        alignedFrameAAs[i] = CODON_TABLE[codon] || 'X';
      } else {
        alignedFrameAAs[i] = '';
      }

      // Other two frames — behind toggle
      const otherFrames = [0, 1, 2].filter(f => f !== alignedFrame);
      for (let oi = 0; oi < 2; oi++) {
        const f = otherFrames[oi];
        if ((globalIdx % 3) === f && globalIdx + 2 < seqLen) {
          const codon = fullUpper.substr(globalIdx, 3);
          otherFrameAAs[oi][i] = CODON_TABLE[codon] || 'X';
        } else {
          otherFrameAAs[oi][i] = '';
        }
      }
    }

    const otherVis = showOtherFrames ? '' : 'display:none;';
    const otherColors = ['text-lime-400/60', 'text-cyan-400/60'];

    let html = '';
    for (let i = 0; i < slice.length; i++) {
      const internalPos = startIdx + i;
      const bioPos = realpos(internalPos);
      const base = slice[i];

      // Check what this position belongs to
      let isActiveExon = false;
      let isOtherExon = false;
      let isTblastnHit = false;
      let isCursor = (internalPos === cpos);

      for (const ex of exons) {
        let mix = ex.from <= ex.to ? ex.from : ex.to;
        let max = ex.from > ex.to ? ex.from : ex.to;
        if (internalPos >= mix && internalPos <= max) {
          if (activeExonIdx !== -1 && ex.index == activeExonIdx) {
            isActiveExon = true;
            break;
          } else {
            isOtherExon = true;
          }
        }
      }

      let hitQueryInfo = null;
      for (const hit of tblastnHits) {
        if (internalPos >= hit.from && internalPos <= hit.to) {
          isTblastnHit = true;
          hitQueryInfo = hit;
          break;
        }
      }

      // Build inline styles for strong exon highlighting
      let bgStyle = '';
      let textClass = 'text-slate-500';
      let borderClass = 'border-b-2 border-transparent';
      let extraClass = '';

      if (isActiveExon || isOtherExon) {
        if (activeExonIdx === undefined || activeExonIdx === null) {
          bgStyle = isColorblindMode
            ? 'background:#0072B2; box-shadow: 0 0 6px 1px rgba(0,114,178,0.4);'
            : 'background:#2563eb; box-shadow: 0 0 6px 1px rgba(59,130,246,0.4);';
          textClass = 'text-white font-bold';
        } else {
          bgStyle = isColorblindMode ? 'background:#004A75;' : 'background:#1e40af;';
          textClass = isColorblindMode ? 'text-[#8AD1FF]' : 'text-blue-200';
        }
      }

      let subjectGapBefore = "";
      if (isTblastnHit && hitQueryInfo) {
        const hitOffset = internalPos - hitQueryInfo.from;
        const qSeq = hitQueryInfo.query_seq || '';
        const tSeq = hitQueryInfo.template_seq || '';

        let ntCount = 0;
        let aaCol = -1;
        for (let c = 0; c < tSeq.length; c++) {
          if (tSeq[c] !== '-') {
            if (hitOffset >= ntCount && hitOffset < ntCount + 3) {
              aaCol = c;
              break;
            }
            ntCount += 3;
          }
        }

        // Find if there were gaps strictly before this codon's start
        if (aaCol >= 0 && hitOffset === ntCount) {
          for (let prevC = aaCol - 1; prevC >= 0; prevC--) {
            if (tSeq[prevC] === '-') {
              subjectGapBefore = (qSeq[prevC] || '') + subjectGapBefore;
            } else {
              break;
            }
          }
        }

        const qChar = aaCol >= 0 ? (qSeq[aaCol] || '') : '';
        const tChar = aaCol >= 0 ? (tSeq[aaCol] || '') : '';

        const isMatch = qChar && tChar && qChar !== '-' && tChar !== '-'
          && qChar.toUpperCase() === tChar.toUpperCase();
        const isMismatch = qChar && tChar && qChar !== '-' && tChar !== '-'
          && qChar.toUpperCase() !== tChar.toUpperCase();

        if (isColorblindMode) {
          if (isMismatch) {
            borderClass = 'border-b-[3px] border-[#E69F00]';
          } else if (isMatch) {
            borderClass = 'border-b-[3px] border-[#009E73]';
          } else {
            borderClass = 'border-b-[3px] border-dashed border-[#56B4E9]';
          }
        } else {
          if (isMismatch) {
            borderClass = 'border-b-[3px] border-red-400';
          } else if (isMatch) {
            borderClass = 'border-b-[3px] border-emerald-400';
          } else {
            borderClass = 'border-b-[3px] border-amber-400';
          }
        }
      } else if (isTblastnHit) {
        borderClass = isColorblindMode ? 'border-b-[3px] border-[#009E73]' : 'border-b-[3px] border-emerald-400';
      }

      if (isCursor) {
        extraClass = 'ring-2 ring-white/70 ring-inset z-10';
      }

      let rulerTick = '';
      if (bioPos % 10 === 0) {
        rulerTick = `<div class="absolute -top-3 left-1/2 -translate-x-1/2 text-[8px] text-slate-500 font-bold whitespace-nowrap pointer-events-none">${bioPos}</div>`;
      }

      const alignedAA = alignedFrameAAs[i] || '\u00A0';
      const isAlignedStop = (alignedAA === '*');
      const alignedClass = isAlignedStop ? 'text-red-400 font-black' : 'text-slate-400';
      let aaHtml = `<div class="aa-row ${alignedClass} text-[10px] font-bold font-mono leading-none h-3">${alignedAA}</div>`;

      for (let oi = 0; oi < 2; oi++) {
        const aa = (showOtherFrames && otherFrameAAs[oi][i]) ? otherFrameAAs[oi][i] : '\u00A0';
        const isStop = (aa === '*');
        const aaClass = isStop ? 'text-red-400 font-black' : otherColors[oi];
        aaHtml += `<div class="aa-row ${aaClass} text-[10px] font-bold font-mono leading-none h-3" style="${otherVis}">${aa}</div>`;
      }

      if (showReferenceProtein) {
        const refAA = queryProteinAt(internalPos) || '\u00A0';
        aaHtml += `<div class="aa-row text-violet-300 text-[10px] font-bold font-mono leading-none h-3" title="Reference protein">${refAA}</div>`;
      }

      let titleAttr = `Bio: ${bioPos}`;
      if (hitQueryInfo && hitQueryInfo.query_from != null) {
        const qPos = computeQueryAA(hitQueryInfo, internalPos);
        titleAttr = `Bio: ${bioPos} | Query AA: ~${qPos}`;
      } else {
        const projected = findBestAAProjection(internalPos);
        if (projected) {
          titleAttr = `Bio: ${bioPos} | ${formatAAProjection(projected)}`;
        }
      }

      let queryLabel = '';
      if (hitQueryInfo && internalPos === hitQueryInfo.from && hitQueryInfo.query_from != null) {
        queryLabel = `<div class="absolute -top-4 left-0 text-[8px] text-emerald-400 font-bold font-mono whitespace-nowrap z-20">Q:${hitQueryInfo.query_from}-${hitQueryInfo.query_to}</div>`;
      }

      let gapIndicatorHtml = '';
      if (subjectGapBefore.length > 0) {
        const borderStyles = isColorblindMode ? 'border-l-[2.5px] border-dashed border-[#56B4E9]' : 'w-[2px] bg-amber-400';
        const textStyle = isColorblindMode ? 'text-[#E69F00]' : 'text-amber-400';
        gapIndicatorHtml = `<div class="absolute left-[-3px] bottom-[20px] h-[34px] w-[6px] z-30 group flex justify-center cursor-help">` +
          `<div class="h-full relative right-[-1px] ${borderStyles}"></div>` +
          `<div class="absolute bottom-full mb-1 hidden group-hover:flex items-center justify-center whitespace-nowrap ${textStyle} bg-slate-900 border border-slate-700 text-[14px] font-mono leading-none py-1 px-2 rounded drop-shadow-lg z-50">(${subjectGapBefore})</div>` +
          `</div>`;
      }

      html += `<div class="inline-flex flex-col items-center relative pb-5 cursor-crosshair hover:brightness-125 transition-all" style="width:14px;" data-internal="${internalPos}" data-bio="${bioPos}" title="${titleAttr}">` +
        queryLabel +
        gapIndicatorHtml +
        aaHtml +
        `<div class="w-full flex items-center justify-center text-[14px] font-mono leading-none ${textClass} ${borderClass} ${extraClass} rounded-[2px]" style="height:22px; ${bgStyle}">${base}</div>` +
        rulerTick +
        `</div>`;
    }

    seqContainer.innerHTML = html;
    renderStrip();

    // Scroll cursor into view
    const cursorEl = seqContainer.querySelector(`[data-internal="${cpos}"]`);
    if (cursorEl) {
      // Use block: 'nearest' to keep current row in view, but inline: 'center' for horizontal centering
      cursorEl.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' });
    }
  }

  // ===== Drag and Drop for Exon Boundaries =====
  let isDragging = false;
  let dragStartInternal = null;
  let activeDragMode = null; // '5prime' or '3prime'

  seqContainer.addEventListener('mousedown', (e) => {
    const el = e.target.closest('[data-internal]');
    if (!el) return;

    const clickPos = parseInt(el.getAttribute('data-internal'));
    if (!currentState || !currentState.exons) return;

    // Find the closest exon boundary
    let minDistance = Infinity;
    let closestEdge = null;

    for (const ex of currentState.exons) {
      const distFrom = Math.abs(ex.from - clickPos);
      const distTo = Math.abs(ex.to - clickPos);

      if (distFrom < minDistance) {
        minDistance = distFrom;
        closestEdge = '5prime';
      }
      if (distTo < minDistance) {
        minDistance = distTo;
        closestEdge = '3prime';
      }
    }

    // If within 20 nucleotides of a boundary, we activate drag mode
    if (minDistance <= 20) {
      isDragging = true;
      dragStartInternal = clickPos;
      activeDragMode = closestEdge;
      clearDragHighlight();
    }
  });

  seqContainer.addEventListener('mousemove', (e) => {
    const el = e.target.closest('[data-internal]');
    if (!el) return;
    const hoverInternal = parseInt(el.getAttribute('data-internal'));
    updateAAGuide(hoverInternal);

    if (!isDragging) return;

    clearDragHighlight();
    el.classList.add('ring-2', 'ring-blue-500', 'ring-inset', 'drag-cursor');
  });

  seqContainer.addEventListener('mouseleave', () => {
    if (!isDragging) updateAAGuide();
  });

  seqContainer.addEventListener('mouseup', async (e) => {
    if (!isDragging) return;
    isDragging = false;
    const el = e.target.closest('[data-internal]');
    clearDragHighlight();

    if (!el) return;
    const endInternal = parseInt(el.getAttribute('data-internal'));
    updateAAGuide(endInternal);

    // Convert to biological coordinates
    const endBio = realpos(endInternal);

    loader.classList.remove('invisible');

    // If in exon editing mode (step 3), exit first
    if (currentState && currentState.step === 3) {
      await sendAction(' ', { force: true });
    }

    // Move cursor to drop position
    await sendAction(`ctrlg:${endBio}`);

    // Execute the respective boundary setting action ONLY if we actually moved.
    // This prevents a static click (or double-click) from accidentally warping boundaries.
    if (endInternal !== dragStartInternal) {
      if (activeDragMode === '5prime') {
        await sendAction('z');
      } else if (activeDragMode === '3prime') {
        await sendAction('x');
      }
    }

    activeDragMode = null;
  });

  seqContainer.addEventListener('dblclick', async (e) => {
    const el = e.target.closest('[data-bio]');
    if (!el) return;
    const bioPos = el.getAttribute('data-bio');
    if (!bioPos) return;

    // If we're in exon editing mode, exit it FIRST so the jump 
    // doesn't accidentally pull the exon boundary with it.
    if (currentState && currentState.step === 3) {
      await sendAction(' ', { force: true });
    }

    sendAction(`ctrlg:${bioPos}`);
  });

  function clearDragHighlight() {
    seqContainer.querySelectorAll('.drag-cursor').forEach(el => {
      el.classList.remove('ring-2', 'ring-blue-500', 'ring-inset', 'drag-cursor');
    });
  }

  // ===== Keyboard shortcuts =====
  document.addEventListener('keydown', (e) => {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
    if (overviewOpen()) {
      if (e.key === 'Escape' || e.key === 'v') closeOverview();
      return;
    }
    // Don't handle keys when modal is open
    if (!document.getElementById('exit-modal').classList.contains('hidden')) return;

    const keyMap = {
      'ArrowLeft': 'kl',
      'ArrowRight': 'kr',
      'ArrowUp': 'ku',
      'ArrowDown': 'kd',
      ' ': ' ',
      'z': 'z',
      'x': 'x',
      'a': 'a',
      'o': 'o',
      'p': 'p',
      'm': 'm',
      'k': 'k',
      'l': 'l',
      ',': ',',
      '.': '.',
      'd': 'd',
      'e': 'e',
      'r': 'r',
      's': 's',
      'h': 'h',
      'y': 'y',
      '<': '<',
      '>': '>',
      'F2': 'k2',
      'F3': 'k3',
      'f': 'f',
      'r': 'r',
      'w': 'w',
    };

    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
      e.preventDefault();
      undoAction();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
      e.preventDefault();
      setNucleotideSearch();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') {
      e.preventDefault();
      setPeptideSearch();
    } else if (keyMap[e.key] && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      const mapped = keyMap[e.key];
      if (mapped === 'w') {
        promptAction('w', 'Enter warning message for current exon:', { allowEmpty: true });
      } else {
        sendAction(mapped);
      }
    } else if ((e.key === 'n' || e.key === 'b') && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      gotoWarning(e.key === 'n' ? 1 : -1);
    } else if (e.key === 'v' && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      openOverview();
    } else if (e.key === 'q' && !e.ctrlKey && !e.metaKey) {
      exitGenetuner();
    }
  });

  function toggleAdvanced() {
    const panel = document.getElementById('advanced-panel');
    const chevron = document.getElementById('advanced-chevron');
    panel.classList.toggle('hidden');
    chevron.style.transform = panel.classList.contains('hidden') ? '' : 'rotate(180deg)';
  }

  function setNucleotideSearch() {
    const pattern = prompt('Enter nucleotide pattern (Perl regex, e.g. ATG, [AC]TG):');
    if (pattern === null) return;
    const display = document.getElementById('search-pattern-display');
    display.textContent = `Nucleotide: ${pattern}`;
    display.classList.remove('hidden');
    sendAction(`ctrlf:${pattern}`);
  }

  function setPeptideSearch() {
    const pattern = prompt('Enter peptide pattern (Perl regex, e.g. R.C, [LI]P):');
    if (pattern === null) return;
    const display = document.getElementById('search-pattern-display');
    display.textContent = `Peptide: ${pattern}`;
    display.classList.remove('hidden');
    sendAction(`ctrlb:${pattern}`);
  }

  // ===== Cleanup on page leave =====
  window.addEventListener("beforeunload", (e) => {
    if (sessionId && !isExiting) {
      // Send a beacon to close the session as draft (autosave was already done)
      const data = new FormData();
      data.append('session_id', sessionId);
      data.append('gene', gene);
      data.append('completed', 'false');
      navigator.sendBeacon(`/projects/${project}/genetuner/close`, data);
    }
  });

  // ===== Boot =====
  applyAAGuideVisibility();
  applyReferenceProteinVisibility();
  updateViewportBP();
  startSession();
