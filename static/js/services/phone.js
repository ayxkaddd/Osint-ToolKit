// Enable result loading
window.currentService = 'hlr';
window.loadResultIntoView = function (data, record) {
    // This page saves two kinds of result: the free analysis and the HLR lookup
    phoneInfoResults.innerHTML = '';
    if (record && record.method_name === 'phone_info') {
        hlrResults.classList.add('hidden');
        phoneInput.value = data.input || data.e164 || '';
        phoneInfoResults.innerHTML = phoneInfoCard(data);
        return;
    }
    displayResults(data);
};

const searchButton = document.getElementById('searchButton');
const phoneInput = document.getElementById('phoneInput');
const loadingIndicator = document.getElementById('loadingIndicator');
const hlrResults = document.getElementById('hlrResults');
const balanceAmount = document.getElementById('balanceAmount');
const resultsTimeline = document.getElementById('resultsTimeline');

async function performHLRLookup() {
    const phones = phoneInput.value.trim();
    if (!phones) return;
    loadingIndicator.classList.remove('hidden');
    hlrResults.classList.add('hidden');
    try {
        const response = await fetch('/api/hlr/lookup', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ phones }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        displayResults(data);
    } catch (error) {
        balanceAmount.textContent = '—';
        resultsTimeline.innerHTML = `<div class="card text-sm text-red-300"><i class="fas fa-triangle-exclamation mr-2"></i>${escapeHtml(error.message)}</div>`;
        hlrResults.classList.remove('hidden');
    } finally {
        loadingIndicator.classList.add('hidden');
    }
}

// The same view as a saved HLR result (renderHlr, result_renderers.js), with the
// balance in its own line above
function displayResults(data) {
    balanceAmount.textContent = data.balance || '—';
    resultsTimeline.innerHTML = renderHlr({ ...data, balance: null });
    hlrResults.classList.remove('hidden');
}

// ---- Free offline analysis (libphonenumber) ----
const phoneInfoResults = document.getElementById('phoneInfoResults');

function phoneInfoCard(info) {
    const link = (href, label, icon) =>
        `<a href="${escapeAttr(safeUrl(href) || href)}" target="_blank" rel="noopener noreferrer" class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-gray-800 hover:bg-gray-700 text-xs"><i class="${icon}"></i>${label}</a>`;
    const field = (label, value) =>
        value
            ? `<div><div class="text-xs text-gray-500">${label}</div><div class="text-gray-100">${escapeHtml(value)}</div></div>`
            : '';
    return `
        <div class="bg-gray-900 rounded-lg p-5 border ${info.valid ? 'border-gray-800' : 'border-yellow-700/60'}">
            <div class="flex items-center justify-between gap-3 flex-wrap mb-4">
                <div>${pivotChip('phone', info.e164, info.international)}</div>
                <span class="text-xs px-2 py-0.5 rounded ${info.valid ? 'bg-emerald-900/50 text-emerald-300' : 'bg-yellow-900/50 text-yellow-300'}">${info.valid ? 'valid number' : 'not a valid number'}</span>
            </div>
            <div class="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
                ${field('Country / region', [info.location, info.region].filter(Boolean).join(' · '))}
                ${field('Original carrier', info.carrier)}
                ${field('Line type', info.line_type)}
                ${field('Timezone', (info.timezones || []).join(', '))}
            </div>
            <div class="mt-4">
                <div class="text-xs text-gray-500 mb-1">Formats to search for</div>
                <div class="flex flex-wrap gap-1.5">${(info.search_formats || []).map((f) => `<button type="button" data-copy="${escapeAttr(f)}" class="font-mono text-xs px-2 py-0.5 rounded bg-gray-800 hover:bg-gray-700" title="Copy">${escapeHtml(f)}</button>`).join('')}</div>
            </div>
            <div class="mt-4 flex flex-wrap gap-2">
                ${info.valid ? `<a href="/phone-accounts?q=${encodeURIComponent(info.e164)}" class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-gray-800 hover:bg-gray-700 text-xs"><i class="fas fa-mobile-screen-button" aria-hidden="true"></i>Phone accounts</a>` : ''}
                ${link(info.links.whatsapp, 'WhatsApp', 'fab fa-whatsapp')}
                ${link(info.links.telegram, 'Telegram', 'fab fa-telegram')}
                ${/^viber:\/\/chat\?number=%2B\d+$/.test(info.links.viber || '') ? `<a href="${escapeAttr(info.links.viber)}" class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-gray-800 hover:bg-gray-700 text-xs"><i class="fab fa-viber"></i>Viber</a>` : ''}
                ${link(info.links.google, 'Google all formats', 'fab fa-google')}
            </div>
            <p class="text-xs text-gray-500 mt-3">${escapeHtml(info.note)}</p>
        </div>`;
}

// A number that couldn't be analyzed. Without a country code the numbers it could be
// are offered: picking one replaces it in the box and analyzes again.
async function phoneProblemCard(number, detail) {
    let suggestions = [];
    try {
        const response = await fetch(`/api/lookup/detect?q=${encodeURIComponent(number)}`);
        if (response.ok) suggestions = (await response.json()).suggestions || [];
    } catch (e) {
        // the message alone then
    }
    if (!suggestions.length)
        return `<div class="card text-red-300 text-sm"><span class="font-mono">${escapeHtml(number)}</span>: ${escapeHtml(detail || 'could not analyze')}</div>`;
    return `<div class="card" data-phone-typed="${escapeAttr(number)}">
        <div class="font-mono text-white mb-2">${escapeHtml(number)}</div>
        ${phoneSuggestionsHtml(suggestions)}</div>`;
}

async function analyzePhones() {
    const numbers = phoneInput.value
        .split(/[,;\n]+/)
        .map((n) => n.trim())
        .filter(Boolean);
    if (!numbers.length) return;
    phoneInfoResults.innerHTML = '<p class="text-gray-400"><i class="fas fa-spinner fa-spin mr-2"></i>Analyzing…</p>';
    const cards = await Promise.all(
        numbers.map(async (number) => {
            const response = await fetch(`/api/phone/info?phone=${encodeURIComponent(number)}`);
            const data = await response.json().catch(() => ({}));
            if (!response.ok) return phoneProblemCard(number, data.detail);
            return phoneInfoCard(data);
        })
    );
    phoneInfoResults.innerHTML = cards.join('');
}

phoneInfoResults.addEventListener('click', (e) => {
    const pick = e.target.closest('[data-lookup-suggest]');
    const card = pick && pick.closest('[data-phone-typed]');
    if (!card) return;
    phoneInput.value = phoneInput.value
        .split(/([,;\n]+)/)
        .map((part) => (part.trim() === card.dataset.phoneTyped ? pick.dataset.lookupSuggest : part))
        .join('');
    analyzePhones();
});

document.getElementById('analyzeButton').addEventListener('click', analyzePhones);
searchButton.addEventListener('click', performHLRLookup);
// Enter runs the free analysis; the paid HLR request needs an explicit click
phoneInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') analyzePhones();
});

// Already looked up with HLR in this investigation (seven.io credit); one number at a time
watchEarlierLookups({
    input: phoneInput,
    note: document.getElementById('earlierLookup'),
    type: (value) => (/[,;\n]/.test(value) ? null : 'phone'),
    counts: (lookup) => lookup.service === 'hlr',
    page: '/phone',
});
