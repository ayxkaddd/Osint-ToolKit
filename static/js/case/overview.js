// Investigation page: the Overview tab, what the case opens on (GET .../overview): who it is
// about, what to look up next, what watched identifiers brought, the last lookups.

const overviewState = { loaded: false, timer: null };
const WATCH_EVERY = { daily: 'every day', weekly: 'every week', monthly: 'every month' };

const caseUrl = (path) => `/api/investigations/${encodeURIComponent(investigationId)}/${path}`;

async function caseRequest(path, options = {}) {
    const response = await fetch(caseUrl(path), {
        ...options,
        ...(options.body
            ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(options.body) }
            : {}),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    return data;
}

async function loadOverview() {
    const panel = document.getElementById('overviewPanel');
    overviewState.loaded = true;
    if (!panel.innerHTML.trim())
        panel.innerHTML = '<p class="text-gray-400"><i class="fas fa-spinner fa-spin mr-2"></i>Reading the case…</p>';
    try {
        const data = await caseRequest('overview');
        replaceKeepingImages(panel, overviewHtml(data));
        loadCaseCustody();
    } catch (error) {
        overviewState.loaded = false;
        panel.innerHTML = `<p class="text-red-400 text-sm">The overview could not be loaded: ${escapeHtml(error.message)}</p>`;
    }
}

function overviewCard(title, inner, { note = '', action = '' } = {}) {
    if (!inner) return '';
    return `<section class="card">
        <h2 class="flex items-baseline justify-between gap-3 mb-3">
            <span class="font-semibold text-white">${escapeHtml(title)}</span>
            <span class="text-xs text-gray-500">${note ? escapeHtml(note) : ''}${action}</span>
        </h2>${inner}</section>`;
}

const tabLink = (tab, label) =>
    `<button type="button" data-click="openCaseTab" data-args="${clickArgs(tab)}" class="text-xs text-purple-300 hover:text-white">${escapeHtml(label)}</button>`;

function overviewWho(data) {
    const chips = (rows, limit) =>
        rows
            .slice(0, limit)
            .map((r) => pivotChip(r.type, r.value, r.display))
            .join(' ');
    const row = (label, html) =>
        html
            ? `<dt class="text-gray-500">${escapeHtml(label)}</dt><dd class="min-w-0 flex flex-wrap gap-1.5">${html}</dd>`
            : '';
    const photos = (data.photos || [])
        .slice(0, 8)
        .map((p) => {
            const url = safeUrl(p.url);
            if (!url) return '';
            const said = [p.title, p.subtitle].filter(Boolean).join(' · ');
            return `<button type="button" data-image-view="${escapeAttr(url)}" data-image-title="${escapeAttr(p.title)}" data-image-note="${escapeAttr(p.subtitle || '')}" title="${escapeAttr(said)}">
                <img src="${escapeAttr(url)}" alt="${escapeAttr(said)}" loading="lazy" referrerpolicy="no-referrer" data-img-error="removeParent" class="w-16 h-16 rounded-lg object-cover bg-gray-800 border border-gray-800 hover:border-gray-600"></button>`;
        })
        .join('');
    const places = (data.places || [])
        .slice(0, 5)
        .map(
            (p) =>
                `<span class="text-gray-200">${escapeHtml(p.value)}${p.count > 1 ? ` <span class="text-gray-500">×${escapeHtml(p.count)}</span>` : ''}</span>`
        )
        .join('<span class="text-gray-600">·</span>');
    const rows = [
        row('Names', chips(data.names || [], 6)),
        row('Emails', chips(data.emails || [], 8)),
        row('Phones', chips(data.phones || [], 8)),
        row('Usernames', chips(data.usernames || [], 10)),
        row('Places', places),
    ].join('');
    if (!photos && !rows) return '';
    return overviewCard(
        'Who it is about',
        `${photos ? `<div class="flex flex-wrap gap-2 mb-4">${photos}</div>` : ''}
        ${rows ? `<dl class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-3 text-sm items-baseline">${rows}</dl>` : ''}`,
        { action: tabLink('people', 'Which accounts are one person') }
    );
}

function overviewLeads(leads) {
    const rows = (leads?.next || []).slice(0, 8);
    if (!rows.length) return '';
    return overviewCard(
        'Look up next',
        `<div class="divide-y divide-gray-800">${rows
            .map(
                (r) => `
            <div class="py-2 first:pt-0 last:pb-0 flex items-center gap-3">
                <div class="min-w-0 flex-1">
                    ${pivotChip(r.type, r.value, r.display)}
                    <div class="text-xs text-gray-500 mt-1">${escapeHtml([ENTITY_LABELS[r.type] || r.type, ...(r.why || [])].join(' · '))}</div>
                </div>
                <button type="button" data-lead-lookup data-type="${escapeAttr(r.type)}" data-value="${escapeAttr(r.value)}" data-parent="${escapeAttr(r.parent_result || '')}"
                    class="btn-secondary !py-1 !px-2.5 text-xs shrink-0">Look up</button>
            </div>`
            )
            .join('')}</div>`,
        { note: leads.open > rows.length ? `${leads.open} not looked up yet` : '' }
    );
}

function overviewFound(data) {
    const accounts = Object.entries(data.accounts || {});
    const total = accounts.reduce((sum, [, n]) => sum + n, 0);
    const b = data.breaches || {};
    if (!total && !b.count) return '';
    const kinds = accounts
        .slice(0, 10)
        .map(([name, n]) => `<span class="tag">${escapeHtml(name)} ${escapeHtml(n)}</span>`)
        .join(' ');
    const latest = (b.latest || [])
        .slice(0, 6)
        .map((x) => {
            const leaked = (x.flags || []).includes('password');
            return `<div class="flex items-center gap-2 py-1 text-sm">
                <i class="fas ${leaked ? 'fa-key text-red-400' : 'fa-shield-halved text-gray-500'} w-4 text-[12px] text-center" title="${leaked ? 'Leaked a password' : 'Breach'}"></i>
                <span class="min-w-0 flex-1 truncate text-gray-200">${escapeHtml(x.title)}</span>
                <span class="text-xs text-gray-500 shrink-0">${escapeHtml(x.date || '')}</span></div>`;
        })
        .join('');
    return overviewCard(
        'Found',
        `<div class="grid sm:grid-cols-2 gap-6">
            <div><div class="text-2xl font-semibold text-white">${escapeHtml(total)}</div>
                <div class="text-sm text-gray-400 mb-3">account${total === 1 ? '' : 's'}</div><div class="flex flex-wrap gap-1.5">${kinds}</div></div>
            <div><div class="text-2xl font-semibold text-white">${escapeHtml(b.count || 0)}</div>
                <div class="text-sm text-gray-400 mb-2">breach${b.count === 1 ? '' : 'es'}${b.passwords ? `, <span class="text-red-300">${escapeHtml(b.passwords)} with a password</span>` : ''}</div>${latest}</div>
        </div>`,
        { action: tabLink('table', 'All in a table') }
    );
}

// What one run of a watch found that no run before had
function watchNewsHtml(watch, news) {
    const parts = [
        ...(news.cards || []).map((c) => {
            const url = safeUrl(c.url);
            const leaked = (c.flags || []).includes('password');
            return `<li><span class="text-gray-500">New ${escapeHtml(c.kind)}</span> ${url ? `<a href="${escapeAttr(url)}" target="_blank" rel="noopener noreferrer" class="text-gray-100 hover:text-purple-300">${escapeHtml(c.title)}</a>` : `<span class="text-gray-100">${escapeHtml(c.title)}</span>`}${c.subtitle ? ` <span class="text-gray-400">${escapeHtml(c.subtitle)}</span>` : ''}${leaked ? ' <span class="text-red-300">password leaked</span>' : ''}</li>`;
        }),
        ...(news.identifiers || []).map((e) => `<li>${pivotChip(e.type, e.value, e.display)}</li>`),
        ...(news.changed || []).map(
            (c) =>
                `<li><span class="text-gray-500">${escapeHtml(c.title)}, ${escapeHtml(c.label)}:</span> <span class="text-gray-400 line-through">${escapeHtml(c.before)}</span> <span class="text-gray-100">${escapeHtml(c.after)}</span></li>`
        ),
    ];
    const shown = parts.slice(0, 8);
    const more = parts.length - shown.length + (news.more || 0);
    return `<div class="py-3 first:pt-0 last:pb-0 text-sm">
        <div class="flex items-baseline justify-between gap-3">
            <span class="font-mono text-purple-200 break-all">${escapeHtml(watch.display)}</span>
            <span class="text-xs text-gray-500 shrink-0">${escapeHtml(news.name)} · ${escapeHtml(timeAgo(news.at))}</span>
        </div>
        <ul class="mt-1.5 space-y-1 break-words">${shown.join('')}</ul>
        <a href="#result-${encodeURIComponent(news.result_id)}" class="text-xs text-purple-300 hover:text-white">${more > 0 ? `${escapeHtml(more)} more in the result` : 'Open the result'}</a>
    </div>`;
}

function overviewNews(watches) {
    const news = watches
        .flatMap((w) => (w.news || []).filter((n) => !n.seen).map((n) => ({ w, n })))
        .sort((a, b) => b.n.at.localeCompare(a.n.at));
    if (!news.length) return '';
    return overviewCard(
        'New since last time',
        `<div class="divide-y divide-gray-800">${news
            .slice(0, 12)
            .map(({ w, n }) => watchNewsHtml(w, n))
            .join('')}</div>`,
        {
            action: `<button type="button" data-click="markNewsSeen" class="text-xs text-purple-300 hover:text-white">Mark as seen</button>`,
        }
    );
}

function overviewWatches(watches) {
    const rows = watches
        .map((w) => {
            const errors = Object.values(w.runs || {}).filter((r) => r.error);
            const when = w.running
                ? 'being looked up now'
                : w.paused
                  ? 'paused'
                  : `${WATCH_EVERY[w.every] || w.every}${w.last_at ? `, last ${timeAgo(w.last_at)}` : ', starting'}`;
            const button = (name, icon, title, args) =>
                `<button type="button" data-click="${name}" data-args="${clickArgs(...args)}" class="text-gray-500 hover:text-white" title="${escapeAttr(title)}" aria-label="${escapeAttr(title)}"><i class="fas ${icon} w-4 text-[12px] text-center" aria-hidden="true"></i></button>`;
            return `<div class="py-2 first:pt-0 last:pb-0">
                <div class="flex items-center gap-2">
                    <span class="min-w-0 flex-1 truncate">${pivotChip(w.type, w.value, w.display)}</span>
                    ${button('changeWatch', 'fa-rotate-right', 'Look it up now', [w.id, { run_now: true }])}
                    ${button('changeWatch', w.paused ? 'fa-play' : 'fa-pause', w.paused ? 'Go on watching' : 'Pause', [w.id, { paused: !w.paused }])}
                    ${button('editWatch', 'fa-pen', 'Change how often and with what', [w.id])}
                    ${button('removeWatch', 'fa-xmark', 'Stop watching', [w.id, w.display])}
                </div>
                <div class="text-xs text-gray-500 mt-1">${escapeHtml(when)}${errors.length ? ` · <span class="text-amber-300" title="${escapeAttr(errors.map((r) => `${r.name}: ${r.error}`).join('\n'))}">${errors.length} module${errors.length > 1 ? 's' : ''} didn't answer</span>` : ''}</div>
            </div>`;
        })
        .join('');
    return overviewCard(
        'Watched',
        rows
            ? `<div class="divide-y divide-gray-800">${rows}</div>`
            : '<p class="text-sm text-gray-400">Nothing yet. Click any identifier and choose Watch to have it looked up again on a schedule; what is new is shown here.</p>'
    );
}

function overviewHtml(data) {
    overviewState.watches = data.watches || [];
    if (!data.results && !overviewState.watches.length)
        return `<div class="card">
            <h2 class="font-semibold text-white">Nothing in this case yet</h2>
            <p class="text-gray-400 text-sm mt-1 mb-4">While this investigation is selected (shown in the header), every lookup is saved here.</p>
            <div class="flex flex-wrap gap-2">
                <a href="/lookup" class="btn-primary !py-2 !px-4 text-sm">Look something up</a>
                <button type="button" data-click="openManualModal" class="btn-secondary">Add manually</button>
            </div></div>`;
    const recent = (data.recent || [])
        .map(
            (r) => `<a href="#result-${encodeURIComponent(r.result_id)}" class="block py-2 first:pt-0 last:pb-0 group">
                <div class="flex items-baseline justify-between gap-3 text-sm">
                    <span class="text-gray-100 group-hover:text-purple-300 truncate">${escapeHtml(r.module)}</span>
                    <span class="text-xs text-gray-500 shrink-0">${escapeHtml(timeAgo(r.timestamp))}</span></div>
                <div class="text-xs text-gray-400 truncate">${escapeHtml([r.target, r.summary].filter(Boolean).join(' · '))}</div></a>`
        )
        .join('');
    return `<div class="grid grid-cols-1 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-4 items-start">
        <div class="space-y-4 min-w-0">${overviewNews(overviewState.watches)}${overviewWho(data)}${overviewFound(data)}</div>
        <div class="space-y-4 min-w-0">${overviewLeads(data.leads)}${overviewWatches(overviewState.watches)}
            ${overviewCard('Last lookups', recent ? `<div class="divide-y divide-gray-800">${recent}</div>` : '', { action: tabLink('timeline', 'All results') })}</div>
    </div><div data-case-custody class="mt-4"></div>`;
}

document.addEventListener('click', (event) => {
    const lead = event.target.closest('[data-lead-lookup]');
    if (!lead) return;
    const { type, value, parent } = lead.dataset;
    // after this click is over, or it would close the menu again
    setTimeout(() => openPivotMenu(type, value, lead, { parentResultId: parent || null }));
});

// What a job, a saved page or a watch changed is shown once, a moment after the last of them
function refreshCaseViews({ results = true } = {}) {
    clearTimeout(overviewState.timer);
    overviewState.timer = setTimeout(async () => {
        const tab = document.querySelector('[data-tab].active')?.dataset.tab;
        [overviewState, tableState, mapState, peopleState].forEach((state) => (state.loaded = false));
        if (tab !== 'entities') entityState.loaded = false;
        if (tab !== 'events') eventState.loaded = false;
        // results being read aren't drawn again because a lookup in the background ended
        if (currentInvestigation && (results || tab !== 'timeline')) await reloadResults();
        showCaseTab(tab);
    }, 600);
}

const jobsSeen = new Map();
document.addEventListener('jobs:updated', (event) => {
    const finished = event.detail.filter((job) => {
        const before = jobsSeen.get(job.id);
        jobsSeen.set(job.id, job.status);
        return (
            job.investigation_id === investigationId &&
            ['queued', 'running'].includes(before) &&
            job.result_id &&
            !['queued', 'running'].includes(job.status)
        );
    });
    if (finished.length) refreshCaseViews({ results: false });
});
document.addEventListener('case:saved', () => refreshCaseViews());
document.addEventListener('watches:changed', () => {
    refreshJobs();
    loadOverview();
});

registerActions({
    openCaseTab(tab) {
        switchTab(tab, true);
        window.scrollTo({ top: 0 });
    },
    async markNewsSeen() {
        this.disabled = true;
        try {
            for (const w of overviewState.watches.filter((x) => x.unseen))
                await caseRequest(`watches/${encodeURIComponent(w.id)}`, { method: 'PATCH', body: { seen: true } });
        } catch (error) {
            showTemporaryNotification(error.message, 'error');
        }
        loadOverview();
    },
    async changeWatch(id, change) {
        try {
            await caseRequest(`watches/${encodeURIComponent(id)}`, { method: 'PATCH', body: change });
            if (change.run_now) showTemporaryNotification('It is looked up now, in the background', 'info');
            document.dispatchEvent(new CustomEvent('watches:changed'));
        } catch (error) {
            showTemporaryNotification(error.message, 'error');
        }
    },
    editWatch(id) {
        const watch = overviewState.watches.find((w) => w.id === id);
        if (watch) openWatchDialog(watch.type, watch.value, watch);
    },
    async removeWatch(id, name) {
        const ok = await appConfirm(`${name} is no longer looked up again. What was found stays in the case.`, {
            title: 'Stop watching?',
            confirmLabel: 'Stop watching',
        });
        if (!ok) return;
        try {
            await caseRequest(`watches/${encodeURIComponent(id)}`, { method: 'DELETE' });
        } catch (error) {
            showTemporaryNotification(error.message, 'error');
        }
        loadOverview();
    },
});
