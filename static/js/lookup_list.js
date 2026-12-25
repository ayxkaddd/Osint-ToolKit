// Lookup page: recipes (lookups that follow one another, services/recipes.py) and pasted lists
// (many identifiers at once, with a table of what came back).

// ----------------- RECIPES -----------------

const recipeEls = { offer: document.getElementById('lookupRecipes'), runs: document.getElementById('recipeRuns') };
const RECIPE_STATES = {
    running: 'Running',
    asking: 'Waiting for you',
    done: 'Finished',
    stopped: 'Stopped',
    failed: 'Failed',
};
let recipeRuns = [];
let recipeTimer = null;

async function offerRecipes(candidate) {
    recipeEls.offer.innerHTML = '';
    if (!candidate) return;
    const response = await fetch(`/api/recipes?type=${encodeURIComponent(candidate.type)}`);
    const { recipes = [] } = response.ok ? await response.json() : {};
    if (!recipes.length || lastDetection?.candidates[0] !== candidate) return;
    recipeEls.offer.innerHTML = recipes
        .map(
            (r) => `<section class="card flex flex-wrap items-center gap-4">
            <div class="min-w-0 flex-1">
                <h2 class="font-semibold text-white">${escapeHtml(r.name)}</h2>
                <p class="text-sm text-gray-400 mt-0.5">${escapeHtml(r.about)} Paid modules are asked about first.</p>
            </div>
            <label class="text-sm text-gray-400 flex items-center gap-2">Go
                <select data-recipe-depth class="bg-gray-900 border border-gray-700 rounded-md py-1.5 px-2 text-white text-sm">${r.steps
                    .map(
                        (step, i) =>
                            `<option value="${i + 1}" ${i === r.steps.length - 1 ? 'selected' : ''} title="${escapeAttr(step)}">${i + 1} step${i ? 's' : ''}</option>`
                    )
                    .join('')}</select></label>
            <button type="button" data-click="startRecipe" data-args="${clickArgs(r.id, candidate.type, candidate.value)}" class="btn-secondary">Start</button>
        </section>`
        )
        .join('');
}

function recipeLookup(l) {
    const link =
        l.result_id && l.page
            ? jobResultLink({ result_id: l.result_id, module_page: l.page, investigation_id: l.investigation_id })
            : null;
    return `<div class="flex items-center justify-between gap-3 text-sm py-1">
        <span class="min-w-0 truncate"><span class="text-gray-200">${escapeHtml(l.name)}</span> <span class="font-mono text-purple-200 text-xs">${escapeHtml(l.value)}</span></span>
        <span class="text-xs shrink-0">${l.status ? jobStatusHtml({ status: l.status, summary: l.summary, error: l.error }) : ''}${link ? ` <a href="${escapeAttr(link)}" class="text-purple-300 hover:text-white ml-2">Open</a>` : ''}</span></div>`;
}

function recipeRunHtml(run) {
    const steps = run.steps
        .map(
            (step, i) => `<div>
            <div class="text-xs text-gray-500 mb-1">${i + 1}. ${escapeHtml(step.name)}${step.skipped.length ? ` <span title="Set them up in Settings">(not set up: ${escapeHtml(step.skipped.join(', '))})</span>` : ''}</div>
            ${step.lookups.map((l) => recipeLookup({ ...l, investigation_id: run.investigation_id })).join('') || (run.status === 'running' && i === run.steps.length - 1 ? '' : `<div class="text-sm text-gray-500">${step.targets.length ? 'Nothing to run.' : 'Nothing of this kind was found.'}</div>`)}</div>`
        )
        .join('');
    const asking = run.asking.length
        ? `<div class="panel !border-amber-700/60">
            <div class="text-sm text-gray-200 mb-2">These use paid credits. Run them?</div>
            ${run.asking.map((a) => `<label class="flex items-center gap-2 text-sm py-0.5 cursor-pointer"><input type="checkbox" class="pick-box" data-ask="${escapeAttr(a.index)}"><span class="text-gray-200">${escapeHtml(a.name)}</span><span class="font-mono text-purple-200 text-xs">${escapeHtml(a.value)}</span><span class="text-xs text-gray-500">${escapeHtml(a.cost_note || '')}</span></label>`).join('')}
            <div class="flex gap-2 mt-3"><button type="button" data-click="answerRecipe" data-args="${clickArgs(run.id, true)}" class="btn-primary !py-1.5 !px-3 text-sm">Run the ticked</button>
            <button type="button" data-click="answerRecipe" data-args="${clickArgs(run.id, false)}" class="btn-secondary !py-1.5">Go on without them</button></div></div>`
        : '';
    const live = ['running', 'asking'].includes(run.status);
    return `<section class="card space-y-3" data-run="${escapeAttr(run.id)}">
        <div class="flex items-center justify-between gap-3">
            <h2 class="font-semibold text-white min-w-0 truncate">${escapeHtml(run.name)} <span class="font-mono text-purple-200 text-sm font-normal">${escapeHtml(run.value)}</span></h2>
            <div class="flex items-center gap-3 text-sm shrink-0"><span class="${run.status === 'asking' ? 'text-amber-300' : 'text-gray-400'}">${live && run.status === 'running' ? '<i class="fas fa-spinner fa-spin mr-1"></i>' : ''}${RECIPE_STATES[run.status]}</span>
            ${live ? `<button type="button" data-click="stopRecipe" data-args="${clickArgs(run.id)}" class="text-gray-400 hover:text-red-300">Stop</button>` : `<a href="/api/investigations/${encodeURIComponent(run.investigation_id)}/view" class="text-purple-300 hover:text-white">Open the case</a>`}</div>
        </div>${run.error ? `<p class="text-sm text-red-300">${escapeHtml(run.error)}</p>` : ''}${steps}${asking}</section>`;
}

async function refreshRecipes() {
    clearTimeout(recipeTimer);
    try {
        const response = await fetch('/api/recipes/runs');
        if (!response.ok) return;
        recipeRuns = (await response.json()).runs;
    } catch {
        return;
    }
    // what is ticked stays ticked while the page is drawn again
    const ticked = new Set(
        [...recipeEls.runs.querySelectorAll('[data-ask]:checked')].map(
            (b) => `${b.closest('[data-run]').dataset.run}:${b.dataset.ask}`
        )
    );
    recipeEls.runs.innerHTML = recipeRuns.slice(0, 5).map(recipeRunHtml).join('');
    recipeEls.runs
        .querySelectorAll('[data-ask]')
        .forEach((b) => (b.checked = ticked.has(`${b.closest('[data-run]').dataset.run}:${b.dataset.ask}`)));
    if (recipeRuns.some((r) => ['running', 'asking'].includes(r.status)))
        recipeTimer = setTimeout(refreshRecipes, 2000);
}

async function postJson(url, body, method = 'POST') {
    const response = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: body && JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${response.status}`);
    return data;
}

// ----------------- A PASTED LIST -----------------

const listEls = {
    form: document.getElementById('listForm'),
    text: document.getElementById('listText'),
    file: document.getElementById('listFile'),
    found: document.getElementById('listFound'),
    results: document.getElementById('listResults'),
};
const LIST_SHOWN = 100;
const listState = { found: null, off: new Set(), batch: null, jobs: [], timer: null };

function switchLookupMode(mode) {
    document.getElementById('singleLookup').classList.toggle('hidden', mode !== 'one');
    document.getElementById('listLookup').classList.toggle('hidden', mode !== 'list');
    document.querySelectorAll('[data-lookup-mode]').forEach((b) => {
        b.classList.toggle('active', b.dataset.lookupMode === mode);
        b.setAttribute('aria-pressed', String(b.dataset.lookupMode === mode));
    });
    (mode === 'list' ? listEls.text : lookupEls.query).focus();
}

async function readList() {
    const text = listEls.text.value;
    if (!text.trim()) return;
    listEls.found.innerHTML =
        '<p class="text-gray-400"><i class="fas fa-spinner fa-spin mr-2"></i>Reading the list…</p>';
    try {
        listState.found = await postJson('/api/lookup/list', { text });
        listState.off.clear();
        renderList();
    } catch (error) {
        listEls.found.innerHTML = `<p class="text-red-400">${escapeHtml(error.message)}</p>`;
    }
}

// [{module, type, value, paid}] for what is ticked
function listLookups() {
    const picked = [...listEls.found.querySelectorAll('input[data-list-module]:checked')];
    return listState.found.items
        .filter((_, i) => !listState.off.has(i))
        .flatMap((item) =>
            picked
                .filter((box) => box.dataset.type === item.type)
                .map((box) => ({
                    module: box.dataset.listModule,
                    type: item.type,
                    value: item.value,
                    paid: box.dataset.paid === 'true',
                }))
        );
}

function updateListRun() {
    const lookups = listLookups();
    const paid = lookups.filter((l) => l.paid).length;
    const button = document.getElementById('listRun');
    button.disabled = !lookups.length || lookups.length > 1000;
    button.textContent = lookups.length ? `Run ${lookups.length} lookup${lookups.length > 1 ? 's' : ''}` : 'Run';
    document.getElementById('listCost').textContent =
        lookups.length > 1000 ? 'At most 1000 lookups at once' : paid ? `${paid} use paid credits` : '';
}

function renderList() {
    const { items, unclear, repeated, left_out: leftOut, modules } = listState.found;
    const kinds = [...new Set(items.map((i) => i.type))];
    const groups = kinds
        .map((kind) => {
            const n = items.filter((i) => i.type === kind).length;
            const offered = modules[kind] || [];
            // one quick free module at first: a list multiplies every tick
            const first =
                offered.find((m) => m.ready && m.cost !== 'paid' && m.speed !== 'slow') ||
                offered.find((m) => m.ready && m.cost !== 'paid');
            return `<div class="panel"><div class="text-sm text-gray-200 mb-2">${n} ${escapeHtml((ENTITY_LABELS[kind] || kind).toLowerCase())}${n > 1 ? ' entries' : ''}</div>
                <div class="flex flex-wrap gap-x-5 gap-y-2">${
                    offered
                        .map(
                            (
                                m
                            ) => `<label class="flex items-center gap-2 text-sm ${m.ready ? 'cursor-pointer' : 'opacity-50'}" title="${escapeAttr(m.ready ? m.cost_note || '' : (m.problems || []).join('; '))}">
                        <input type="checkbox" class="pick-box" data-list-module="${escapeAttr(m.id)}" data-type="${escapeAttr(kind)}" data-paid="${m.cost === 'paid'}" ${m.ready ? '' : 'disabled'} ${m === first ? 'checked' : ''}>
                        <span class="text-gray-300">${escapeHtml(m.name)}</span>${m.cost === 'paid' ? '<span class="tag">paid</span>' : ''}</label>`
                        )
                        .join('') || '<span class="text-sm text-gray-500">No module looks this up yet.</span>'
                }</div></div>`;
        })
        .join('');
    const rows = items
        .slice(0, LIST_SHOWN)
        .map(
            (
                item,
                i
            ) => `<label class="flex items-center gap-2 py-1 text-sm cursor-pointer"><input type="checkbox" class="pick-box" data-list-item="${i}" checked>
            <span class="font-mono text-purple-200 truncate">${escapeHtml(item.display)}</span><span class="text-xs text-gray-500">${escapeHtml(item.label)}</span></label>`
        )
        .join('');
    const notes = [
        items.length > LIST_SHOWN ? `The first ${LIST_SHOWN} of ${items.length} are listed; all of them run.` : '',
        repeated ? `${repeated} repeated.` : '',
        leftOut ? `${leftOut} past the limit of ${items.length} left out.` : '',
    ]
        .filter(Boolean)
        .join(' ');
    const lost = unclear.length
        ? `<details class="mt-3"><summary class="text-sm text-amber-300 cursor-pointer">${unclear.length} not recognised</summary><div class="mt-2 space-y-1 text-sm">${unclear
              .map(
                  (u) =>
                      `<div><span class="font-mono text-gray-300 break-all">${escapeHtml(u.text)}</span>${u.suggestions.length ? ` <span class="text-gray-500">has no country code:</span> ${u.suggestions.map((s) => `<button type="button" data-click="useListNumber" data-args="${clickArgs(u.text, s.value)}" class="text-purple-300 hover:text-white">${escapeHtml(s.display)} (${escapeHtml(s.country)})</button>`).join(', ')}` : ''}</div>`
              )
              .join('')}</div></details>`
        : '';
    listEls.found.innerHTML = items.length
        ? `<div class="card space-y-4"><div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-x-6 max-h-60 overflow-y-auto custom-scrollbar">${rows}</div>
            ${notes ? `<p class="text-xs text-gray-500">${escapeHtml(notes)}</p>` : ''}${groups}
            <div class="flex items-center justify-end gap-4"><span id="listCost" class="text-sm text-amber-300"></span>
                <button type="button" id="listRun" data-click="runList" class="btn-primary"></button></div></div>${lost}`
        : `<p class="text-gray-400">No identifier recognised in it.</p>${lost}`;
    if (items.length) updateListRun();
}

function renderListResults() {
    const jobs = listState.jobs;
    if (!jobs.length) return;
    const modules = [...new Map(jobs.map((j) => [j.module_id, j.module_name]))].sort((a, b) =>
        a[1].localeCompare(b[1])
    );
    const values = [...new Set([...jobs].reverse().map((j) => j.value))];
    const by = new Map(jobs.map((j) => [`${j.value}\n${j.module_id}`, j]));
    const left = jobs.filter((j) => ['queued', 'running'].includes(j.status)).length;
    listEls.results.innerHTML = `<div class="flex flex-wrap items-center gap-3 mt-10 mb-3">
            <h2 class="text-xl font-bold mr-auto">Results of the list</h2>
            <span role="status" class="text-sm text-gray-400">${left ? `<i class="fas fa-spinner fa-spin mr-1"></i>${jobs.length - left} of ${jobs.length} done` : `${jobs.length} done`}</span>
            ${left ? '<button type="button" data-click="stopList" class="btn-secondary !py-1.5">Stop</button>' : ''}
            <button type="button" data-click="exportList" class="btn-secondary !py-1.5">CSV</button>
        </div>
        <div class="overflow-x-auto"><table class="w-full text-sm"><thead class="text-xs text-gray-500"><tr><th class="text-left font-medium pb-2 pr-4">Looked up</th>${modules.map(([, name]) => `<th class="text-left font-medium pb-2 pr-4">${escapeHtml(name)}</th>`).join('')}</tr></thead>
        <tbody>${values
            .map(
                (value) =>
                    `<tr class="border-t border-gray-800 align-top"><td class="py-2 pr-4 font-mono text-purple-200 break-all">${escapeHtml(value)}</td>${modules
                        .map(([id]) => {
                            const job = by.get(`${value}\n${id}`);
                            if (!job) return '<td class="py-2 pr-4 text-gray-600">–</td>';
                            const link = jobResultLink(job);
                            const said = jobStatusHtml(job);
                            return `<td class="py-2 pr-4 text-xs">${link ? `<a href="${escapeAttr(link)}" class="hover:underline">${said}</a>` : said}</td>`;
                        })
                        .join('')}</tr>`
            )
            .join('')}</tbody></table></div>`;
}

async function followList() {
    clearTimeout(listState.timer);
    try {
        const response = await fetch(`/api/jobs?limit=2000&batch=${encodeURIComponent(listState.batch)}`);
        if (response.ok) listState.jobs = (await response.json()).jobs;
    } catch {
        /* asked again */
    }
    renderListResults();
    if (listState.jobs.some((j) => ['queued', 'running'].includes(j.status)))
        listState.timer = setTimeout(followList, 2000);
}

listEls.form.addEventListener('submit', (e) => {
    e.preventDefault();
    readList();
});
listEls.found.addEventListener('change', (e) => {
    const item = e.target.dataset.listItem;
    if (item !== undefined) listState.off[e.target.checked ? 'delete' : 'add'](Number(item));
    updateListRun();
});
const takeListFile = async (file) => {
    if (!file) return;
    if (file.size > 1_500_000) return showTemporaryNotification('The file is too large (max 1.5 MB)', 'error');
    listEls.text.value = await file.text();
    readList();
};
listEls.file.addEventListener('change', () =>
    takeListFile(listEls.file.files[0]).finally(() => (listEls.file.value = ''))
);
listEls.text.addEventListener('dragover', (e) => e.preventDefault());
listEls.text.addEventListener('drop', (e) => {
    if (!e.dataTransfer.files.length) return;
    e.preventDefault();
    takeListFile(e.dataTransfer.files[0]);
});
document
    .querySelectorAll('[data-lookup-mode]')
    .forEach((b) => b.addEventListener('click', () => switchLookupMode(b.dataset.lookupMode)));

registerActions({
    async startRecipe(id, type, value) {
        const depth = Number(this.closest('section').querySelector('[data-recipe-depth]').value);
        this.disabled = true;
        try {
            await postJson('/api/recipes/run', { recipe: id, type, value, depth });
            await refreshRecipes();
            recipeEls.runs.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } catch (error) {
            showTemporaryNotification(error.message, 'error');
        } finally {
            this.disabled = false;
        }
    },
    async answerRecipe(id, some) {
        const run = some
            ? [...this.closest('[data-run]').querySelectorAll('[data-ask]:checked')].map((b) => Number(b.dataset.ask))
            : [];
        if (some && !run.length) return showTemporaryNotification('Tick the ones to run', 'error');
        try {
            await postJson(`/api/recipes/runs/${encodeURIComponent(id)}/answer`, { run });
        } catch (error) {
            showTemporaryNotification(error.message, 'error');
        }
        refreshRecipes();
    },
    async stopRecipe(id) {
        await fetch(`/api/recipes/runs/${encodeURIComponent(id)}`, { method: 'DELETE' });
        refreshRecipes();
    },
    useListNumber(typed, value) {
        listEls.text.value = listEls.text.value.replace(typed, value);
        readList();
    },
    async runList() {
        const lookups = listLookups();
        const paid = lookups.filter((l) => l.paid).length;
        if (!listState.found.investigation_id && !window.getCurrentInvestigationId())
            return showTemporaryNotification('Select or create an investigation first', 'error');
        if (
            paid &&
            !(await appConfirm(`${paid} of these ${lookups.length} lookups use paid credits.`, {
                title: 'Spend credits?',
                confirmLabel: `Run ${lookups.length}`,
            }))
        )
            return;
        this.disabled = true;
        try {
            const started = await postJson('/api/jobs/list', {
                lookups: lookups.map(({ module, type, value }) => ({ module, type, value })),
            });
            listState.batch = started.batch;
            listState.jobs = [];
            await followList();
            listEls.results.scrollIntoView({ behavior: 'smooth', block: 'start' });
        } catch (error) {
            showTemporaryNotification(error.message, 'error');
        } finally {
            this.disabled = false;
        }
    },
    async stopList() {
        await fetch(`/api/jobs/list/${encodeURIComponent(listState.batch)}`, { method: 'DELETE' });
        followList();
    },
    exportList() {
        // a cell a spreadsheet can't take for a formula
        const cell = (v) =>
            `"${String(v ?? '')
                .replace(/^([=@\t\r]|[+-](?![\d\s().-]+$))/, "'$1")
                .replaceAll('"', '""')}"`;
        const rows = [['Looked up', 'Type', 'Module', 'Status', 'Result']].concat(
            [...listState.jobs]
                .reverse()
                .map((j) => [j.value, j.entity_type, j.module_name, j.status, j.summary || j.error || ''])
        );
        const file = new Blob([`\ufeff${rows.map((r) => r.map(cell).join(',')).join('\r\n')}`], { type: 'text/csv' });
        const link = Object.assign(document.createElement('a'), {
            href: URL.createObjectURL(file),
            download: 'lookups.csv',
        });
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    },
});

refreshRecipes();
