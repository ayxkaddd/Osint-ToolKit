// Web search page (web_search.html)
document.addEventListener('DOMContentLoaded', function () {
    // --- Element References ---
    const searchInput = document.getElementById('searchInput');
    const inputType = document.getElementById('inputType');
    const previewButton = document.getElementById('previewButton');
    const previewPanel = document.getElementById('previewPanel');
    const dorksContainer = document.getElementById('dorksContainer');
    const previewValue = document.getElementById('previewValue');
    const runSearchButton = document.getElementById('runSearchButton');
    const editCustomButton = document.getElementById('editCustomButton');
    const customEditorPanel = document.getElementById('customEditorPanel');
    const customDorksTextarea = document.getElementById('customDorksTextarea');
    const runCustomSearchButton = document.getElementById('runCustomSearchButton');
    const cancelCustomButton = document.getElementById('cancelCustomButton');
    const loadingIndicator = document.getElementById('loadingIndicator');
    const loadingText = document.getElementById('loadingText');
    const statsContainer = document.getElementById('statsContainer');
    const resultsContainer = document.getElementById('resultsContainer');
    const errorToast = document.getElementById('errorToast');
    const errorMessage = document.getElementById('errorMessage');
    const errorClose = document.getElementById('errorClose');

    let currentPreviewData = null;

    // Google and Yandex run through SerpAPI (paid), DuckDuckGo needs no key
    const PAID_ENGINES = new Set(['google', 'yandex']);
    const ENGINE_NAMES = { google: 'Google', yandex: 'Yandex', duckduckgo: 'DuckDuckGo' };
    const ENGINE_ICONS = { google: 'magnifying-glass', yandex: 'globe', duckduckgo: 'shield-halved' };

    // --- Health Check ---
    // Without a SerpAPI key, DuckDuckGo is the engine that can run: pick it instead of Google
    async function checkHealth() {
        try {
            const res = await fetch('/web/health');
            const data = await res.json();
            if (data.api_key_configured) return;
            document.querySelectorAll('.engine-checkbox').forEach((cb) => {
                cb.checked = cb.value === 'duckduckgo';
            });
            document.getElementById('serpapiNote').classList.remove('hidden');
            updatePreviewButton();
        } catch (e) {
            // keep the engines as they are
        }
    }

    // --- Input Validation ---
    function updatePreviewButton() {
        const hasValue = searchInput.value.trim().length > 0;
        const hasEngine = document.querySelectorAll('.engine-checkbox:checked').length > 0;
        const enabled = hasValue && hasEngine;
        previewButton.disabled = !enabled;
        previewButton.classList.toggle('opacity-50', !enabled);
        previewButton.classList.toggle('cursor-not-allowed', !enabled);
    }
    searchInput.addEventListener('input', updatePreviewButton);
    document.querySelectorAll('.engine-checkbox').forEach((cb) => {
        cb.addEventListener('change', updatePreviewButton);
    });
    checkHealth();

    // --- Error Handling ---
    function showError(msg) {
        errorMessage.textContent = msg;
        errorToast.classList.remove('hidden');
        setTimeout(() => {
            errorToast.classList.add('hidden');
        }, 6000);
    }
    errorClose.addEventListener('click', () => {
        errorToast.classList.add('hidden');
    });

    // --- Loading ---
    function showLoading(text) {
        loadingText.textContent = text || 'Loading…';
        loadingIndicator.classList.remove('hidden');
    }
    function hideLoading() {
        loadingIndicator.classList.add('hidden');
    }

    // --- Get Selected Engines ---
    function getSelectedEngines() {
        return Array.from(document.querySelectorAll('.engine-checkbox:checked')).map((cb) => cb.value);
    }

    // --- Preview Flow ---
    previewButton.addEventListener('click', async function () {
        const value = searchInput.value.trim();
        const engines = getSelectedEngines();
        if (!value || engines.length === 0) return;

        previewPanel.classList.add('hidden');
        customEditorPanel.classList.add('hidden');
        statsContainer.classList.add('hidden');
        resultsContainer.innerHTML = '';
        showLoading('Generating dork queries...');

        try {
            const res = await fetch('/web/dorks/preview', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    value: value,
                    input_type: inputType.value,
                    engines: engines,
                }),
            });

            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.detail || 'Preview request failed');
            }

            const data = await res.json();
            currentPreviewData = data;
            renderPreview(data);
        } catch (e) {
            showError(e.message || 'Failed to generate dork preview');
        } finally {
            hideLoading();
        }
    });

    // Manual search in the browser: free, and sees results SerpAPI misses (logged-in views, images)
    function engineUrl(engine, dork) {
        if (engine === 'yandex') return `https://yandex.com/search/?text=${encodeURIComponent(dork)}`;
        if (engine === 'duckduckgo') return `https://duckduckgo.com/?q=${encodeURIComponent(dork)}`;
        return `https://www.google.com/search?q=${encodeURIComponent(dork)}`;
    }

    // --- Render Preview ---
    function renderPreview(data) {
        previewValue.textContent = data.value;
        dorksContainer.innerHTML = '';

        const dorksByEngine = data.dorks_by_engine || {};
        for (const [engine, dorks] of Object.entries(dorksByEngine)) {
            const engineBlock = document.createElement('div');
            engineBlock.className = 'space-y-2';
            engineBlock.innerHTML = `
                <div class="flex items-center gap-2 mb-3">
                    <i class="${faIcon(ENGINE_ICONS[engine] || 'globe')} w-4 text-gray-400 text-[14px] text-center" aria-hidden="true"></i>
                    <h4 class="text-sm font-bold uppercase tracking-wider text-gray-300">${escapeHtml(engine)}</h4>
                    <span class="text-xs text-gray-500">${dorks.length} dorks</span>
                </div>
            `;

            dorks.forEach((dork, idx) => {
                const dorkRow = document.createElement('div');
                dorkRow.className = 'flex items-center gap-2 group';
                dorkRow.innerHTML = `
                    <div class="flex-1 bg-gray-800 border border-gray-700/50 rounded-lg px-4 py-2.5 text-sm text-gray-300 overflow-x-auto whitespace-nowrap">
                        <code>${escapeHtml(dork)}</code>
                    </div>
                    <a href="${escapeAttr(engineUrl(engine, dork))}" target="_blank" rel="noopener noreferrer" class="shrink-0 p-2 rounded-lg bg-gray-800/50 border border-gray-700/50 hover:bg-gray-800 transition-colors" title="Open in ${escapeAttr(ENGINE_NAMES[engine] || engine)} (free)">
                        <i class="fas fa-arrow-up-right-from-square w-4 text-gray-400 text-[14px] text-center" aria-hidden="true"></i>
                    </a>
                    <button class="copy-dork-btn shrink-0 p-2 rounded-lg bg-gray-800/50 border border-gray-700/50 hover:bg-gray-800 transition-colors" data-dork="${escapeAttr(dork)}" title="Copy dork">
                        <i class="fas fa-copy w-4 text-gray-400 text-[14px] text-center" aria-hidden="true"></i>
                    </button>
                `;
                engineBlock.appendChild(dorkRow);
            });

            dorksContainer.appendChild(engineBlock);
        }

        // "Run all on DuckDuckGo and via SerpAPI (13 paid searches)"
        const engines = Object.keys(dorksByEngine);
        const paid = engines.filter((e) => PAID_ENGINES.has(e)).reduce((n, e) => n + dorksByEngine[e].length, 0);
        const places = [];
        if (engines.includes('duckduckgo')) places.push('on DuckDuckGo');
        if (paid) places.push('via SerpAPI');
        const count = paid
            ? `<span class="text-xs text-yellow-300/80">(${paid} paid searches)</span>`
            : `<span class="text-xs text-gray-400">(free)</span>`;
        runSearchButton.innerHTML = `<i class="fas fa-play w-4 text-[14px] text-center" aria-hidden="true"></i> Run all ${places.join(' and ')} ${count}`;
        previewPanel.classList.remove('hidden');
        bindCopyButtons();
    }

    // --- Copy Buttons ---
    function bindCopyButtons() {
        document.querySelectorAll('.copy-dork-btn').forEach((btn) => {
            btn.addEventListener('click', function () {
                const dork = this.getAttribute('data-dork');
                navigator.clipboard.writeText(dork).then(() => {
                    const icon = this.querySelector('i');
                    icon.classList.replace('fa-copy', 'fa-check');
                    setTimeout(() => icon.classList.replace('fa-check', 'fa-copy'), 1500);
                });
            });
        });
    }

    // --- Run search ---
    runSearchButton.addEventListener('click', async function () {
        const value = searchInput.value.trim();
        const engines = getSelectedEngines();
        if (!value || engines.length === 0) return;

        previewPanel.classList.add('hidden');
        customEditorPanel.classList.add('hidden');
        statsContainer.classList.add('hidden');
        resultsContainer.innerHTML = '';
        showLoading('Executing search across engines...');

        try {
            const res = await fetch('/web/search', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    value: value,
                    input_type: inputType.value,
                    engines: engines,
                    max_results_per_dork: 10,
                    rate_limit_delay: 1.0,
                }),
            });

            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.detail || 'Search request failed');
            }

            const data = await res.json();
            renderResults(data);
        } catch (e) {
            showError(e.message || 'Search failed');
        } finally {
            hideLoading();
        }
    });

    // --- Edit & run custom ---
    editCustomButton.addEventListener('click', function () {
        if (!currentPreviewData) return;

        const allDorks = [];
        const dorksByEngine = currentPreviewData.dorks_by_engine || {};
        for (const [engine, dorks] of Object.entries(dorksByEngine)) {
            dorks.forEach((d) => allDorks.push(d));
        }
        customDorksTextarea.value = allDorks.join('\n');
        customEditorPanel.classList.remove('hidden');
    });

    cancelCustomButton.addEventListener('click', function () {
        customEditorPanel.classList.add('hidden');
    });

    runCustomSearchButton.addEventListener('click', async function () {
        const dorks = customDorksTextarea.value
            .split('\n')
            .map((d) => d.trim())
            .filter((d) => d.length > 0);
        const engines = getSelectedEngines();
        if (dorks.length === 0) {
            showError('Enter at least one dork query');
            return;
        }
        if (engines.length === 0) {
            showError('Select at least one search engine');
            return;
        }

        previewPanel.classList.add('hidden');
        customEditorPanel.classList.add('hidden');
        statsContainer.classList.add('hidden');
        resultsContainer.innerHTML = '';
        showLoading('Running custom dork search…');

        try {
            const res = await fetch('/web/search/custom', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    dorks: dorks,
                    engines: engines,
                    max_results_per_dork: 10,
                    rate_limit_delay: 1.0,
                }),
            });

            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.detail || 'Custom search request failed');
            }

            const data = await res.json();
            renderResults(data);
        } catch (e) {
            showError(e.message || 'Custom search failed');
        } finally {
            hideLoading();
        }
    });

    // Saved results from this investigation can be re-opened here
    window.currentService = 'web_search';
    window.loadResultIntoView = (data) => renderResults(data);

    // --- Render Results ---
    function renderResults(data) {
        const results = data.results || [];
        const enginesUsed = new Set();
        const dorksUsed = new Set();

        results.forEach((r) => {
            if (r.engine) enginesUsed.add(r.engine);
            if (r.dork) dorksUsed.add(r.dork);
        });

        // Stats
        document.getElementById('statTotalResults').textContent = results.length;
        document.getElementById('statEnginesUsed').textContent = enginesUsed.size || data.engines_used || 0;
        document.getElementById('statDorksExecuted').textContent = data.dorks_executed || dorksUsed.size || 0;
        statsContainer.classList.remove('hidden');

        // Results
        resultsContainer.innerHTML = '';

        // Failed dorks (quota exhausted, invalid key, rate limited...) and engines that
        // couldn't run (no SerpAPI key) - explain empty or partial results
        const errors = data.errors || [];
        if (errors.length) {
            const reasons = [...new Set(errors.map((e) => e.error))];
            const failed = errors.filter((e) => e.dork).length;
            const heading = failed
                ? `${failed} of ${data.dorks_executed || failed} searches failed`
                : 'Some engines were skipped';
            resultsContainer.insertAdjacentHTML(
                'beforeend',
                `
                <div class="bg-yellow-900/30 border border-yellow-700/60 rounded-lg p-4 text-sm text-yellow-100 mb-4">
                    <p class="font-semibold mb-1"><i class="fas fa-exclamation-triangle mr-1"></i>${heading}</p>
                    ${reasons
                        .slice(0, 3)
                        .map((r) => `<p class="text-yellow-200/80 break-words">${escapeHtml(r)}</p>`)
                        .join('')}
                </div>`
            );
        }

        if (results.length === 0) {
            resultsContainer.insertAdjacentHTML(
                'beforeend',
                `
                <p class="card text-gray-400">Nothing found. Try other dorks.</p>
            `
            );
            return;
        }

        results.forEach((result, index) => {
            const url = result.link || result.url || '';
            const domain = extractDomain(url);
            const card = document.createElement('div');
            card.className = 'card hover:border-gray-600 transition-colors';
            card.innerHTML = `
                <div class="flex items-start justify-between gap-4 mb-2">
                    <div class="flex items-start gap-3 min-w-0">
                        ${domain ? `<img src="${escapeAttr(faviconUrl(domain))}" alt="" width="16" height="16" class="mt-0.5 shrink-0 rounded-sm" data-img-error="siteIconFailed">` : ''}
                        <a href="${escapeAttr(safeUrl(url) || '#')}" target="_blank" rel="noopener noreferrer"
                            class="text-white font-bold hover:text-gray-300 transition-colors text-sm leading-snug">
                            ${escapeHtml(result.title || 'Untitled')}
                        </a>
                    </div>
                    <div class="flex items-center gap-2 shrink-0">
                        ${result.engine ? `<span class="text-xs px-2 py-0.5 rounded border border-gray-700 text-gray-400 uppercase tracking-wider">${escapeHtml(result.engine)}</span>` : ''}
                        <span class="text-xs text-gray-600">#${index + 1}</span>
                    </div>
                </div>
                <div class="flex items-center gap-2 mb-2">
                    ${domain ? `<span class="text-xs text-gray-400 font-bold">${pivotText('domain', domain)}</span><span class="text-gray-700">|</span>` : ''}
                    <p class="text-xs text-gray-500 truncate">${escapeHtml(url)}</p>
                </div>
                ${result.snippet ? `<p class="text-sm text-gray-400 leading-relaxed mb-3">${pivotInText(result.snippet)}</p>` : ''}
                ${
                    result.dork
                        ? `
                    <div class="flex items-center gap-2 mt-2 pt-2 border-t border-gray-800">
                        <i class="fas fa-terminal w-3 text-gray-600 text-[11px] text-center" aria-hidden="true"></i>
                        <code class="text-xs text-gray-500 truncate">${escapeHtml(result.dork)}</code>
                    </div>
                `
                        : ''
                }
            `;
            resultsContainer.appendChild(card);
        });
    }

    // --- Utilities ---
    function extractDomain(url) {
        if (!url) return null;
        try {
            const parsed = new URL(url);
            return parsed.hostname;
        } catch (e) {
            const match = url.match(/^(?:https?:\/\/)?([^\/\?#]+)/i);
            return match ? match[1] : null;
        }
    }

    function faviconUrl(domain) {
        // Through the toolkit's own icon cache (icon.horse), not straight to Google.
        return domain ? `/api/oi/icon/${encodeURIComponent(domain)}` : '';
    }
});

// Already searched in this investigation (SerpAPI searches)
const recheckEarlierDorks = watchEarlierLookups({
    input: document.getElementById('searchInput'),
    note: document.getElementById('earlierLookup'),
    type: () =>
        ({ full_name: 'name' })[document.getElementById('inputType').value] ||
        document.getElementById('inputType').value,
    counts: (lookup) => lookup.service === 'web_search',
    page: '/websearch',
});
document.getElementById('inputType').addEventListener('change', () => recheckEarlierDorks());
