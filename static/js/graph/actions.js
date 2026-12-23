// The selected node's actions, in a small bar over it: look it up, open or fold it, settle it
// as a lead, assess it, focus, hide, copy. It follows the node while the graph moves (only
// its place changes: the buttons are drawn again when the node or what it can do changes).
// Methods of GraphView (view.js).
import { faIcon } from '../lib/icons.js';
import { OFF } from './style.js';
import { TRIAGE } from './pivot.js';

const esc = (value) => window.escapeHtml(value);
const attr = (value) => window.escapeAttr(value);

export const acting = {
    buildActions() {
        this.actions = this.root.querySelector('.graph-actions');
        this.actions.addEventListener('click', (e) => {
            const button = e.target.closest('[data-action]');
            const node = this.actionNode();
            if (button && node) this.onAction(button.dataset.action, node, button);
        });
        // the bar is the graph's: a click on it doesn't reach the canvas under it
        this.actions.addEventListener('pointerdown', (e) => e.stopPropagation());
    },

    watchActions() {
        const cy = this.cy;
        const again = () => this.renderActions();
        cy.on('select unselect', 'node', again);
        cy.on('remove', 'node', again);
        cy.on('data', 'node', (e) => e.target.selected() && again());
        cy.on('viewport', () => this.placeActions());
        cy.on('position', 'node', (e) => e.target.selected() && this.placeActions());
        // not over a node being dragged
        cy.on('grab', 'node', () => this.actions.classList.add('hidden'));
        cy.on('free', 'node', again);
    },

    // The one selected node the bar is for, if it is drawn
    actionNode() {
        const selected = this.cy?.$('node:selected');
        if (selected?.length !== 1 || selected.is(OFF) || this.linking) return null;
        return ['pending', 'more'].includes(selected.data('kind')) ? null : selected;
    },

    // The bar for the selected node (drawn when the node or what it can do changed)
    renderActions() {
        if (!this.actions) return;
        const node = this.actionNode();
        if (!node) {
            this.actions.classList.add('hidden');
            this.actionsFor = null;
            return;
        }
        const html = this.actionsHtml(node);
        if (html !== this.actionsFor) {
            this.actionsFor = html;
            this.actions.innerHTML = html;
        }
        this.actions.classList.remove('hidden');
        this.placeActions();
    },

    // Its place only, once per frame: over the node, else under its label
    placeActions() {
        if (!this.actions || this.actions.classList.contains('hidden') || this.actionsFrame) return;
        this.actionsFrame = requestAnimationFrame(() => {
            this.actionsFrame = null;
            const node = this.actionNode();
            if (!node) return;
            const b = node.renderedBoundingBox({ includeLabels: false });
            const area = this.viewArea();
            const w = this.actions.offsetWidth;
            const h = this.actions.offsetHeight;
            const off = b.x2 < area.x1 || b.x1 > area.x2 || b.y2 < 0 || b.y1 > area.y2;
            this.actions.style.visibility = off ? 'hidden' : '';
            if (off) return;
            let y = b.y1 - h - 12;
            if (y < 4) y = node.renderedBoundingBox({ includeLabels: true }).y2 + 8;
            const x = Math.min(Math.max((b.x1 + b.x2) / 2 - w / 2, area.x1 + 4), area.x2 - w - 4);
            this.actions.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
        });
    },

    actionsHtml(node) {
        const d = node.data();
        const button = (action, icon, title, { on = false, text = '' } = {}) =>
            `<button type="button" data-action="${attr(action)}" title="${attr(title)}" aria-label="${attr(title)}" aria-pressed="${on}"
                class="h-7 min-w-7 px-1.5 inline-flex items-center justify-center gap-1 rounded-md text-xs ${on ? 'bg-purple-900/60 text-purple-200' : 'text-gray-300 hover:text-white hover:bg-gray-800'}"><i class="${faIcon(attr(icon))} w-3.5 text-[12px] text-center" aria-hidden="true"></i>${text ? esc(text) : ''}</button>`;
        const divider = '<span class="w-px h-4 bg-gray-800 mx-0.5"></span>';
        const parts = [];
        if (d.kind === 'identifier' || (d.kind === 'manual' && this.canAddToCase(d.id)))
            parts.push(button('lookUp', 'search', 'Look it up with a module (Enter)', { text: 'Look up' }));
        if (d.kind === 'card' && d.url && window.safeUrl(d.url))
            parts.push(button('openPage', 'external-link', 'Open the page', { text: 'Open' }));
        if (['identifier', 'card', 'lookup', 'group'].includes(d.kind)) {
            const open = d.open && node.outgoers('node').length;
            const hidden = d.kind === 'group' ? d.count : d.hidden;
            if (open) parts.push(button('toggle', 'compress', 'Fold what is under it (Space)'));
            else if (hidden)
                parts.push(button('toggle', 'expand', `Show the ${hidden} under it (Space)`, { text: `+${hidden}` }));
        }
        if (d.kind === 'identifier') {
            const mark = this.state.data.leads?.[d.id];
            parts.push(
                divider,
                button(
                    'checked',
                    'check-double',
                    mark === 'done' ? 'Checked (click to undo)' : 'Checked some other way: not a lead any more',
                    {
                        on: mark === 'done',
                    }
                ),
                button(
                    'deadEnd',
                    'ban',
                    mark === 'dead_end' ? 'A dead end (D to undo)' : 'A dead end: nothing more to find (D)',
                    {
                        on: d.lead === 'dead_end',
                    }
                ),
                button(
                    'assess',
                    TRIAGE_ICONS[d.status] || 'flag',
                    d.status
                        ? `${TRIAGE[d.status].label}: change the assessment`
                        : 'Assess: confirmed, important, false positive',
                    {
                        on: !!d.status,
                    }
                ),
                button('note', 'sticky-note', d.note ? 'Edit the note' : 'Add a note', { on: !!d.note })
            );
        }
        if (d.kind === 'manual') parts.push(button('edit', 'pencil', 'Edit'));
        parts.push(
            divider,
            button('focus', 'crosshairs', 'Focus on it (F)'),
            button('hide', 'eye-slash', 'Hide it (H)')
        );
        if (d.kind === 'identifier') parts.push(button('copy', 'copy', 'Copy'));
        // no divider at either end or two in a row
        return parts
            .filter((p, i) => p !== divider || (i > 0 && i < parts.length - 1 && parts[i - 1] !== divider))
            .join('');
    },

    onAction(action, node, button) {
        const id = node.id();
        if (action === 'lookUp') this.lookUp(node, button);
        else if (action === 'openPage') window.open(window.safeUrl(node.data('url')), '_blank', 'noopener,noreferrer');
        else if (action === 'toggle') this.toggle(node, { record: true });
        else if (action === 'checked') this.toggleChecked(node);
        else if (action === 'deadEnd') this.toggleDeadEnd(node);
        else if (action === 'assess') {
            const triage = (status) => ({
                label: TRIAGE[status].label,
                icon: TRIAGE[status].icon,
                checked: node.data('status') === status,
                onClick: () => this.setTriage(id, node.data('status') === status ? null : status),
            });
            window.openContextMenu(
                button,
                [triage('confirmed'), triage('important'), triage('false_positive')],
                'Assessment'
            );
        } else if (action === 'note') this.noteDialog(id);
        else if (action === 'edit') this.nodeDialog({ editing: id });
        else if (action === 'focus') this.focusOn(id);
        else if (action === 'hide') this.hideNodes([id]);
        else if (action === 'copy')
            window
                .copyTextToClipboard?.(node.data('value'))
                .then((ok) => ok && window.showTemporaryNotification?.('Copied'));
    },
};

const TRIAGE_ICONS = { confirmed: 'circle-check', important: 'star', false_positive: 'circle-xmark' };
