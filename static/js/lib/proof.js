// A page kept as proof: the server opens it signed in nowhere and saves its picture, HTML and
// archive in the case, each with its SHA-256 (services/page_capture.py).
import { clickArgs, escapeAttr, registerActions, safeUrl, showTemporaryNotification } from './dom.js';
import { sharedExclude } from './identifiers.js';

// The button beside an account's link. resultId: the result it is saved under (else the one it is
// shown in, else none)
export function proofButton(url, title = '', resultId = null, cls = 'text-gray-500 hover:text-white shrink-0') {
    if (!url || !/^https?:/i.test(safeUrl(url) || '')) return '';
    return `<button type="button" data-click="savePageProof" data-args="${clickArgs(url, title, resultId)}" class="${escapeAttr(cls)}" title="Save the page as proof: its picture, HTML, time and SHA-256" aria-label="Save the page as proof"><i class="fas fa-camera text-[11px]" aria-hidden="true"></i></button>`;
}

export async function savePageProof(url, title = '', resultId = null) {
    const button = this instanceof Element ? this : null;
    const investigationId = sharedExclude();
    if (!investigationId) {
        showTemporaryNotification('Select or create an investigation first - the page is saved there', 'error');
        return;
    }
    const icon = button?.querySelector('i');
    const before = icon?.className;
    if (button) button.disabled = true;
    if (icon) icon.className = 'fas fa-spinner fa-spin text-[11px]';
    showTemporaryNotification('Opening the page to save it…', 'info');
    try {
        const response = await fetch(`/api/investigations/${encodeURIComponent(investigationId)}/capture`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                url,
                title: String(title || '').slice(0, 200),
                parent_result_id: resultId || button?.closest('[data-result-id]')?.dataset.resultId || null,
            }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        const shown = data.title ? `“${data.title}”` : 'The page';
        const answer =
            data.status && data.status >= 400 ? ` The site answered ${data.status}: look at the picture.` : '';
        showTemporaryNotification(`${shown} is saved in the case.${answer}`, answer ? 'info' : 'success');
        document.dispatchEvent(new CustomEvent('case:saved', { detail: { result_id: data.result_id } }));
        if (icon) icon.className = 'fas fa-check text-emerald-300 text-[11px]';
    } catch (error) {
        showTemporaryNotification(error.message, 'error');
        if (icon) icon.className = before;
    } finally {
        if (button) button.disabled = false;
    }
}

registerActions({ savePageProof });
