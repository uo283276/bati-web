    let activeInputId = null;
    let allowFiles = false;
    let currentPath = "";
    let parentPath = null;

    function validateProjectForm() {
        const workspaceRoot = document.getElementById('input-workspace').value.trim();
        const mode = document.querySelector('input[name="sequence_mode"]:checked').value;

        if (!workspaceRoot) {
            alert('Workspace root is required.');
            return false;
        }

        const isAbsolutePath = workspaceRoot.startsWith('/') || /^[A-Za-z]:[\\/]/.test(workspaceRoot) || workspaceRoot.startsWith('\\\\');
        if (!isAbsolutePath) {
            alert('Workspace root must be an absolute path.');
            return false;
        }

        if (mode === 'upload') {
            // Upload mode: prots_path is required
            const protsPath = document.getElementById('input-prots').value.trim();
            if (!protsPath) {
                alert('Please specify the path to protein sequences.');
                return false;
            }
        } else if (mode === 'ensembl') {
            // Ensembl mode: species and gene list are required
            const species = document.getElementById('input-species').value.trim();
            const geneList = document.getElementById('input-gene-list').value.trim();
            const protsPath = document.getElementById('input-prots-ensembl').value.trim();
            
            if (!species) {
                alert('Please specify the Ensembl species.');
                return false;
            }
            
            if (!geneList) {
                alert('Please provide a list of genes to download.');
                return false;
            }
            
            if (!protsPath) {
                alert('Please specify the output folder for protein sequences.');
                return false;
            }
        }

        const genomeMode = document.querySelector('input[name="genome_mode"]:checked');
        if (genomeMode && genomeMode.value === 'multi') {
            const rows = [...document.querySelectorAll('#genome-rows .genome-row')]
                .map(row => [row.querySelector('input[name="genome_labels"]').value.trim(),
                             row.querySelector('input[name="genome_paths"]').value.trim()])
                .filter(([label, path]) => label || path);
            if (!rows.length) {
                alert('Add at least one genome.');
                return false;
            }
            const incomplete = rows.find(([label, path]) => !label || !path);
            if (incomplete) {
                alert('Every genome needs a name and a FASTA file.');
                return false;
            }
            const labels = rows.map(([label]) => label.toLowerCase());
            if (new Set(labels).size !== labels.length) {
                alert('Each genome needs a different name.');
                return false;
            }
        }

        return true;
    }

    // --- One genome / several genomes ---
    // Hidden fields are disabled so the browser neither validates nor sends them.
    function toggleGenomeMode(mode) {
        const multi = mode === 'multi';
        const toggle = (id, show) => {
            const el = document.getElementById(id);
            if (!el) return;
            el.classList.toggle('hidden', !show);
            el.querySelectorAll('input, button').forEach(input => { input.disabled = !show; });
        };
        toggle('single-genome-folders', !multi);
        toggle('single-genome-db', !multi);
        toggle('multi-genome', multi);
        const help = document.getElementById('multi-genome-help');
        if (help) help.classList.toggle('hidden', !multi);
    }

    let genomeRowCounter = 1000;

    function addGenomeRow() {
        const rows = document.getElementById('genome-rows');
        const template = rows.querySelector('.genome-row');
        const row = template.cloneNode(true);
        const id = `genome-path-${genomeRowCounter++}`;
        row.querySelectorAll('input').forEach(input => { input.value = ''; input.disabled = false; });
        const pathInput = row.querySelector('input[name="genome_paths"]');
        pathInput.id = id;
        row.querySelector('button[onclick^="openFileBrowser"]').setAttribute('onclick', `openFileBrowser('${id}', true)`);
        rows.appendChild(row);
        row.querySelector('input[name="genome_labels"]').focus();
    }

    function removeGenomeRow(button) {
        const rows = document.querySelectorAll('#genome-rows .genome-row');
        const row = button.closest('.genome-row');
        if (rows.length > 1) {
            row.remove();
        } else {
            row.querySelectorAll('input').forEach(input => { input.value = ''; });
        }
    }

    // Suggest a genome name from the file name (GCF_904066995.2_P_reticulata.fna → GCF_904066995.2_P_reticulata).
    function suggestGenomeLabel(pathInput) {
        const labelInput = pathInput.closest('.genome-row')?.querySelector('input[name="genome_labels"]');
        if (!labelInput || labelInput.value.trim()) return;
        const fileName = pathInput.value.trim().split(/[\\/]/).pop() || '';
        const base = fileName.replace(/\.(fa|fna|fasta|fas|seq|txt)(\.gz)?$/i, '');
        labelInput.value = base.replace(/[^A-Za-z0-9_.-]+/g, '_').replace(/__+/g, '_').slice(0, 32);
    }
    
    function openFileBrowser(inputId, _allowFiles) {
        activeInputId = inputId;
        allowFiles = _allowFiles;
        document.getElementById('file-modal-title').textContent = allowFiles ? 'Select File or Folder' : 'Select Folder';
        document.getElementById('file-modal').classList.remove('hidden');

        const activeInput = document.getElementById(inputId);
        const currentValue = activeInput ? activeInput.value.trim() : "";
        const workspaceRoot = document.getElementById('input-workspace').value.trim();

        if (inputId !== 'input-workspace' && !workspaceRoot) {
            closeFileBrowser();
            alert('Select a workspace root first.');
            document.getElementById('input-workspace').focus();
            return;
        }

        // After the workspace root is selected, every subsequent picker starts
        // there unless that specific field already has a path.
        loadPath(currentValue || workspaceRoot || "");
    }
    
    function closeFileBrowser() {
        document.getElementById('file-modal').classList.add('hidden');
    }
    
    function toggleContentMode(mode) {
        const uploadDiv = document.getElementById('content-upload');
        const ensemblDiv = document.getElementById('content-ensembl');
        
        if (mode === 'upload') {
            uploadDiv.classList.remove('hidden');
            ensemblDiv.classList.add('hidden');
        } else {
            uploadDiv.classList.add('hidden');
            ensemblDiv.classList.remove('hidden');
        }
    }

    // Auto-activate the correct tab panel on page load (needed when prefilling from error redirect)
    window.addEventListener('DOMContentLoaded', () => {
        const checked = document.querySelector('input[name="sequence_mode"]:checked');
        if (checked) toggleContentMode(checked.value);
        const genomeMode = document.querySelector('input[name="genome_mode"]:checked');
        if (genomeMode) toggleGenomeMode(genomeMode.value);
    });
    
    function goUp() {
        // "" is a valid parent: the list of folders shared with BATI Web.
        if (parentPath !== null && parentPath !== undefined) {
            loadPath(parentPath);
        }
    }
    
    function confirmSelection() {
        if (activeInputId && currentPath) {
            const input = document.getElementById(activeInputId);
            input.value = currentPath;
            input.dispatchEvent(new Event('change'));
            closeFileBrowser();
        }
    }
    
    async function loadPath(path) {
        const listContainer = document.getElementById('file-list-container');
        listContainer.innerHTML = '<div class="p-4 text-center text-slate-400 text-sm">Loading...</div>';
        
        try {
            const res = await fetch(`/api/fs/list?path=${encodeURIComponent(path)}`);
            if (!res.ok) throw new Error('Failed to load directory');
            const data = await res.json();

            // Internal navigation uses absolute path
            parentPath = data.parent_path;
            // Always store the absolute path in form inputs.
            currentPath = data.current_path || data.current_rel_path || "";
            
            // Show the absolute path to the user
            const displayPath = data.current_path || data.current_rel_path || "";
            document.getElementById('current-path-display').textContent = displayPath || 'Shared folders';
            document.getElementById('btn-up').disabled = parentPath === null || parentPath === undefined;
            
            listContainer.innerHTML = '';
            
            if (data.items.length === 0) {
                listContainer.innerHTML = '<div class="p-4 text-center text-slate-400 text-sm italic">Empty Directory</div>';
                return;
            }

            // Build each row with DOM APIs so arbitrary filenames are displayed
            // as text, not interpreted as markup.
            data.items.forEach(item => {
                // If we don't allow files, only show directories
                if (!allowFiles && !item.is_dir) return;
                
                const el = document.createElement('div');
                el.className = "flex items-center gap-3 p-2 hover:bg-slate-50 rounded cursor-pointer group";
                
                // Icon
                let stroke = item.is_dir ? 'stroke-amber-400 fill-amber-100' : 'stroke-slate-400';
                let iconPath = item.is_dir 
                    ? '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z"/>'
                    : '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M7 21h10a2 2 0 002-2V9.414a1 1 0 00-.293-.707l-5.414-5.414A1 1 0 0012.586 3H7a2 2 0 00-2 2v14a2 2 0 002 2z"/>';
                
                el.innerHTML = `<svg class="w-5 h-5 ${stroke}" fill="none" viewBox="0 0 24 24">${iconPath}</svg>`;
                const nameEl = document.createElement('span');
                nameEl.className = 'text-sm font-medium text-slate-700 flex-1 truncate select-none';
                nameEl.textContent = item.name;
                el.appendChild(nameEl);
                if (item.is_dir) {
                    const enterEl = document.createElement('span');
                    enterEl.className = 'text-xs text-blue-500 opacity-0 group-hover:opacity-100 transition-opacity';
                    enterEl.textContent = 'Enter ->';
                    el.appendChild(enterEl);
                }
                
                el.onclick = () => {
                    // Temporarily select visually
                    Array.from(listContainer.children).forEach(c => c.classList.remove('bg-blue-50', 'ring-1', 'ring-blue-200'));
                    el.classList.add('bg-blue-50', 'ring-1', 'ring-blue-200');
                    currentPath = item.path;
                    document.getElementById('current-path-display').textContent = currentPath;
                };
                
                if (item.is_dir) {
                    el.ondblclick = () => {
                        loadPath(item.path);
                    };
                }
                
                listContainer.appendChild(el);
            });
            
        } catch (err) {
            console.error('[FileBrowser] Error:', err);
            listContainer.innerHTML = `<div class="p-4 text-center text-red-500 text-sm">Error: ${err.message}</div>`;
        }
    }

    // --- Species Autocomplete logic ---
    const speciesSearchInput = document.getElementById('species-search');
    const speciesResultsDiv = document.getElementById('species-autocomplete-results');
    const speciesInput = document.getElementById('input-species');
    
    let allSpecies = null;
    let speciesToTaxid = {};
    let fetchingSpecies = false;

    async function ensureSpeciesData() {
        if (allSpecies || fetchingSpecies) return;
        fetchingSpecies = true;
        try {
            const res = await fetch('https://rest.ensembl.org/info/species?content-type=application/json');
            if (res.ok) {
                const data = await res.json();
                allSpecies = data.species;
                allSpecies.forEach(s => {
                    if (s.name && s.taxon_id) {
                        speciesToTaxid[s.name.toLowerCase()] = s.taxon_id;
                    }
                });
            }
        } catch (err) {
            console.error('Error fetching species:', err);
        }
        fetchingSpecies = false;
    }

    if (speciesSearchInput) {
        speciesSearchInput.addEventListener('input', async (e) => {
            const query = e.target.value.trim().toLowerCase();
            if (query.length < 2) {
                speciesResultsDiv.classList.add('hidden');
                return;
            }

            // Fetch lazily once
            if (!allSpecies) {
                speciesResultsDiv.innerHTML = '<div class="px-3 py-2 text-sm text-slate-500 text-center">Loading Ensembl species...</div>';
                speciesResultsDiv.classList.remove('hidden');
                await ensureSpeciesData();
            }

            if (!allSpecies) return; // Still loading or failed

            const matches = allSpecies.filter(s => 
                (s.name && s.name.toLowerCase().includes(query)) || 
                (s.display_name && s.display_name.toLowerCase().includes(query)) ||
                (s.common_name && s.common_name.toLowerCase().includes(query))
            ).slice(0, 10);

            if (matches.length > 0) {
                speciesResultsDiv.innerHTML = matches.map(s => `
                    <div class="px-3 py-2 cursor-pointer hover:bg-slate-50 border-b border-slate-100 last:border-0 species-item" data-name="${s.name}">
                        <div class="font-medium text-slate-800">${s.name}</div>
                        <div class="text-xs text-slate-500 truncate mt-0.5">${s.display_name || s.common_name || ''}</div>
                    </div>
                `).join('');
                speciesResultsDiv.classList.remove('hidden');

                // Add click listeners
                document.querySelectorAll('.species-item').forEach(item => {
                    item.addEventListener('click', () => {
                        const name = item.getAttribute('data-name');
                        let currentText = speciesInput.value.trim();
                        
                        if (currentText.length > 0) {
                            if (!currentText.endsWith(',')) {
                                currentText += ', ';
                            } else {
                                currentText += ' ';
                            }
                        }
                        currentText += name;
                        speciesInput.value = currentText;
                        
                        speciesSearchInput.value = '';
                        speciesResultsDiv.classList.add('hidden');
                        speciesInput.focus();
                    });
                });
            } else {
                speciesResultsDiv.innerHTML = '<div class="px-3 py-2 text-sm text-slate-500 text-center">No matching species found</div>';
                speciesResultsDiv.classList.remove('hidden');
            }
        });

        // Hide dropdown when clicking outside
        document.addEventListener('click', (e) => {
            if (speciesSearchInput && !speciesSearchInput.contains(e.target) && !speciesResultsDiv.contains(e.target)) {
                speciesResultsDiv.classList.add('hidden');
            }
        });
    }

    // --- Gene Autocomplete logic ---
    const geneSearchInput = document.getElementById('gene-search');
    const geneResultsDiv = document.getElementById('gene-autocomplete-results');
    const geneTextarea = document.getElementById('input-gene-list');
    let debounceTimeout = null;
    let geneSearchRequestId = 0;

    if (geneSearchInput) {
        geneSearchInput.addEventListener('input', (e) => {
            const query = e.target.value.trim();
            geneSearchRequestId += 1;
            const requestId = geneSearchRequestId;

            if (query.length < 2) {
                geneResultsDiv.classList.add('hidden');
                return;
            }

            clearTimeout(debounceTimeout);
            debounceTimeout = setTimeout(async () => {
                try {
                    await ensureSpeciesData();
                    const speciesValue = document.getElementById('input-species').value.trim();
                    
                    function buildGeneSearchUrl(searchQuery) {
                        let url = `https://mygene.info/v3/query?q=${encodeURIComponent(searchQuery)}&fetch_all=false&fields=symbol,name&size=20`;

                        if (speciesValue) {
                            const taxids = speciesValue.split(',')
                                .map(s => s.trim().toLowerCase())
                                .map(s => speciesToTaxid[s])
                                .filter(t => t);
                            
                            if (taxids.length > 0) {
                                url += `&species=${encodeURIComponent(taxids.join(','))}`;
                            } else {
                                // Fallback if no taxids found yet (could be scientific names but MyGeneInfo is picky)
                                url += `&species=${encodeURIComponent(speciesValue)}`;
                            }
                        }

                        return url;
                    }

                    async function fetchGeneHits(searchQuery) {
                        const url = buildGeneSearchUrl(searchQuery);
                        const res = await fetch(url);
                        if (!res.ok) throw new Error('Network response was not ok');
                        const data = await res.json();
                        return data.hits || [];
                    }

                    function geneHitRank(hit) {
                        const normalizedQuery = query.toLowerCase();
                        const symbol = (hit.symbol || '').toLowerCase();
                        const name = (hit.name || '').toLowerCase();
                        let rank = 10;

                        if (symbol === normalizedQuery) rank = 0;
                        else if (symbol.startsWith(normalizedQuery)) rank = 1;
                        else if (symbol.includes(normalizedQuery)) rank = 2;
                        else if (name.startsWith(normalizedQuery)) rank = 3;
                        else if (name.includes(normalizedQuery)) rank = 4;

                        if (symbol.startsWith('loc') && !normalizedQuery.startsWith('loc')) {
                            rank += 20;
                        }

                        return rank;
                    }

                    const [symbolHits, broadHits] = await Promise.all([
                        fetchGeneHits(`symbol:${query}*`),
                        fetchGeneHits(`${query}*`)
                    ]);
                    const hitsBySymbol = new Map();

                    [...symbolHits, ...broadHits].forEach(hit => {
                        if (!hit.symbol) return;
                        const key = hit.symbol.toLowerCase();
                        const existing = hitsBySymbol.get(key);
                        if (!existing || geneHitRank(hit) < geneHitRank(existing)) {
                            hitsBySymbol.set(key, hit);
                        }
                    });

                    const uniqueHits = Array.from(hitsBySymbol.values())
                        .sort((a, b) => {
                            const rankDiff = geneHitRank(a) - geneHitRank(b);
                            if (rankDiff !== 0) return rankDiff;
                            const lengthDiff = String(a.symbol).length - String(b.symbol).length;
                            if (lengthDiff !== 0) return lengthDiff;
                            return (b._score || 0) - (a._score || 0);
                        })
                        .slice(0, 10);

                    if (requestId !== geneSearchRequestId) return;
                    
                    if (uniqueHits.length > 0) {
                        geneResultsDiv.innerHTML = uniqueHits.map(hit => `
                            <div class="px-3 py-2 cursor-pointer hover:bg-slate-50 border-b border-slate-100 last:border-0 gene-item" data-symbol="${hit.symbol}">
                                <div class="font-medium text-slate-800">${hit.symbol}</div>
                                <div class="text-xs text-slate-500 truncate mt-0.5">${hit.name || ''}</div>
                            </div>
                        `).join('');
                        geneResultsDiv.classList.remove('hidden');

                        // Add click listeners
                        document.querySelectorAll('.gene-item').forEach(item => {
                            item.addEventListener('click', () => {
                                const symbol = item.getAttribute('data-symbol');
                                let currentText = geneTextarea.value;
                                
                                // Append appropriately
                                if (currentText.length > 0 && !currentText.endsWith('\n')) {
                                    currentText += '\n';
                                }
                                currentText += symbol + '\n';
                                geneTextarea.value = currentText;
                                
                                // Clear
                                geneSearchInput.value = '';
                                geneResultsDiv.classList.add('hidden');
                                geneTextarea.focus();
                            });
                        });
                    } else {
                        geneResultsDiv.innerHTML = '<div class="px-3 py-2 text-sm text-slate-500 text-center">No matching genes found</div>';
                        geneResultsDiv.classList.remove('hidden');
                    }
                } catch (error) {
                    console.error('Error fetching gene data:', error);
                }
            }, 300); // 300ms debounce
        });

        // Hide dropdown when clicking outside
        document.addEventListener('click', (e) => {
            if (!geneSearchInput.contains(e.target) && !geneResultsDiv.contains(e.target)) {
                geneResultsDiv.classList.add('hidden');
            }
        });
    }
