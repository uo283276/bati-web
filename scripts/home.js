  window.addEventListener('DOMContentLoaded', () => {
    const params = new URLSearchParams(window.location.search);
    const msg = params.get('msg');
    if (msg) {
      const isWarning = msg.toLowerCase().includes('not found') || msg.toLowerCase().includes('did you mean') || msg.toLowerCase().includes('failed');
      showToast(isWarning ? 'Download Warning' : 'Notice', msg, isWarning ? 'error' : 'success');
      window.history.replaceState({}, document.title, window.location.pathname);
    }
  });

  async function loadTbex(gtFilename, loopIndex) {
    const btn = document.getElementById(`btn-tbex-${loopIndex}`);
    const statusEl = document.getElementById(`status-tbex-${loopIndex}`);
    const originalContent = btn.innerHTML;

    // Disable button & show spinner
    btn.disabled = true;
    btn.classList.add('opacity-50', 'cursor-not-allowed');
    btn.innerHTML = `
            <svg class="animate-spin -ml-1 mr-2 h-4 w-4 text-slate-500" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
                <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
            </svg>
            Starting...
        `;
    if (statusEl) { statusEl.textContent = 'Starting TBEX...'; statusEl.classList.remove('hidden'); }

    try {
      // Start the background job
      const startRes = await fetch(`/projects/${gtFilename}/tbex-load`, { method: 'POST' });
      if (!startRes.ok) {
        const err = await startRes.json().catch(() => ({}));
        showToast('Error', err.detail || 'Failed to start TBEX', 'error');
        return;
      }
      const startData = await startRes.json();
      if (startData.status === 'error') {
        showToast('Error', startData.message || 'TBEX failed to start', 'error');
        return;
      }

      // Poll for completion
      if (statusEl) btn.innerHTML = `
                <svg class="animate-spin -ml-1 mr-2 h-4 w-4 text-slate-500" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                    <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
                    <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                </svg>
                Running TBEX...
            `;

      let elapsed = 0;
      const maxWait = 300; // 5 minutes max
      while (elapsed < maxWait) {
        await new Promise(r => setTimeout(r, 3000));
        elapsed += 3;

        if (statusEl) statusEl.textContent = `TBEX running... (${elapsed}s)`;

        const pollRes = await fetch(`/projects/${gtFilename}/tbex-status`);
        if (!pollRes.ok) continue;

        const pollData = await pollRes.json();

        if (pollData.status === 'running') continue;

        if (pollData.status === 'success') {
          showToast('✓ TBEX Complete', pollData.message, 'success');
          setTimeout(() => window.location.reload(), 1500);
          return;
        }

        if (pollData.status === 'error') {
          showToast('TBEX Error', pollData.message + (pollData.stderr ? '\n' + pollData.stderr.slice(0, 200) : ''), 'error');
          return;
        }
      }

      showToast('Timeout', 'TBEX is taking longer than expected. Check your runs directory.', 'error');

    } catch (err) {
      showToast('Error', 'Network or server error: ' + err.message, 'error');
    } finally {
      btn.disabled = false;
      btn.classList.remove('opacity-50', 'cursor-not-allowed');
      btn.innerHTML = originalContent;
      if (statusEl) statusEl.classList.add('hidden');
    }
  }

  async function addGeneCopy(projectName, geneName) {
    if (!confirm(`Create a copy of gene ${geneName}?`)) return;

    try {
      const res = await fetch(`/projects/${projectName}/genes/${geneName}/copy`, { method: 'POST' });
      const data = await res.json();

      if (res.ok && data.status === 'success') {
        showToast('Success', data.message, 'success');
        setTimeout(() => window.location.reload(), 1000);
      } else {
        showToast('Error', data.detail || data.message || 'Failed to create copy', 'error');
      }
    } catch (err) {
      showToast('Error', 'Network or server error: ' + err.message, 'error');
    }
  }
