// lookup.js - universal search: detect what the query is, offer the modules
// that can look it up (cost/speed/readiness/earlier runs), run them as jobs.

const lookupEls = {
    form: document.getElementById('lookupForm'),
    query: document.getElementById('lookupQuery'),
    investigation: document.getElementById('lookupInvestigation'),
    candidates: document.getElementById('lookupCandidates'),
    runBar: document.getElementById('lookupRunBar'),
    runSummary: document.getElementById('lookupRunSummary'),
    runButton: document.getElementById('lookupRunButton'),
    jobsSection: document.getElementById('lookupJobsSection'),
    jobs: document.getElementById('lookupJobs'),
};
const startedHere = new Set();
let lastDetection = null;
let detectRequest = null; // the analysis on its way: a new one stops it
let submitting = false;

function selectedLookups() {
    return Array.from(lookupEls.candidates.querySelectorAll('input[data-module]:checked')).map((box) => ({
        module: box.dataset.module,
        type: box.dataset.type,
        value: box.dataset.value,
        paid: box.dataset.paid === 'true',
    }));
}

function updateRunBar() {
    const picks = selectedLookups();
    const paid = picks.filter((p) => p.paid).length;
    lookupEls.runBar.classList.toggle('hidden', !lastDetection || !lastDetection.candidates.length);
    lookupEls.runSummary.textContent = picks.length
        ? `${picks.length} lookup${picks.length > 1 ? 's' : ''} selected${paid ? ` · ${paid} use paid credits` : ''}`
        : 'Select the modules to run';
    lookupEls.runButton.disabled = submitting || !picks.length;
    lookupEls.runButton.textContent = picks.length ? `Run ${picks.length}` : 'Run';
}

function renderInvestigationBanner(investigationId) {
    if (investigationId) {
        lookupEls.investigation.innerHTML = `<span class="text-gray-400">Results are saved to the current investigation.</span>
      <a href="/api/investigations/${escapeAttr(investigationId)}/view" class="text-purple-300 hover:text-white ml-2">Open it</a>`;
    } else {
        lookupEls.investigation.innerHTML = `
      <div class="bg-yellow-900/30 border border-yellow-700/60 rounded-lg px-4 py-3 flex items-center justify-between gap-3">
        <span class="text-yellow-100">Lookups are saved to an investigation. Select one in the header, or create one.</span>
        <button type="button" data-click="openCreateInvestigationModal" class="bg-yellow-700/60 hover:bg-yellow-600/60 px-3 py-1.5 rounded text-sm shrink-0">New investigation</button>
      </div>`;
    }
}

function moduleRow(candidate, m) {
    const previous = m.previous || [];
    const last = previous[previous.length - 1];
    // Free ready modules default on; paid ones only if not already run in this case
    const checked = m.ready && (m.cost !== 'paid' || !last);
    const lastLink =
        last && last.result_id && m.page
            ? `${m.page}?load_result=${encodeURIComponent(last.result_id)}&investigation=${encodeURIComponent(lastDetection.investigation_id || '')}`
            : null;
    return `
    <label class="flex items-start gap-3 p-3 rounded-lg border ${m.ready ? 'border-gray-800 hover:border-purple-500/40 cursor-pointer' : 'border-gray-800/60 opacity-60'} bg-gray-900/60">
        <input type="checkbox" class="mt-1 pick-box"
            data-module="${escapeAttr(m.id)}" data-type="${escapeAttr(candidate.type)}" data-value="${escapeAttr(candidate.value)}"
            data-paid="${m.cost === 'paid'}" ${checked ? 'checked' : ''} ${m.ready ? '' : 'disabled'}>
        <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2 flex-wrap">
                <span class="font-medium text-white">${escapeHtml(m.name)}</span>
                ${moduleBadges(m)}
            </div>
            ${m.cost_note ? `<div class="text-xs text-gray-500">${escapeHtml(m.cost_note)}</div>` : ''}
            ${m.ready ? '' : `<div class="text-xs text-amber-300/90 mt-0.5">${(m.setup || []).map((fix) => `${escapeHtml(fix.problem)} · <a href="${escapeAttr(fix.href)}" class="underline hover:text-amber-200">${escapeHtml(fix.action)}</a>`).join('<br>')}</div>`}
            ${last ? `<div class="text-xs text-amber-300 mt-0.5"><i class="fas fa-history mr-1"></i>Already looked up ${escapeHtml(timeAgo(last.timestamp))}${lastLink ? ` · <a href="${escapeAttr(lastLink)}" class="underline">open result</a>` : ''}</div>` : ''}
        </div>
    </label>`;
}

function renderCandidates(data) {
    lastDetection = data;
    offerRecipes(data.candidates[0]);
    renderInvestigationBanner(data.investigation_id);
    const suggestions = phoneSuggestionsHtml(data.suggestions);
    const suggestionsCard = suggestions
        ? `<section class="bg-gray-900 border border-purple-500/30 rounded-lg p-5">${suggestions}</section>`
        : '';
    if (!data.candidates.length) {
        lookupEls.candidates.innerHTML =
            suggestionsCard || `<p class="text-gray-400">${escapeHtml(LOOKUP_EXAMPLES_HINT)}</p>`;
        updateRunBar();
        return;
    }
    lookupEls.candidates.innerHTML =
        suggestionsCard +
        data.candidates
            .map(
                (c, i) => `
    <section class="bg-gray-900 border border-gray-800 rounded-lg p-5">
        <div class="flex items-baseline justify-between gap-3 mb-3 flex-wrap">
            <div>
                <span class="text-xs uppercase tracking-wider text-gray-500">${i === 0 ? 'Looks like' : 'Could also be'} · ${escapeHtml(c.label)}</span>
                <div class="font-mono text-lg text-purple-200 break-all">${escapeHtml(c.display || c.value)}</div>
            </div>
            <div class="text-xs flex gap-3 ${c.modules.filter((m) => m.ready).length > 1 ? '' : 'hidden'}">
                <button type="button" data-select-all="${i}" class="text-gray-400 hover:text-white">Select all ready</button>
                <button type="button" data-select-none="${i}" class="text-gray-400 hover:text-white">None</button>
            </div>
        </div>
        ${
            c.modules.length
                ? `<div class="grid grid-cols-1 md:grid-cols-2 gap-2" data-candidate="${i}">${c.modules.map((m) => moduleRow(c, m)).join('')}</div>`
                : `<p class="text-sm text-gray-500">No module looks up ${escapeHtml(articleFor(c.label))} yet.</p>`
        }
        <div data-external-sites="${i}" class="-mx-3 -mb-2 mt-3 empty:hidden"></div>
    </section>`
            )
            .join('');
    // Only the first reading is pre-selected; other readings are opt-in
    lookupEls.candidates.querySelectorAll('[data-candidate]').forEach((grid) => {
        if (grid.dataset.candidate !== '0')
            grid.querySelectorAll('input:checked').forEach((box) => {
                box.checked = false;
            });
    });
    updateRunBar();
    // Sites from the resources list that open on this kind of identifier (the only way
    // on for types no module looks up, e.g. a wallet address)
    data.candidates.forEach(async (c, i) => {
        const sites = await externalSearchesFor(c.type);
        const slot = lookupEls.candidates.querySelector(`[data-external-sites="${i}"]`);
        if (slot && lastDetection === data) slot.innerHTML = externalSitesHtml(sites, c.type, c.value);
    });
}

// "an email", "a phone": the type's name inside a sentence
function articleFor(label) {
    const name = /^(URL|IP|VK|Wi-Fi|Google|Telegram|Bitcoin|Ethereum)/.test(label)
        ? label
        : label.charAt(0).toLowerCase() + label.slice(1);
    return `${/^[aeiou]/i.test(name) && !/^URL/.test(name) ? 'an' : 'a'} ${name}`;
}

async function analyze(query) {
    query = (query || '').trim();
    if (!query || submitting) return;
    detectRequest?.abort();
    const request = (detectRequest = new AbortController());
    history.replaceState(null, '', `/lookup?q=${encodeURIComponent(query)}`);
    lookupEls.candidates.innerHTML =
        '<p class="text-gray-400"><i class="fas fa-spinner fa-spin mr-2"></i>Analyzing…</p>';
    try {
        const response = await fetch(`/api/lookup/detect?q=${encodeURIComponent(query)}`, {
            signal: request.signal,
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        if (request === detectRequest) renderCandidates(data);
    } catch (error) {
        if (request.signal.aborted) return;
        lookupEls.candidates.innerHTML = `<p class="text-red-400">${escapeHtml(error.message)}</p>`;
    }
}

let startedJobs = []; // as last shown
function renderStartedJobs(jobs) {
    const mine = (startedJobs = jobs.filter((j) => startedHere.has(j.id)));
    lookupEls.jobsSection.classList.toggle('hidden', mine.length === 0);
    const counts = {};
    for (const job of mine) counts[job.status] = (counts[job.status] || 0) + 1;
    document.getElementById('jobTotals').textContent = ['queued', 'running', 'done', 'failed', 'cancelled']
        .filter((status) => counts[status])
        .map((status) => `${counts[status]} ${status}`)
        .join(' · ');
    lookupEls.jobs.innerHTML = mine
        .map((job) => {
            const link = jobResultLink(job);
            return `
      <div class="bg-gray-900/70 border border-gray-800 rounded-lg px-4 py-3 flex items-center justify-between gap-4">
          <div class="min-w-0">
              <div class="text-white">${escapeHtml(job.module_name)} <span class="font-mono text-purple-200 text-sm">${escapeHtml(job.value)}</span></div>
              <div class="text-xs mt-0.5">${jobStatusHtml(job)}</div>
          </div>
          <div class="flex gap-3 text-sm shrink-0">
              ${job.status === 'running' || job.status === 'queued' ? `<button type="button" data-job-cancel="${escapeAttr(job.id)}" class="text-gray-400 hover:text-red-300">Cancel</button>` : ''}
              ${job.status === 'failed' && job.investigation_id === lastDetection?.investigation_id ? `<button type="button" data-job-retry="${escapeAttr(job.id)}" class="text-gray-400 hover:text-white">Retry</button>` : ''}
              ${link ? `<a href="${escapeAttr(link)}" class="text-purple-300 hover:text-white">Open result</a>` : ''}
          </div>
      </div>`;
        })
        .join('');
}

lookupEls.form.addEventListener('submit', (e) => {
    e.preventDefault();
    analyze(lookupEls.query.value);
});

lookupEls.candidates.addEventListener('change', updateRunBar);
lookupEls.candidates.addEventListener('click', (e) => {
    const suggestion = e.target.closest('[data-lookup-suggest]');
    if (suggestion) {
        lookupEls.query.value = suggestion.dataset.lookupSuggest;
        analyze(lookupEls.query.value);
        return;
    }
    const all = e.target.closest('[data-select-all]');
    const none = e.target.closest('[data-select-none]');
    const index = (all || none)?.dataset.selectAll ?? (all || none)?.dataset.selectNone;
    if (index === undefined) return;
    lookupEls.candidates.querySelectorAll(`[data-candidate="${index}"] input[data-module]`).forEach((box) => {
        if (!box.disabled) box.checked = Boolean(all);
    });
    updateRunBar();
});

lookupEls.runButton.addEventListener('click', async () => {
    const picks = selectedLookups();
    if (submitting || !lastDetection || !picks.length) return;
    if (!lastDetection.investigation_id) {
        showTemporaryNotification('Select or create an investigation first', 'error');
        return;
    }
    const boxes = [...lookupEls.candidates.querySelectorAll('input[data-module]:checked')];
    submitting = true;
    updateRunBar();
    let started = 0;
    try {
        for (const [i, pick] of picks.entries()) {
            const job = await startJob(pick.module, pick.type, pick.value, null, { quiet: true });
            if (!job) continue;
            started++;
            startedHere.add(job.id);
            // the ones that didn't start stay ticked, to run again
            boxes[i].checked = false;
        }
    } finally {
        submitting = false;
        updateRunBar();
    }
    if (started)
        showTemporaryNotification(
            started === picks.length
                ? `Started ${started} lookup${started > 1 ? 's' : ''}`
                : `Started ${started} of ${picks.length} lookups; the others are still ticked`,
            started === picks.length ? 'info' : 'error'
        );
    refreshJobs();
    lookupEls.jobsSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
});

lookupEls.jobs.addEventListener('click', async (e) => {
    const retry = e.target.closest('[data-job-retry]');
    if (!retry || retry.disabled) return;
    const job = startedJobs.find((j) => j.id === retry.dataset.jobRetry);
    if (!job) return;
    retry.disabled = true;
    const again = await startJob(job.module_id, job.entity_type, job.value, job.parent_result_id, {
        rerunOf: job.result_id,
    });
    if (!again) {
        retry.disabled = false;
        return;
    }
    startedHere.delete(job.id);
    startedHere.add(again.id);
});

document.addEventListener('jobs:updated', (e) => renderStartedJobs(e.detail));
document.addEventListener('investigation:changed', () => lastDetection && analyze(lastDetection.query));

const initialQuery = new URLSearchParams(window.location.search).get('q');
if (initialQuery) {
    lookupEls.query.value = initialQuery;
    analyze(initialQuery);
}
