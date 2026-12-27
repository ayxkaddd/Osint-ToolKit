// Investigation page: that what was collected is still what it was. The line at the end of the
// Overview (the last check of the originals, and the case's log) and the one under a result
// (its originals and what happened to it). services/investigations/custody.py

const CUSTODY_ACTIONS = {
    log_started: 'The log starts',
    sealed: 'Kept as it was then',
    collected: 'Collected',
    follow_up: 'Follow-up collected',
    retried: 'Looked up again',
    added: 'Added by hand',
    logged_late: 'Collected (noted later)',
    assessed: 'Assessed',
    identifier_added: 'Identifier added by hand',
    no_answer: 'Lookup without an answer',
    moved_in: 'Moved here from another case',
    moved_out: 'Moved to another case',
    deleted: 'Deleted',
    restored: 'Restored',
    purged: 'Deleted for good',
    note_created: 'Note written',
    note_deleted: 'Note deleted',
    note_restored: 'Note restored',
    note_purged: 'Note deleted for good',
    case_deleted: 'Case deleted',
    case_restored: 'Case restored',
    checked: 'Originals checked',
    exported: 'Exported',
    imported: 'Imported',
};
const CUSTODY_PROBLEMS = {
    changed: 'was changed after it was collected',
    missing: 'is missing',
    unreadable: "can't be read",
    not_logged: 'is not in the log',
    no_original: 'has no original',
    log_changed: 'was changed',
    log_missing: 'does not follow the one before: lines are missing',
    log_unreadable: "can't be read",
};
const TRIAGE_WORDS = { none: 'not assessed', false_positive: 'false positive' };

const custodyModule = (service) => (service ? moduleInfo(service).name : '');
const custodyCount = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`;

// "27 Dec 2026, 02:22:56 GMT+2": a time as proof says its zone
function custodyTime(value) {
    const date = new Date(value);
    if (!value || isNaN(date)) return '';
    return date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'long' });
}

function custodyLineText(line) {
    const words = (status) => TRIAGE_WORDS[status] || status || '';
    const parts = [
        custodyModule(line.module),
        line.method && line.module !== 'manual' ? methodLabel(line.method) : '',
        line.query,
        line.action === 'assessed' ? `${words(line.before)} → ${words(line.after)}` : '',
        line.note_changed ? 'note changed' : '',
        line.partial ? 'partial' : '',
        line.why,
        line.action === 'checked'
            ? line.problems
                ? custodyCount(line.problems, 'problem')
                : `${custodyCount(line.originals_checked || 0, 'original')} unchanged`
            : '',
        line.note,
        (line.changed || []).join(', '),
        line.hash_list ? `hash of its list of files: ${line.hash_list}` : '',
    ];
    return parts.filter(Boolean).join(' · ');
}

const custodyLinesHtml = (lines) =>
    lines
        .map(
            (line) => `<li class="flex flex-wrap gap-x-3 py-1">
                <span class="text-gray-500 shrink-0">${escapeHtml(custodyTime(line.at))}</span>
                <span class="text-gray-200">${escapeHtml(CUSTODY_ACTIONS[line.action] || String(line.action).replace(/_/g, ' '))}</span>
                <span class="text-gray-400 min-w-0 break-all">${escapeHtml(custodyLineText(line))}</span></li>`
        )
        .join('');

// ----------------- THE CASE -----------------

function custodyProblemHtml(p) {
    const said = escapeHtml(CUSTODY_PROBLEMS[p.what] || p.what);
    if (p.line) return `<li>Line ${escapeHtml(p.line)} of the log ${said}.</li>`;
    const name = [custodyModule(p.module), p.file].filter(Boolean).join(', ') || 'A result';
    const known = p.result_id && allResults.some((r) => r.result_id === p.result_id);
    const shown = known
        ? `<a href="#result-${encodeURIComponent(p.result_id)}" class="underline hover:text-white break-all">${escapeHtml(name)}</a>`
        : `<span class="break-all">${escapeHtml(name)}</span>`;
    return `<li>${shown} ${said}.</li>`;
}

function custodyCheckHtml(check) {
    if (!check) return '<span>The originals of this case were not checked yet. It is done once a week.</span>';
    const kept = [
        custodyCount(check.originals, 'original'),
        check.files ? custodyCount(check.files, 'added file') : '',
    ].filter(Boolean);
    const when = `<span title="${escapeAttr(custodyTime(check.at))}">checked ${escapeHtml(timeAgo(check.at))}</span>`;
    if (!check.problems_count) return `<span>${escapeHtml(kept.join(' and '))}, all unchanged, ${when}.</span>`;
    const more = check.problems_count - check.problems.length;
    return `<div class="text-red-400 min-w-0"><span>${escapeHtml(custodyCount(check.problems_count, 'problem'))} found, ${when}:</span>
        <ul class="mt-1 space-y-0.5">${check.problems.map(custodyProblemHtml).join('')}${more > 0 ? `<li>and ${more} more.</li>` : ''}</ul></div>`;
}

// The end of the Overview; overview.js puts the box there and calls this
async function loadCaseCustody(check) {
    const box = document.querySelector('[data-case-custody]');
    if (!box) return;
    try {
        const found = check || (await caseRequest('custody')).check;
        box.innerHTML = `<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-xs text-gray-500">
            ${custodyCheckHtml(found)}
            <button type="button" data-click="checkCaseCustody" class="text-purple-300 hover:text-white">Check now</button>
            <button type="button" data-click="toggleCaseLog" class="text-purple-300 hover:text-white">Show log</button></div>
            <ul data-case-log class="hidden mt-3 card !py-2 text-xs max-h-96 overflow-y-auto divide-y divide-gray-800"></ul>`;
    } catch {
        box.innerHTML = ''; // the case is shown without it
    }
}

async function checkCaseCustody() {
    this.disabled = true;
    this.textContent = 'Checking…';
    try {
        await loadCaseCustody((await caseRequest('custody/check', { method: 'POST' })).check);
    } catch (error) {
        showTemporaryNotification(`Could not check: ${error.message}`, 'error');
        loadCaseCustody();
    }
}

async function toggleCaseLog() {
    const list = document.querySelector('[data-case-log]');
    const open = list.classList.contains('hidden');
    if (open) {
        try {
            const { lines, total } = await caseRequest('custody?log=1');
            const more = total - lines.length;
            list.innerHTML =
                custodyLinesHtml(lines) +
                (more > 0 ? `<li class="py-1 text-gray-500">${more} earlier lines are in the export.</li>` : '');
        } catch (error) {
            showTemporaryNotification(`Could not read the log: ${error.message}`, 'error');
            return;
        }
    }
    list.classList.toggle('hidden', !open);
    this.textContent = open ? 'Hide log' : 'Show log';
}

// ----------------- ONE RESULT -----------------

const CUSTODY_KINDS = { follow_up: 'follow-up', retried: 'retry' };
const CUSTODY_SINCE = { sealed: 'original kept since', moved_in: 'moved here', imported: 'imported' };

async function loadResultCustody(resultId) {
    const box = document.querySelector(`[data-custody-for="${CSS.escape(resultId)}"]`);
    if (!box) return;
    try {
        const { originals, history } = await caseRequest(`results/${encodeURIComponent(resultId)}/custody`);
        if (!originals.length) return;
        const rows = originals
            .map((o) => {
                const kind = CUSTODY_KINDS[o.action];
                const what = kind ? `${kind}${o.action === 'follow_up' ? ` (${methodLabel(o.method)})` : ''}` : '';
                const when =
                    CUSTODY_SINCE[o.action] && o.collected
                        ? `Collected ${fmtDateTime(o.collected)}, ${CUSTODY_SINCE[o.action]} ${custodyTime(o.at)}`
                        : `${o.action === 'added' ? 'Added' : 'Collected'} ${custodyTime(o.at)}`;
                return `<li class="flex flex-wrap items-baseline gap-x-3">
                    <span>${escapeHtml(when)}${what ? ` · ${escapeHtml(what)}` : ''}</span>
                    <span class="font-mono text-[10px]" title="SHA-256 ${escapeAttr(o.sha256)}">sha256 ${escapeHtml(o.sha256.slice(0, 16))}…</span>
                    <a href="${escapeAttr(caseUrl(`originals/${encodeURIComponent(o.name)}`))}" class="text-purple-300 hover:text-white" title="The answer as it was saved, never changed since (.json.gz)">Download original</a></li>`;
            })
            .join('');
        box.innerHTML = `<ul class="space-y-1">${rows}</ul>${
            history.length > 1
                ? `<details class="mt-1"><summary class="hover:text-gray-300 cursor-pointer select-none">What happened to it</summary><ul class="mt-1">${custodyLinesHtml(history)}</ul></details>`
                : ''
        }`;
    } catch {
        box.innerHTML = ''; // the result is shown without it
    }
}

registerActions({ checkCaseCustody, toggleCaseLog });
