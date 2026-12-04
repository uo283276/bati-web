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

  const expandedProjectsKey = 'bati.home.expandedProjects';

  function readExpandedProjects() {
    try {
      const parsed = JSON.parse(localStorage.getItem(expandedProjectsKey) || '[]');
      return Array.isArray(parsed) ? new Set(parsed.filter(Boolean)) : new Set();
    } catch (err) {
      return new Set();
    }
  }

  function writeExpandedProjects(projects) {
    localStorage.setItem(expandedProjectsKey, JSON.stringify([...projects]));
  }

  function setProjectDetailsOpen(button, isOpen) {
    const details = document.getElementById(button.dataset.detailsId);
    const icon = document.getElementById(button.dataset.iconId);
    if (!details) return;
    details.classList.toggle('hidden', !isOpen);
    if (icon) icon.classList.toggle('rotate-180', isOpen);
    button.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
  }

  function initProjectDetailsState() {
    const expandedProjects = readExpandedProjects();
    document.querySelectorAll('[data-project-toggle]').forEach((button) => {
      const projectName = button.dataset.projectToggle;
      const isOpen = expandedProjects.has(projectName);
      setProjectDetailsOpen(button, isOpen);

      button.addEventListener('click', () => {
        const current = readExpandedProjects();
        const nextOpen = !current.has(projectName);
        if (nextOpen) {
          current.add(projectName);
        } else {
          current.delete(projectName);
        }
        writeExpandedProjects(current);
        setProjectDetailsOpen(button, nextOpen);
      });
    });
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

    initProjectDetailsState();
  });

  // TBEX can run for several projects at once (e.g. every genome of a
  // multi-genome project). The page reloads to show the new genes only when
  // no other TBEX it is following is still running.
  let tbexRunning = 0;
  let reloadWhenIdle = false;

  function setTbexBusy(loopIndex, busy, label) {
    const btn = document.getElementById(`btn-tbex-${loopIndex}`);
    const statusEl = document.getElementById(`status-tbex-${loopIndex}`);
    if (!btn) return;
    if (busy) {
      if (!btn.dataset.originalContent) btn.dataset.originalContent = btn.innerHTML;
      btn.disabled = true;
      btn.classList.add('opacity-50', 'cursor-not-allowed');
      btn.innerHTML = `<span class="inline-block animate-spin mr-2">↻</span> ${label}`;
      if (statusEl) statusEl.classList.remove('hidden');
    } else {
      btn.disabled = false;
      btn.classList.remove('opacity-50', 'cursor-not-allowed');
      if (btn.dataset.originalContent) btn.innerHTML = btn.dataset.originalContent;
      if (statusEl) statusEl.classList.add('hidden');
    }
  }

  async function followTbex(gtFilename, loopIndex) {
    const statusEl = document.getElementById(`status-tbex-${loopIndex}`);
    tbexRunning += 1;
    setTbexBusy(loopIndex, true, 'Running...');
    try {
      let elapsed = 0;
      const maxWait = 1800;
      while (elapsed < maxWait) {
        await new Promise(r => setTimeout(r, 3000));
        elapsed += 3;
        if (statusEl) statusEl.textContent = `TBEX running... (${elapsed}s)`;
        const pollRes = await fetch(`/projects/${gtFilename}/tbex-status`);
        if (!pollRes.ok) continue;
        const pollData = await pollRes.json();
        if (pollData.status === 'running') continue;
        if (pollData.status === 'success') {
          notify('TBEX Complete', `${gtFilename}: ${pollData.message}`, 'success');
          reloadWhenIdle = true;
        } else if (pollData.status === 'error') {
          notify('TBEX Error', `${gtFilename}: ${pollData.message}`, 'error');
        }
        // 'not_started': the result was already collected elsewhere (another tab).
        return;
      }
    } catch (err) {
      notify('Error', 'Network error: ' + err.message, 'error');
    } finally {
      tbexRunning -= 1;
      setTbexBusy(loopIndex, false);
      if (tbexRunning === 0 && reloadWhenIdle) {
        setTimeout(() => { if (tbexRunning === 0) window.location.reload(); }, 1500);
      }
    }
  }

  window.loadTbex = async function(gtFilename, loopIndex) {
    setTbexBusy(loopIndex, true, 'Starting...');
    const statusEl = document.getElementById(`status-tbex-${loopIndex}`);
    if (statusEl) statusEl.textContent = 'Starting TBEX...';
    try {
      const startRes = await fetch(`/projects/${gtFilename}/tbex-load`, { method: 'POST' });
      if (!startRes.ok) {
        const err = await readJsonResponse(startRes);
        notify('Error', err.detail || 'Failed to start TBEX', 'error');
        setTbexBusy(loopIndex, false);
        return;
      }
    } catch (err) {
      notify('Error', 'Network error: ' + err.message, 'error');
      setTbexBusy(loopIndex, false);
      return;
    }
    followTbex(gtFilename, loopIndex);
  }

  // After a reload, keep following the TBEX runs that are still going.
  window.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('[data-tbex-running="1"]').forEach(btn => {
      followTbex(btn.dataset.tbexProject, btn.dataset.tbexIndex);
    });
  });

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

  window.renameProjectGene = async function(projectName, geneName) {
    const newName = prompt(`Rename ${geneName} to:`, geneName);
    if (newName === null) return;
    const trimmed = newName.trim();
    if (!trimmed || trimmed === geneName) return;

    const data = new FormData();
    data.append('new_gene_name', trimmed);

    try {
      const res = await fetch(`/projects/${encodeURIComponent(projectName)}/genes/${encodeURIComponent(geneName)}/rename`, {
        method: 'POST',
        body: data,
      });
      const payload = await readJsonResponse(res);
      if (res.ok && payload.status === 'success') {
        notify('Gene renamed', `${geneName} is now ${trimmed}.`, 'success');
        setTimeout(() => window.location.reload(), 700);
      } else {
        notify('Error', payload.detail || 'Failed to rename gene', 'error');
      }
    } catch (err) {
      notify('Error', 'Network error: ' + err.message, 'error');
    }
  }

  window.addProjectNote = async function(event, projectName, loopIndex) {
    event.preventDefault();
    const input = document.getElementById(`note-input-${loopIndex}`);
    const text = input ? input.value.trim() : '';
    if (!text) {
      notify('Note empty', 'Write a note before adding it.', 'error');
      return;
    }

    const data = new FormData();
    data.append('note_text', text);

    try {
      const res = await fetch(`/projects/${encodeURIComponent(projectName)}/notes`, {
        method: 'POST',
        body: data,
      });
      const payload = await readJsonResponse(res);
      if (res.ok && payload.status === 'success') {
        notify('Note added', 'Project note saved.', 'success');
        setTimeout(() => window.location.reload(), 500);
      } else {
        notify('Error', payload.detail || 'Failed to save note', 'error');
      }
    } catch (err) {
      notify('Error', 'Network error: ' + err.message, 'error');
    }
  }

  window.deleteProjectNote = async function(projectName, noteId) {
    if (!confirm('Delete this project note?')) return;

    try {
      const res = await fetch(`/projects/${encodeURIComponent(projectName)}/notes/${encodeURIComponent(noteId)}`, {
        method: 'DELETE',
      });
      const payload = await readJsonResponse(res);
      if (res.ok && payload.status === 'success') {
        notify('Note deleted', 'Project note removed.', 'success');
        setTimeout(() => window.location.reload(), 500);
      } else {
        notify('Error', payload.detail || 'Failed to delete note', 'error');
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
