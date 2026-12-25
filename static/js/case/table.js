// Investigation page: the Table tab, every account and breach of the case in rows to sort and
// filter (GET .../table; ?format=csv is the file).

const tableState = { loaded: false, rows: [], sort: 'kind', down: false, shown: 200 };
const TABLE_COLUMNS = [
    ['title', 'Site or record'],
    ['who', 'Username or name'],
    ['searched', 'Found by searching'],
    ['date', 'Date'],
    ['category', 'Category'],
    ['module', 'Module'],
];

function setupTablePanel() {
    const again = () => {
        tableState.shown = 200;
        renderTableRows();
    };
    document.getElementById('tableSearchInput').addEventListener('input', debounce(again, 150));
    document.getElementById('tableKindSelect').addEventListener('change', again);
    document.getElementById('tableLeakedOnly').addEventListener('change', again);
    document.getElementById('tableExport').href = caseUrl('table?format=csv');
}

async function loadTable() {
    const box = document.getElementById('tableRows');
    tableState.loaded = true;
    if (!tableState.rows.length)
        box.innerHTML = '<p class="text-gray-400"><i class="fas fa-spinner fa-spin mr-2"></i>Reading the records…</p>';
    try {
        tableState.rows = (await caseRequest('table')).rows.map((row) => ({
            ...row,
            text: [
                row.title,
                row.site,
                row.who,
                row.kind_label,
                row.category,
                row.module,
                row.url,
                ...row.searched.map((s) => s.display),
                ...row.facts.flat(),
            ]
                .join(' ')
                .toLowerCase(),
        }));
    } catch (error) {
        tableState.loaded = false;
        box.innerHTML = `<p class="text-red-400 text-sm">The table could not be loaded: ${escapeHtml(error.message)}</p>`;
        return;
    }
    const select = document.getElementById('tableKindSelect');
    const chosen = select.value;
    const kinds = new Map();
    tableState.rows.forEach((r) => kinds.set(r.kind, [r.kind_label, (kinds.get(r.kind)?.[1] || 0) + 1]));
    select.innerHTML =
        '<option value="">Every kind</option>' +
        [...kinds]
            .map(([kind, [label, n]]) => `<option value="${escapeAttr(kind)}">${escapeHtml(label)} (${n})</option>`)
            .join('');
    if (kinds.has(chosen)) select.value = chosen;
    renderTableRows();
}

function sortedTableRows() {
    const words = document.getElementById('tableSearchInput').value.toLowerCase().split(/\s+/).filter(Boolean);
    const kind = document.getElementById('tableKindSelect').value;
    const leaked = document.getElementById('tableLeakedOnly').checked;
    const rows = tableState.rows.filter(
        (r) =>
            (!kind || r.kind === kind) &&
            (!leaked || r.flags.includes('password')) &&
            words.every((w) => r.text.includes(w))
    );
    if (tableState.sort === 'kind') return rows; // the server's order: accounts, breaches, the rest
    const value = (r) => (tableState.sort === 'searched' ? r.searched[0]?.display || '' : r[tableState.sort] || '');
    const compare = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' }).compare;
    return [...rows].sort((a, b) => {
        const [x, y] = [value(a), value(b)];
        if (!x || !y) return x ? -1 : y ? 1 : 0; // rows without it last, either way
        return tableState.down ? compare(y, x) : compare(x, y);
    });
}

function tableRow(r) {
    const url = safeUrl(r.url);
    const leaked = r.flags.includes('password');
    const icon = r.site
        ? `<img src="/api/oi/icon/${encodeURIComponent(r.site)}" alt="" data-img-error="siteIconFailed" class="w-4 h-4 rounded-sm shrink-0">`
        : '<i class="fas fa-file-lines w-4 text-gray-600 text-[12px] text-center" aria-hidden="true"></i>';
    const facts = r.facts.map(([label, value]) => `${label}: ${value}`).join('\n');
    return `<tr class="border-t border-gray-800 hover:bg-gray-900 align-top" title="${escapeAttr(facts)}">
        <td class="py-2 pr-3"><div class="flex items-center gap-2 min-w-0">${icon}<span class="text-gray-100 truncate">${escapeHtml(r.title)}</span>${leaked ? '<i class="fas fa-key text-red-400 text-[11px]" title="Leaked a password"></i>' : ''}</div>
            <div class="text-xs text-gray-500 pl-6">${escapeHtml(r.kind_label)}</div></td>
        <td class="py-2 pr-3 break-words">${r.kind === 'account' ? pivotLogin(r.who) : pivotInText(r.who)}</td>
        <td class="py-2 pr-3 break-words">${r.searched.map((s) => pivotChip(s.type, s.value, s.display)).join(' ')}</td>
        <td class="py-2 pr-3 whitespace-nowrap text-gray-300">${escapeHtml(r.date)}</td>
        <td class="py-2 pr-3 text-gray-400">${escapeHtml(r.category)}</td>
        <td class="py-2 pr-3 text-gray-400">${escapeHtml(r.module)}</td>
        <td class="py-2 whitespace-nowrap"><div class="flex items-center justify-end gap-3">
            ${proofButton(r.url, r.title, r.result_id)}
            ${url ? `<a href="${escapeAttr(url)}" target="_blank" rel="noopener noreferrer" class="text-gray-500 hover:text-white" title="${escapeAttr(r.url)}"><i class="fas fa-arrow-up-right-from-square text-[11px]"></i></a>` : ''}
            ${r.result_id ? `<a href="#result-${encodeURIComponent(r.result_id)}" class="text-xs text-purple-300 hover:text-white">Result</a>` : ''}</div></td>
    </tr>`;
}

function renderTableRows() {
    const box = document.getElementById('tableRows');
    const rows = sortedTableRows();
    document.getElementById('tableCount').textContent =
        rows.length === tableState.rows.length
            ? `${rows.length} records`
            : `${rows.length} of ${tableState.rows.length} records`;
    if (!rows.length) {
        box.innerHTML = `<p class="text-sm text-gray-400">${tableState.rows.length ? 'No record matches.' : 'No accounts, breaches or other records yet.'}</p>`;
        return;
    }
    const heads = TABLE_COLUMNS.map(([key, label]) => {
        const on = tableState.sort === key;
        return `<th class="text-left font-medium pb-2 pr-3" aria-sort="${on ? (tableState.down ? 'descending' : 'ascending') : 'none'}"><button type="button" data-click="sortTable" data-args="${clickArgs(key)}" class="hover:text-white ${on ? 'text-purple-300' : ''}">${escapeHtml(label)}${on ? ` <i class="fas ${tableState.down ? 'fa-caret-down' : 'fa-caret-up'}"></i>` : ''}</button></th>`;
    }).join('');
    box.innerHTML = `<div class="overflow-x-auto"><table class="w-full text-sm table-fixed min-w-[64rem]">
        <colgroup><col class="w-[21%]"><col class="w-[21%]"><col class="w-[21%]"><col class="w-[9%]"><col class="w-[9%]"><col class="w-[10%]"><col class="w-[9%]"></colgroup>
        <thead class="text-xs text-gray-500"><tr>${heads}<th></th></tr></thead>
        <tbody>${rows.slice(0, tableState.shown).map(tableRow).join('')}</tbody></table></div>
        ${rows.length > tableState.shown ? `<div class="text-center mt-4"><button type="button" data-click="moreTableRows" class="text-sm text-purple-300 hover:text-white">Show more (${rows.length - tableState.shown} left)</button></div>` : ''}`;
}

registerActions({
    sortTable(key) {
        // a third click goes back to accounts, breaches, the rest
        if (tableState.sort !== key) Object.assign(tableState, { sort: key, down: key === 'date' });
        else if (tableState.down === (key === 'date')) tableState.down = !tableState.down;
        else Object.assign(tableState, { sort: 'kind', down: false });
        renderTableRows();
    },
    moreTableRows() {
        tableState.shown += 500;
        renderTableRows();
    },
});
