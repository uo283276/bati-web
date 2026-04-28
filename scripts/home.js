  function notify(title, message, type = 'success') {
    if (typeof window.showToast === 'function') {
      window.showToast(title, message, type);
    } else {
      console[type === 'success' ? 'log' : 'error'](`${title}: ${message}`);
    }
  }

  async function readJsonResponse(response) {
    const text = await response.text();
    if (!text) return {};
    try {
      return JSON.parse(text);
    } catch (err) {
      return { detail: text };
    }
  }

  window.addEventListener('DOMContentLoaded', () => {
    const params = new URLSearchParams(window.location.search);
    const msg = params.get('msg');
    if (msg) {
      const isWarning = msg.toLowerCase().includes('not found') || msg.toLowerCase().includes('did you mean') || msg.toLowerCase().includes('failed');
      notify(isWarning ? 'Download Warning' : 'Notice', msg, isWarning ? 'error' : 'success');
      window.history.replaceState({}, document.title, window.location.pathname);
    }

    document.querySelectorAll('[data-summary-project]').forEach((button) => {
      button.addEventListener('click', () => {
        window.runSummary(button.dataset.summaryProject, button.dataset.summaryIndex);
      });
    });
  });

  window.loadTbex = async function(gtFilename, loopIndex) {
    const btn = document.getElementById(`btn-tbex-${loopIndex}`);
    const statusEl = document.getElementById(`status-tbex-${loopIndex}`);
    const originalContent = btn.innerHTML;

    btn.disabled = true;
    btn.classList.add('opacity-50', 'cursor-not-allowed');
    btn.innerHTML = `<span class="inline-block animate-spin mr-2">↻</span> Starting...`;
    if (statusEl) { statusEl.textContent = 'Starting TBEX...'; statusEl.classList.remove('hidden'); }

    try {
      const startRes = await fetch(`/projects/${gtFilename}/tbex-load`, { method: 'POST' });
      if (!startRes.ok) {
        const err = await readJsonResponse(startRes);
        notify('Error', err.detail || 'Failed to start TBEX', 'error');
        return;
      }
      
      let elapsed = 0;
      const maxWait = 300;
      while (elapsed < maxWait) {
        await new Promise(r => setTimeout(r, 3000));
        elapsed += 3;
        if (statusEl) statusEl.textContent = `TBEX running... (${elapsed}s)`;
        const pollRes = await fetch(`/projects/${gtFilename}/tbex-status`);
        if (!pollRes.ok) continue;
        const pollData = await pollRes.json();
        if (pollData.status === 'running') continue;
        if (pollData.status === 'success') {
          notify('TBEX Complete', pollData.message, 'success');
          setTimeout(() => window.location.reload(), 1500);
          return;
        }
        if (pollData.status === 'error') {
          notify('TBEX Error', pollData.message, 'error');
          return;
        }
      }
    } catch (err) {
      notify('Error', 'Network error: ' + err.message, 'error');
    } finally {
      btn.disabled = false;
      btn.classList.remove('opacity-50', 'cursor-not-allowed');
      btn.innerHTML = originalContent;
      if (statusEl) statusEl.classList.add('hidden');
    }
  }

  window.addGeneCopy = async function(projectName, geneName) {
    if (!confirm(`Create a copy of gene ${geneName}?`)) return;
    try {
      const res = await fetch(`/projects/${projectName}/genes/${geneName}/copy`, { method: 'POST' });
      const data = await readJsonResponse(res);
      if (res.ok && data.status === 'success') {
        notify('Success', data.message, 'success');
        setTimeout(() => window.location.reload(), 1000);
      } else {
        notify('Error', data.detail || data.message || 'Failed to create copy', 'error');
      }
    } catch (err) {
      notify('Error', 'Network error: ' + err.message, 'error');
    }
  }

  window.runSummary = async function(gtFilename, loopIndex) {
    const btn = document.getElementById(`btn-summary-${loopIndex}`);
    if (!btn) {
      console.error(`[Summary] Button btn-summary-${loopIndex} not found`);
      return;
    }
    const originalContent = btn.innerHTML;
    btn.disabled = true;
    btn.classList.add('opacity-50', 'cursor-not-allowed');
    btn.innerHTML = `<span class="inline-block animate-spin mr-2">↻</span> Summarizing...`;

    try {
      const projectRef = encodeURIComponent(gtFilename);
      const res = await fetch(`/projects/${projectRef}/summary`, { method: 'POST' });
      const data = await readJsonResponse(res);
      if (res.ok && data.status === 'success') {
        notify('Summary Complete', 'The project summary has been generated.', 'success');
        setTimeout(() => window.location.reload(), 1500);
      } else {
        notify('Error', data.detail || data.message || 'Failed to create summary', 'error');
      }
    } catch (err) {
      notify('Error', 'Network error: ' + err.message, 'error');
    } finally {
      btn.disabled = false;
      btn.classList.remove('opacity-50', 'cursor-not-allowed');
      btn.innerHTML = originalContent;
    }
  }
