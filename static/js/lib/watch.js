// Watching an identifier: chosen modules look it up again daily, weekly or monthly, and the case
// says only what no time before found (services/watches.py).
import { appConfirm, escapeAttr, escapeHtml, showTemporaryNotification } from './dom.js';
import { ENTITY_LABELS, getModules, moduleBadges } from './history.js';
import { sharedExclude } from './identifiers.js';

const EVERY = { daily: 'Every day', weekly: 'Every week', monthly: 'Every month' };
const TIMES = { daily: 30, weekly: 4, monthly: 1 };

export async function openWatchDialog(type, value, watch = null) {
    const investigationId = sharedExclude();
    if (!investigationId) {
        showTemporaryNotification('Select or create an investigation first - what is watched belongs to it', 'error');
        return;
    }
    const modules = (await getModules()).filter((m) => (m.accepts || []).includes(type));
    if (!modules.length) {
        showTemporaryNotification('No module looks this up', 'error');
        return;
    }
    document.getElementById('watchDialog')?.remove();
    // the quick free ones at first: a full username search every day is a lot of requests
    const chosen = (m) => (watch ? watch.modules.includes(m.id) : m.ready && m.cost !== 'paid' && m.speed !== 'slow');
    const anyChosen = modules.some(chosen);
    const every = watch?.every || 'weekly';
    const overlay = document.createElement('div');
    overlay.id = 'watchDialog';
    overlay.className = 'modal modal-open fixed inset-0 bg-black/70 flex items-center justify-center z-[80] p-4';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-labelledby', 'watchDialogTitle');
    overlay.innerHTML = `
        <form class="modal-panel bg-gray-900 rounded-lg p-6 max-w-lg w-full border border-gray-800 max-h-[90vh] overflow-y-auto custom-scrollbar">
            <h2 id="watchDialogTitle" class="text-lg font-semibold text-white">Watch this ${escapeHtml((ENTITY_LABELS[type] || type).toLowerCase())}</h2>
            <div class="font-mono text-purple-200 break-all mt-1">${escapeHtml(value)}</div>
            <p class="text-sm text-gray-400 mt-2 mb-4">It is looked up again while the toolkit is running, and the case's overview says what is new.</p>
            <div class="segmented mb-4" role="radiogroup" aria-label="How often">${Object.entries(EVERY)
                .map(
                    ([id, label]) =>
                        `<button type="button" data-every="${id}" role="radio" aria-checked="${id === every}" class="${id === every ? 'active' : ''}">${label}</button>`
                )
                .join('')}</div>
            <div class="space-y-1.5">${modules
                .map(
                    (m, i) => `
                <label class="flex items-center gap-3 p-2 rounded-md border border-gray-800 ${m.ready ? 'cursor-pointer hover:border-gray-600' : 'opacity-60'}">
                    <input type="checkbox" class="pick-box" value="${escapeAttr(m.id)}" data-paid="${m.cost === 'paid'}" ${m.ready ? '' : 'disabled'}
                        ${chosen(m) || (!anyChosen && i === modules.findIndex((x) => x.ready && x.cost !== 'paid')) ? 'checked' : ''}>
                    <span class="flex-1 min-w-0 text-white">${escapeHtml(m.name)}</span>${moduleBadges(m)}
                </label>`
                )
                .join('')}</div>
            <div class="flex justify-end gap-3 mt-6">
                <button type="button" data-watch-close class="btn-secondary">Cancel</button>
                <button type="submit" class="btn-primary !py-2 !px-4 text-sm">${watch ? 'Save' : 'Watch'}</button>
            </div>
        </form>`;
    document.body.appendChild(overlay);
    const back = document.activeElement;
    const close = () => {
        overlay.remove();
        document.removeEventListener('keydown', onKey, true);
        back?.focus?.();
    };
    const onKey = (e) => {
        if (e.key !== 'Escape' || document.getElementById('appConfirm')) return;
        e.stopPropagation();
        close();
    };
    document.addEventListener('keydown', onKey, true);
    overlay.querySelector('.segmented .active').focus();
    overlay.addEventListener('click', (e) => {
        if (e.target === overlay || e.target.closest('[data-watch-close]')) return close();
        const pick = e.target.closest('[data-every]');
        if (pick)
            overlay.querySelectorAll('[data-every]').forEach((b) => {
                b.classList.toggle('active', b === pick);
                b.setAttribute('aria-checked', String(b === pick));
            });
    });
    overlay.querySelector('form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const boxes = [...overlay.querySelectorAll('input:checked')];
        const how = overlay.querySelector('[data-every].active').dataset.every;
        if (!boxes.length) return showTemporaryNotification('Choose at least one module', 'error');
        const paid = boxes.filter((b) => b.dataset.paid === 'true');
        if (paid.length) {
            const names = paid.map((b) => modules.find((m) => m.id === b.value)?.name).join(', ');
            const ok = await appConfirm(
                `${names} would spend credits each time: about ${TIMES[how] * paid.length} paid lookup${TIMES[how] * paid.length > 1 ? 's' : ''} a month.`,
                { title: 'Use paid modules?', confirmLabel: 'Spend credits' }
            );
            if (!ok) return;
        }
        try {
            const response = await fetch(`/api/investigations/${encodeURIComponent(investigationId)}/watches`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    type,
                    value,
                    every: how,
                    modules: boxes.map((b) => b.value),
                    allow_paid: paid.length > 0,
                }),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
            close();
            showTemporaryNotification('Watched. The first look starts now; the overview shows what is new.', 'success');
            document.dispatchEvent(new CustomEvent('watches:changed'));
        } catch (error) {
            showTemporaryNotification(error.message, 'error');
        }
    });
}
