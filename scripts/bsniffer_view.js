  function toggleGeneList() {
    document.getElementById('geneDropdown').classList.toggle('hidden');
  }

  function handleManualEntry(event) {
    event.preventDefault();
    const combination = prompt('Enter combination (e.g. 0, 1, 2, 3 or 0 1 2 3):');
    if (combination === null || combination.trim() === '') return false;
    const trimmed = combination.trim();
    const confirmed = confirm(`Do you confirm "${trimmed}" as your desired combination of hits?`);
    if (!confirmed) return false;
    document.getElementById('manualCombinationInput').value = trimmed;
    event.target.submit();
    return false;
  }

  function filterGenes() {
    const input = document.getElementById('geneSearch').value.toLowerCase();
    document.querySelectorAll('.gene-item').forEach(item => {
      const name = item.getAttribute('data-name') || '';
      item.style.display = name.includes(input) ? '' : 'none';
    });
    document.getElementById('geneDropdown').classList.remove('hidden');
  }

  document.addEventListener('click', function(event) {
    if (!document.getElementById('gene-selector').contains(event.target)) {
      document.getElementById('geneDropdown').classList.add('hidden');
    }
  });

  window.addEventListener('DOMContentLoaded', () => {
    const params = new URLSearchParams(window.location.search);
    const msg = params.get('msg');
    if (msg) {
      showToast('Notice', msg, 'success');
      params.delete('msg');
      const newSearch = params.toString() ? '?' + params.toString() : '';
      window.history.replaceState({}, document.title, window.location.pathname + newSearch);
    }
  });
