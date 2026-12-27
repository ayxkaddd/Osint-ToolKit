// A page kept as proof: the server opens it signed in nowhere and saves its picture, HTML and
// archive in the case, each with its SHA-256 (services/page_capture.py). A page the case has
// already isn't saved again: its button says so and opens the saved one.
import { openContextMenu } from './context_menu.js';
import { clickArgs, escapeAttr, fmtDateTime, registerActions, safeUrl, showTemporaryNotification } from './dom.js';
import { sharedExclude } from './identifiers.js';

const ICON = 'text-[11px]';
const LOOKS = {
    none: [`fas fa-camera ${ICON}`, () => 'Save the page as proof: its picture, HTML, time and SHA-256'],
    saving: [`fas fa-spinner fa-spin ${ICON}`, () => 'Saving the page…'],
    saved: [
        `fas fa-check text-emerald-300 ${ICON}`,
        (page) =>
            `Page already saved${page.saved_at ? ` (${fmtDateTime(page.saved_at)})` : ''}, click to open it, right-click to save it again`,
    ],
};

let pagesOf = null; // the investigation `pages` is of
let pages = new Map(); // address -> {result_id, saved_at}
const saving = new Set(); // addresses being saved now

// The same page written two ways ("https://GitHub.com/jdoe/"); page_key in services/page_capture.py
export function pageKey(url) {
    try {
        const u = new URL(url);
        return `${u.host}${u.pathname.replace(/\/+$/, '')}${u.search}${u.hash}`;
    } catch {
        return String(url);
    }
}

function stateOf(key) {
    if (saving.has(key)) return ['saving', null];
    return pages.has(key) ? ['saved', pages.get(key)] : ['none', null];
}

// Every button on the page says what its page's state is now
function updateButtons() {
    document.querySelectorAll('[data-proof]').forEach((button) => {
        const [state, page] = stateOf(button.dataset.proof);
        const [icon, title] = LOOKS[state];
        button.querySelector('i').className = icon;
        button.title = title(page);
        button.setAttribute('aria-label', button.title);
        button.disabled = state === 'saving';
    });
}

async function loadSavedPages(again = false) {
    const investigationId = sharedExclude();
    if (!again && investigationId === pagesOf) return;
    if (investigationId !== pagesOf) pages = new Map();
    pagesOf = investigationId;
    if (investigationId) {
        try {
            const response = await fetch(`/api/investigations/${encodeURIComponent(investigationId)}/captures`);
            if (!response.ok) return;
            const data = await response.json();
            if (pagesOf !== investigationId) return; // another investigation was selected meanwhile
            pages = new Map(data.pages.map((p) => [pageKey(p.url), p]));
        } catch {
            return; // the buttons still save; the server says when it has the page
        }
    }
    updateButtons();
}

// The button beside an account's link. resultId: the result it is saved under (else the one it is
// shown in, else none)
export function proofButton(url, title = '', resultId = null, cls = 'text-gray-500 hover:text-white shrink-0') {
    if (!url || !/^https?:/i.test(safeUrl(url) || '')) return '';
    loadSavedPages();
    const key = pageKey(url);
    const [state, page] = stateOf(key);
    const [icon, text] = LOOKS[state];
    const said = escapeAttr(text(page));
    return `<button type="button" data-click="savePageProof" data-args="${clickArgs(url, title, resultId)}" data-proof="${escapeAttr(key)}" class="${escapeAttr(cls)}" title="${said}" aria-label="${said}" ${state === 'saving' ? 'disabled' : ''}><i class="${icon}" aria-hidden="true"></i></button>`;
}

// On the case's own page it opens there; from a module page or the graph in a new tab, so
// what is on screen stays
function openSavedPage(page) {
    const hash = `#result-${encodeURIComponent(page.result_id)}`;
    if (!document.getElementById('timelinePanel')) {
        window.open(`/api/investigations/${encodeURIComponent(pagesOf)}/view${hash}`, '_blank', 'noopener');
    } else if (location.hash === hash) window.openLinkedResult();
    else location.hash = hash;
}

export async function savePageProof(url, title = '', resultId = null, again = false) {
    const button = this instanceof Element ? this : null;
    const investigationId = sharedExclude();
    if (!investigationId) {
        showTemporaryNotification('Select or create an investigation first - the page is saved there', 'error');
        return;
    }
    const key = pageKey(url);
    if (saving.has(key)) return;
    if (!again && pagesOf === investigationId && pages.has(key)) return openSavedPage(pages.get(key));
    const parent = resultId || button?.closest('[data-result-id]')?.dataset.resultId || null;
    saving.add(key);
    updateButtons();
    showTemporaryNotification('Opening the page to save it…', 'info');
    try {
        const response = await fetch(`/api/investigations/${encodeURIComponent(investigationId)}/capture`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url, title: String(title || '').slice(0, 200), parent_result_id: parent, again }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        if (pagesOf === investigationId) pages.set(key, { result_id: data.result_id, saved_at: data.saved_at });
        const shown = data.title ? `“${data.title}”` : 'The page';
        const answer =
            data.status && data.status >= 400 ? ` The site answered ${data.status}: look at the picture.` : '';
        if (data.already) showTemporaryNotification('This page was already saved in the case.', 'info');
        else showTemporaryNotification(`${shown} is saved in the case.${answer}`, answer ? 'info' : 'success');
        document.dispatchEvent(new CustomEvent('case:saved', { detail: { result_id: data.result_id } }));
    } catch (error) {
        showTemporaryNotification(error.message, 'error');
    } finally {
        saving.delete(key);
        updateButtons();
    }
}

// Saved or deleted elsewhere: the results removed here, another investigation, another tab
const reload = () => pagesOf && document.querySelector('[data-proof]') && loadSavedPages(true);
document.addEventListener('case:removed', reload);
document.addEventListener('investigation:changed', () => loadSavedPages());
document.addEventListener('visibilitychange', () => document.visibilityState === 'visible' && reload());

// A page changes: the one saved stays, and another is saved beside it with its own time
document.addEventListener(
    'contextmenu',
    (event) => {
        const button = event.target.closest?.('[data-proof]');
        const page = button && pages.get(button.dataset.proof);
        if (!page || saving.has(button.dataset.proof)) return;
        event.preventDefault();
        event.stopPropagation(); // not the menu of the result it is in
        const [url, title, resultId] = JSON.parse(button.dataset.args);
        openContextMenu(
            event,
            [
                {
                    label: 'Open the saved page',
                    icon: 'fa-arrow-up-right-from-square',
                    onClick: () => openSavedPage(page),
                },
                {
                    label: 'Save again',
                    icon: 'fa-camera',
                    onClick: () => savePageProof.call(button, url, title, resultId, true),
                },
            ],
            '',
            button
        );
    },
    true
);

registerActions({ savePageProof });
