// ---------------------------------------------------------------------------
// BSniffer view — AJAX-driven state updates
// ---------------------------------------------------------------------------
// All action buttons now send their commands via fetch() instead of a full
// form POST + page reload.  After each action the new state is fetched from
// /bsniffer/state and only the relevant DOM nodes are updated.  The TBN
// panel's scrollTop is then set to 0 (new content, always start at top).
// ---------------------------------------------------------------------------

(function () {
  // ── Bootstrap ──────────────────────────────────────────────────────────────
  const script = document.currentScript
    || document.querySelector('script[src$="bsniffer_view.js"]');

  // The script tag carries the initial values so we do not have to re-read
  // them from the DOM after updates that may change displayed text.
  let projectName = script?.dataset.project || '';
  let sessionId   = script?.dataset.session  || '';

  const actionUrl = () =>
    `/projects/${projectName}.gt/bsniffer/action`;
  const stateUrl  = () =>
    `/projects/${projectName}/bsniffer/state?session_id=${sessionId}`;

  // ── DOM helpers ────────────────────────────────────────────────────────────
  function setBusy(busy) {
    const el = document.getElementById('bsniffer-busy');
    if (!el) return;
    el.classList.toggle('hidden', !busy);
    document.querySelectorAll('.bsniffer-action, #btn-enter-manually')
      .forEach(b => { b.disabled = busy; });
  }

  // Escapes text for safe insertion into innerHTML (entities display correctly)
  function escapeHtml(str) {
    return str
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function applyState(data) {
    setText('card-gene',        data.gene_name        ?? '—');
    setText('card-contig',      data.contig_name      ?? '—');
    setText('card-combination', data.combination      ?? '—');
    setText('card-raw-score',   data.raw_score        ?? '—');
    setText('card-combo-hits',  data.combination_hits ?? '—');

    const pre       = document.getElementById('tbn-pre');
    const container = document.getElementById('tbn-scroll-container');
    if (!pre || !container) return;

    const tbn    = data.tbn_content  ?? '';
    const contig = data.contig_name  ?? '';
    const marker = '>' + contig;
    const idx    = contig ? tbn.indexOf(marker) : -1;

    if (idx !== -1) {
      // Inject a zero-width anchor span at the contig header so we can
      // measure its exact position after layout.
      pre.innerHTML =
        escapeHtml(tbn.slice(0, idx)) +
        '<span id="tbn-contig-anchor"></span>' +
        escapeHtml(tbn.slice(idx));

      container.scrollTop = 0;          // reset first so rects are predictable
      requestAnimationFrame(() => {
        const anchor = document.getElementById('tbn-contig-anchor');
        if (!anchor) return;
        const cRect = container.getBoundingClientRect();
        const aRect = anchor.getBoundingClientRect();
        // aRect.top - cRect.top = pixels from container top to anchor
        // (valid because scrollTop is 0 at this point)
        container.scrollTop = aRect.top - cRect.top - 8;
      });
    } else {
      // Single-contig file or contig not found — just show from the top
      pre.textContent = tbn;
      container.scrollTop = 0;
    }
  }

  function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = value;
  }

  // ── Core AJAX flow ─────────────────────────────────────────────────────────
  async function runAction(action, extraBody = {}) {
    setBusy(true);
    try {
      const body = new URLSearchParams({
        action,
        session_id: sessionId,
        ...extraBody,
      });

      const res = await fetch(actionUrl(), {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body,
      });

      if (!res.ok) {
        const err = await res.text().catch(() => res.statusText);
        showToast('Error', `Action failed: ${err}`, 'error');
        setBusy(false);
        return;
      }

      const data = await res.json();

      // Server signals a gene-level transition (accepted / skipped)
      if (data.redirect) {
        window.location.href = data.redirect;
        return;
      }

      // In-session action — poll for updated state
      await pollState();
    } catch (err) {
      showToast('Error', `Network error: ${err.message}`, 'error');
    } finally {
      setBusy(false);
    }
  }

  async function pollState(attempts = 8, delayMs = 250) {
    for (let i = 0; i < attempts; i++) {
      await sleep(i === 0 ? 100 : delayMs);
      try {
        const res = await fetch(stateUrl());
        if (!res.ok) continue;
        const data = await res.json();
        if (data.status === 'ready') {
          applyState(data);
          return;
        }
        // status === 'loading' — BSniffer hasn't emitted state yet, retry
      } catch (_) { /* retry */ }
    }
    // If we never got a ready state, do a hard reload as fallback
    window.location.reload();
  }

  function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

  // ── Button wiring ──────────────────────────────────────────────────────────
  document.addEventListener('DOMContentLoaded', () => {
    // Scroll TBN to the current contig on initial page load.
    // The content is server-rendered, so we inject the anchor and scroll
    // using the same helper as the AJAX path.
    const initContig = script?.dataset.contig || '';
    if (initContig) {
      const pre = document.getElementById('tbn-pre');
      const container = document.getElementById('tbn-scroll-container');
      if (pre && container) {
        const tbn    = pre.textContent;
        const marker = '>' + initContig;
        const idx    = tbn.indexOf(marker);
        if (idx !== -1) {
          pre.innerHTML =
            escapeHtml(tbn.slice(0, idx)) +
            '<span id="tbn-contig-anchor"></span>' +
            escapeHtml(tbn.slice(idx));
          container.scrollTop = 0;
          requestAnimationFrame(() => {
            const anchor = document.getElementById('tbn-contig-anchor');
            if (!anchor) return;
            const cRect = container.getBoundingClientRect();
            const aRect = anchor.getBoundingClientRect();
            container.scrollTop = aRect.top - cRect.top - 8;
          });
        }
      }
    }

    // Action buttons with optional confirmation
    document.querySelectorAll('.bsniffer-action').forEach(btn => {
      btn.addEventListener('click', async () => {
        const action  = btn.dataset.action;
        const confirm_msg = btn.dataset.confirm;
        if (confirm_msg && !confirm(confirm_msg)) return;

        // Accept / pass trigger a redirect to a new gene — handle specially
        if (action === 'accept_combination') {
          // These cause a session-level transition; we let the server redirect.
          await runAction(action);
          return;
        }
        if (action === 'pass_gene') {
          await runAction(action);
          return;
        }
        await runAction(action);
      });
    });

    // "Enter manually" button
    const manualBtn = document.getElementById('btn-enter-manually');
    if (manualBtn) {
      manualBtn.addEventListener('click', async () => {
        const combination = prompt('Enter combination (e.g. 0, 1, 2, 3 or 0 1 2 3):');
        if (!combination || combination.trim() === '') return;
        const trimmed = combination.trim();
        if (!confirm(`Do you confirm "${trimmed}" as your desired combination of hits?`)) return;
        await runAction('enter_manually', { manual_combination: trimmed });
      });
    }

    // Toast from URL param (e.g. after a redirect back to this page)
    const params = new URLSearchParams(window.location.search);
    const msg = params.get('msg');
    if (msg) {
      showToast('Notice', msg, 'success');
      params.delete('msg');
      const newSearch = params.toString() ? '?' + params.toString() : '';
      window.history.replaceState({}, document.title, window.location.pathname + newSearch);
    }
  });

  // ── Gene dropdown ──────────────────────────────────────────────────────────
  window.toggleGeneList = function () {
    document.getElementById('geneDropdown').classList.toggle('hidden');
  };

  window.filterGenes = function () {
    const input = document.getElementById('geneSearch').value.toLowerCase();
    document.querySelectorAll('.gene-item').forEach(item => {
      const name = item.getAttribute('data-name') || '';
      item.style.display = name.includes(input) ? '' : 'none';
    });
    document.getElementById('geneDropdown').classList.remove('hidden');
  };

  document.addEventListener('click', function (event) {
    const sel = document.getElementById('gene-selector');
    if (sel && !sel.contains(event.target)) {
      document.getElementById('geneDropdown').classList.add('hidden');
    }
  });

})();
