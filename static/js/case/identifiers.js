// Investigation page: the Identifiers tab (investigation_results.js is the page itself).

// ----------------- IDENTIFIERS TAB -----------------

const entityState = {
    type: '',
    q: '',
    status: '',
    shared: false,
    sharedCount: 0,
    offset: 0,
    total: 0,
    loaded: false,
    pageSize: 200,
};

// "N identifiers in other investigations" in the header; opens them in the Identifiers tab
function sharedStatHtml() {
    const n = entityState.sharedCount;
    if (!n) return '';
    return `<button type="button" data-click="showSharedIdentifiers" class="text-amber-300 hover:text-amber-200" title="Identifiers that other investigations have too">
        <i class="fas fa-folder-open w-3.5 inline mr-1 text-[12px] text-center" aria-hidden="true"></i>${n.toLocaleString()} in other investigations</button>`;
}

function showSharedIdentifiers() {
    entityState.shared = true;
    switchTab('entities');
    loadEntities(true);
}

function setSharedCount(count) {
    if (count === entityState.sharedCount) return;
    entityState.sharedCount = count || 0;
    if (currentInvestigation) renderHeader(currentInvestigation);
}
const entityCache = new Map(); // key -> entity as last rendered

function setupEntitiesPanel() {
    document.getElementById('entitySearchInput').addEventListener(
        'input',
        debounce(() => {
            entityState.q = document.getElementById('entitySearchInput').value.trim();
            loadEntities(true);
        }, 250)
    );
    document.getElementById('entityStatusSelect').addEventListener('change', (e) => {
        entityState.status = e.target.value;
        loadEntities(true);
    });
    document.getElementById('entityTypeFacets').addEventListener('click', (e) => {
        if (e.target.closest('[data-shared-facet]')) {
            entityState.shared = !entityState.shared;
            loadEntities(true);
            return;
        }
        const facet = e.target.closest('[data-facet]');
        if (!facet) return;
        entityState.type = entityState.type === facet.dataset.facet ? '' : facet.dataset.facet;
        loadEntities(true);
    });
    document.getElementById('entitiesMore').addEventListener('click', () => loadEntities(false));
    document.getElementById('entitiesList').addEventListener('click', onEntityClick);
    document.getElementById('entitiesList').addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && e.target.matches('[data-entity-note]')) {
            e.preventDefault();
            saveEntityTriage(e.target.closest('[data-entity-key]').dataset.entityKey, undefined);
        }
    });
    // Counts for the tab badge without switching to it
    fetch(`/api/investigations/${investigationId}/entities?limit=1`)
        .then((r) => r.json())
        .then((d) => {
            document.getElementById('entitiesCountBadge').textContent = d.total ?? '';
            setSharedCount(d.shared_count);
        })
        .catch(() => {});
}

let entityRequest; // the request on its way: a new list stops it, "Show more" waits for it
async function loadEntities(reset) {
    if (!reset && entityRequest) return;
    entityRequest?.abort();
    const request = (entityRequest = new AbortController());
    if (reset) entityState.offset = 0;
    const params = new URLSearchParams({ limit: entityState.pageSize, offset: entityState.offset });
    if (entityState.type) params.set('type', entityState.type);
    if (entityState.q) params.set('q', entityState.q);
    if (entityState.status) params.set('status', entityState.status);
    if (entityState.shared) params.set('shared', '1');
    const list = document.getElementById('entitiesList');
    if (reset) list.innerHTML = '<p class="text-gray-400"><i class="fas fa-spinner fa-spin mr-2"></i>Loading…</p>';
    try {
        const response = await fetch(`/api/investigations/${investigationId}/entities?${params}`, {
            signal: request.signal,
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        if (entityRequest !== request) return;
        entityState.loaded = true;
        entityState.total = data.total;
        setSharedCount(data.shared_count);
        // the server already said which of these other investigations have (badges, main.js)
        window.primeSharedIdentifiers(data.entities.map((e) => [`${e.type}:${e.value}`, e.elsewhere]));
        renderFacets(data.types);
        const rows = data.entities.map(entityRow).join('');
        if (reset) list.innerHTML = rows || '<p class="text-gray-500 text-sm">No identifiers match.</p>';
        else list.insertAdjacentHTML('beforeend', rows);
        entityState.offset += data.entities.length;
        const more = document.getElementById('entitiesMore');
        more.classList.toggle('hidden', entityState.offset >= data.total);
        more.textContent = `Show more (${(data.total - entityState.offset).toLocaleString()} left)`;
    } catch (e) {
        if (request.signal.aborted) return;
        entityState.loaded = false;
        document.getElementById('entitiesMore').classList.add('hidden');
        const error = document.createElement('p');
        error.className = 'text-red-400 text-sm';
        error.textContent = `Failed to load identifiers: ${e.message} `;
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.className = 'btn-ghost';
        retry.textContent = 'Try again';
        retry.addEventListener('click', () => {
            error.remove();
            loadEntities(reset);
        });
        error.append(retry);
        if (reset) list.replaceChildren(error);
        else list.append(error);
    } finally {
        if (entityRequest === request) entityRequest = null;
    }
}

function renderFacets(types) {
    const box = document.getElementById('entityTypeFacets');
    const total = types.reduce((n, t) => n + t.count, 0);
    document.getElementById('entitiesCountBadge').textContent = total;
    box.innerHTML = [
        `<button type="button" data-facet="" class="facet ${entityState.type ? '' : 'active'}">All <span>${total.toLocaleString()}</span></button>`,
    ]
        .concat(
            types.map(
                (t) =>
                    `<button type="button" data-facet="${escapeAttr(t.type)}" class="facet ${entityState.type === t.type ? 'active' : ''}">${escapeHtml(t.label)} <span>${t.count.toLocaleString()}</span></button>`
            )
        )
        .concat(
            entityState.sharedCount || entityState.shared
                ? [
                      `<button type="button" data-shared-facet class="facet ${entityState.shared ? 'active' : ''}" title="Identifiers that other investigations have too"><i class="fas fa-folder-open mr-1 text-amber-300"></i>In other investigations <span>${entityState.sharedCount.toLocaleString()}</span></button>`,
                  ]
                : []
        )
        .join('');
}

function entityRow(e) {
    entityCache.set(e.key, e);
    const status = e.status;
    const button = (s) => {
        const t = TRIAGE[s];
        return `<button type="button" data-entity-status="${s}" title="${t.label}${status === s ? ' (click to clear)' : ''}"
            class="w-7 h-7 rounded border text-xs ${status === s ? t.cls : 'border-gray-800 text-gray-500 hover:text-white hover:border-gray-600'}"><i class="fas ${t.icon}"></i></button>`;
    };
    const searched = (e.searched || []).length
        ? `<span class="text-[10px] px-1.5 py-0.5 rounded bg-purple-900/50 text-purple-300" title="Looked up with ${escapeAttr(e.searched.join(', '))}">looked up</span>`
        : '';
    return `
        <div class="flex items-center gap-3 bg-gray-900 border border-gray-800 rounded-lg px-3 py-2 ${status === 'false_positive' ? 'opacity-50' : ''}" data-entity-key="${escapeAttr(e.key)}">
            <span class="text-[11px] text-gray-500 w-28 shrink-0 truncate">${escapeHtml(e.label || e.type)}</span>
            <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2 flex-wrap">${pivotChip(e.type, e.value, e.display || e.value)} ${searched}</div>
                <button type="button" data-entity-sources class="text-[11px] text-gray-500 hover:text-purple-300 mt-0.5 text-left truncate max-w-full"
                    title="Show the results it was looked up or found in">
                    <i class="fas fa-caret-right mr-1"></i>${sourcesSummary(e)}
                </button>
                <div class="hidden mt-1.5 space-y-0.5" data-entity-source-list>${sourceLinks(e)}</div>
                ${notesLine(e.notes)}
            </div>
            <input type="text" data-entity-note value="${escapeAttr(e.note || '')}" placeholder="Note"
                class="hidden md:block w-56 bg-gray-900 border border-gray-800 rounded px-2 py-1 text-xs text-white focus:outline-none focus:border-purple-500">
            <div class="flex gap-1 shrink-0">${button('confirmed')}${button('important')}${button('false_positive')}</div>
        </div>`;
}

// "In notes: <title> <title>" - the notes that reference or mention an identifier
function notesLine(notes) {
    if (!(notes || []).length) return '';
    const notesPage = `/api/investigations/${investigationId}/notes/view`;
    return `<div class="flex flex-wrap items-center gap-1.5 mt-1 text-[11px] text-gray-400">
        <i class="fas fa-sticky-note text-purple-400"></i><span>In notes:</span>${notes
            .map(
                (n) =>
                    `<a href="${escapeAttr(`${notesPage}#note-${n.note_id}`)}" class="px-1.5 py-0.5 rounded bg-purple-900/30 border border-purple-800/50 text-purple-200 hover:border-purple-500 truncate max-w-[14rem]">${escapeHtml(n.title)}</a>`
            )
            .join('')}</div>`;
}

// "in 2 results · ghunt, oi" (the line that opens the list of those results)
function sourcesSummary(e) {
    const results = new Set((e.sources || []).map((src) => src.result_id)).size;
    return escapeHtml(
        [
            `in ${results} result${results === 1 ? '' : 's'}`,
            (e.services || []).map((sv) => moduleInfo(sv).name).join(', '),
        ]
            .filter(Boolean)
            .join(' · ')
    );
}

// The results an identifier was looked up or found in, each opening the result at it
function sourceLinks(e) {
    const seen = new Set();
    return (e.sources || [])
        .filter((src) => {
            const key = `${src.result_id}|${src.child_id || ''}|${src.role}`;
            if (!src.result_id || seen.has(key)) return false;
            seen.add(key);
            return true;
        })
        .map(
            (src) => `
        <button type="button" data-source-result="${escapeAttr(src.result_id)}"
            class="block w-full text-left text-xs text-gray-400 hover:text-white truncate" title="${escapeAttr(src.path ? `Where: ${src.path}` : '')}">
            <i class="fas ${src.role === 'searched' ? 'fa-search text-purple-400' : 'fa-arrow-right text-gray-600'} w-3 mr-1"></i>${escapeHtml(src.role === 'searched' ? 'Looked up with' : 'Found in')}
            <span class="text-gray-200">${escapeHtml(moduleInfo(src.service).name)}</span> · ${escapeHtml(methodLabel(src.method))}${src.target ? ` · <span class="font-mono text-purple-200">${escapeHtml(src.target)}</span>` : ''}${src.timestamp ? ` · ${escapeHtml(timeAgo(src.timestamp))}` : ''}
        </button>`
        )
        .join('');
}

function onEntityClick(event) {
    const toggle = event.target.closest('[data-entity-sources]');
    if (toggle) {
        const list = toggle.parentElement.querySelector('[data-entity-source-list]');
        list.classList.toggle('hidden');
        toggle.querySelector('i').className =
            `fas ${list.classList.contains('hidden') ? 'fa-caret-right' : 'fa-caret-down'} mr-1`;
        return;
    }
    const source = event.target.closest('[data-source-result]');
    if (source) {
        const entity = entityCache.get(source.closest('[data-entity-key]').dataset.entityKey) || {};
        openResultAt(source.dataset.sourceResult, entity.type, entity.value);
        return;
    }
    const button = event.target.closest('[data-entity-status]');
    if (!button) return;
    const key = button.closest('[data-entity-key]').dataset.entityKey;
    const entity = entityCache.get(key) || {};
    const status = button.dataset.entityStatus;
    saveEntityTriage(key, entity.status === status ? null : status);
}

async function saveEntityTriage(key, status) {
    const entity = entityCache.get(key) || { key };
    const row = document.querySelector(`[data-entity-key="${CSS.escape(key)}"]`);
    const note = row?.querySelector('[data-entity-note]')?.value ?? entity.note ?? null;
    try {
        const response = await fetch(`/api/investigations/${investigationId}/entities`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ key, status: status === undefined ? entity.status || null : status, note }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        const updated = { ...entity, status: data.entity.status, note: data.entity.note };
        if (row) row.outerHTML = entityRow(updated);
        showTemporaryNotification(status === undefined ? 'Note saved' : 'Assessment saved', 'success');
    } catch (e) {
        showTemporaryNotification(`Failed to save: ${e.message}`, 'error');
    }
}
