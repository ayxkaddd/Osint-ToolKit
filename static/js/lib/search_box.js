// Ctrl+K: search over every investigation (cases, identifiers, results, notes) and the modules.
// The header's lookup box ( / ) looks something up; this one finds what is already there.
import { escapeAttr, escapeHtml, timeAgo } from './dom.js';
import { ENTITY_LABELS } from './history.js';
import { getResources } from './pivots.js';

const PAGES = [
    { name: 'Dashboard', endpoint: '/dashboard', icon: 'fas fa-home' },
    { name: 'Lookup', endpoint: '/lookup', icon: 'fas fa-search' },
    { name: 'Investigations', endpoint: '/investigations', icon: 'fas fa-folder-open' },
    { name: 'Plugins', endpoint: '/plugins', icon: 'fas fa-puzzle-piece' },
    { name: 'Settings', endpoint: '/settings', icon: 'fas fa-cog' },
];
const WAIT = 120; // after the last key, before the server is asked

let box = null; // {root, input, list, back, request, timer, chosen, drawn, enter}

const viewOf = (id) => `/api/investigations/${encodeURIComponent(id)}/view`;

// What the server found, as sections of rows: {icon, title, note, href}
export function searchSections(found) {
    return [
        [
            'Investigations',
            found.cases.map((c) => ({
                icon: 'fas fa-folder-open',
                title: c.case,
                note: `${c.results_count} result${c.results_count === 1 ? '' : 's'}${c.status === 'active' ? '' : ` · ${c.status}`}`,
                href: viewOf(c.investigation_id),
            })),
        ],
        [
            'Identifiers',
            found.identifiers.map((e) => ({
                icon: 'fas fa-fingerprint',
                title: e.display,
                note: `${ENTITY_LABELS[e.type] || e.type} · ${e.case}`,
                href: `${viewOf(e.investigation_id)}?identifier=${encodeURIComponent(e.value)}#identifiers`,
            })),
        ],
        [
            'Results',
            found.results.map((r) => ({
                icon: 'fas fa-list',
                title: r.target ? `${r.module}: ${r.target}` : r.module,
                note: [r.case, r.timestamp && timeAgo(r.timestamp)].filter(Boolean).join(' · '),
                href: `${viewOf(r.investigation_id)}#result-${encodeURIComponent(r.result_id)}`,
            })),
        ],
        [
            'Notes',
            found.notes.map((n) => ({
                icon: 'fas fa-sticky-note',
                title: n.title,
                note: [n.case, n.snippet].filter(Boolean).join(' · '),
                href: `/api/investigations/${encodeURIComponent(n.investigation_id)}/notes/view#note-${encodeURIComponent(n.note_id)}`,
            })),
        ],
    ].filter(([, rows]) => rows.length);
}

// Modules and pages whose name or description has every word, the names first
export function matchingModules(modules, query) {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    const all = [
        ...modules.map((m) => ({ ...m, icon: `${m.icon_type || 'fas'} fa-${m.icon || 'cube'}` })),
        ...PAGES.map((p) => ({ ...p, short: '' })),
    ];
    const has = (text) => words.every((w) => (text || '').toLowerCase().includes(w));
    const byName = all.filter((m) => has(m.name));
    const byText = words.length ? all.filter((m) => !has(m.name) && has(`${m.name} ${m.description || ''}`)) : [];
    return [...byName, ...byText].map((m) => ({
        icon: m.icon,
        title: m.name,
        note: m.short || m.description || '',
        href: m.endpoint,
    }));
}

function rowHtml(row, index) {
    return `<a href="${escapeAttr(row.href)}" id="searchRow${index}" role="option" aria-selected="false" tabindex="-1"
        class="search-row flex items-center gap-3 px-4 py-2 text-gray-200">
        <i class="${escapeAttr(row.icon)} w-5 text-center text-gray-500 shrink-0" aria-hidden="true"></i>
        <span class="truncate shrink-0 max-w-[60%]">${escapeHtml(row.title)}</span>
        <span class="truncate text-xs text-gray-500 ml-auto">${escapeHtml(row.note)}</span></a>`;
}

function draw(sections, empty = '') {
    let index = 0;
    box.list.innerHTML =
        sections
            .map(
                ([label, rows]) =>
                    `<div class="px-4 pt-3 pb-1 text-xs text-gray-500">${escapeHtml(label)}</div>${rows.map((r) => rowHtml(r, index++)).join('')}`
            )
            .join('') || `<p class="px-4 py-3 text-sm text-gray-500">${escapeHtml(empty)}</p>`;
    choose(0);
}

// The list is now the one for this query. Enter pressed before it was there goes now.
function settle(query) {
    box.drawn = query;
    if (box.enter) go(box.enter.newTab);
}

function go(newTab) {
    const href = box.list.querySelectorAll('.search-row')[box.chosen]?.getAttribute('href');
    box.enter = null;
    if (!href) return;
    if (newTab) return void window.open(href, '_blank', 'noopener');
    closeSearch();
    window.location.href = href;
}

function choose(index) {
    const rows = [...box.list.querySelectorAll('.search-row')];
    box.chosen = rows.length ? (index + rows.length) % rows.length : -1;
    rows.forEach((row, i) => row.setAttribute('aria-selected', String(i === box.chosen)));
    rows[box.chosen]?.scrollIntoView({ block: 'nearest' });
    if (box.chosen >= 0) box.input.setAttribute('aria-activedescendant', `searchRow${box.chosen}`);
    else box.input.removeAttribute('aria-activedescendant');
}

async function update() {
    const query = box.input.value.trim();
    const mine = box;
    const request = ++box.request;
    const current = () => box === mine && request === mine.request;
    const modules = (await getResources()).modules || [];
    if (!current()) return;
    if (!query) {
        draw([['Go to', matchingModules(modules, '')]]);
        return settle(query);
    }

    const lookUp = [
        'Look up',
        [
            {
                icon: 'fas fa-search',
                title: query,
                note: 'Run a new lookup',
                href: `/lookup?q=${encodeURIComponent(query)}`,
            },
        ],
    ];
    const goTo = matchingModules(modules, query).slice(0, 5);
    const pages = goTo.length ? [['Go to', goTo]] : [];
    try {
        const response = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const found = searchSections(await response.json());
        // a module by its name is what was meant; else what the cases have comes first
        const named = goTo.some((m) => m.title.toLowerCase().startsWith(query.toLowerCase()));
        if (!current()) return;
        draw([...(named ? pages : []), ...found, ...(named ? [] : pages), lookUp]);
        settle(query);
    } catch (error) {
        console.error('Search failed:', error);
        if (!current()) return;
        box.enter = null;
        draw([...pages, lookUp]);
        box.list.insertAdjacentHTML(
            'afterbegin',
            '<p class="px-4 pt-3 text-sm text-red-300">Could not search the investigations.</p>'
        );
        settle(query);
    }
}

export function closeSearch() {
    if (!box) return;
    clearTimeout(box.timer);
    box.root.remove();
    const back = box.back;
    box = null;
    if (back?.isConnected) back.focus({ preventScroll: true });
}

export function openSearch() {
    if (box) return box.input.select();
    const root = document.createElement('div');
    root.id = 'searchBox';
    root.className = 'fixed inset-0 z-[90] bg-black/60 flex items-start justify-center px-4 pt-[12vh]';
    root.setAttribute('role', 'dialog');
    root.setAttribute('aria-modal', 'true');
    root.setAttribute('aria-label', 'Search');
    root.innerHTML = `
        <div class="menu w-full max-w-2xl overflow-hidden">
            <input type="text" autocomplete="off" spellcheck="false" role="combobox" aria-expanded="true" aria-controls="searchList"
                aria-label="Search cases, identifiers, notes and modules" placeholder="Search cases, identifiers, notes, modules…"
                class="w-full bg-transparent px-4 py-3 text-white placeholder-gray-500 border-b border-gray-800 focus:outline-none">
            <div id="searchList" role="listbox" class="max-h-[60vh] overflow-y-auto custom-scrollbar pb-2"></div>
        </div>`;
    box = {
        root,
        input: root.querySelector('input'),
        list: root.querySelector('#searchList'),
        back: document.activeElement,
        request: 0,
        timer: null,
        chosen: -1,
        drawn: null, // the query the list is for
        enter: null, // Enter pressed before its list was there
    };
    document.body.appendChild(root);
    box.input.focus();
    update();

    box.input.addEventListener('input', () => {
        clearTimeout(box.timer);
        box.request += 1; // the answer to what was typed before is no longer wanted
        box.enter = null;
        box.timer = setTimeout(update, WAIT);
    });
    root.addEventListener('mousedown', (event) => {
        if (event.target === root) closeSearch();
    });
    root.addEventListener('mousemove', (event) => {
        const row = event.target.closest('.search-row');
        if (!row || row.getAttribute('aria-selected') === 'true') return;
        choose([...box.list.querySelectorAll('.search-row')].indexOf(row));
    });
    root.addEventListener('click', (event) => {
        // the same page with another #part doesn't load again: the box has to go
        if (event.target.closest('.search-row') && !event.ctrlKey && !event.metaKey) closeSearch();
    });
    root.addEventListener('keydown', (event) => {
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            choose(box.chosen + (event.key === 'ArrowDown' ? 1 : -1));
        } else if (event.key === 'Enter' && !event.isComposing) {
            event.preventDefault();
            const newTab = event.ctrlKey || event.metaKey;
            // typed and entered at once: what is listed is still for the text before
            if (box.drawn === box.input.value.trim()) go(newTab);
            else box.enter = { newTab };
        } else if (event.key === 'Tab') event.preventDefault(); // the keys stay in the box
    });
}

// Before the page's own keys. In a note Ctrl+K is the notes' own (notes.js)
document.addEventListener(
    'keydown',
    (event) => {
        if (event.key === 'Escape' && box) {
            event.preventDefault();
            event.stopImmediatePropagation();
            closeSearch();
            return;
        }
        if (!(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey || event.key.toLowerCase() !== 'k')
            return;
        if (event.target instanceof Element && event.target.closest('#noteSidebar, .cm-editor')) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (box) closeSearch();
        else openSearch();
    },
    true
);
