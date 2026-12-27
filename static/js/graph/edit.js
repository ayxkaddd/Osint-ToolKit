// Editing the graph: putting the saved view back, hiding and removing nodes (and
// the tray that brings them back), moving, adding nodes and links, the context
// menus, keys, and undo / redo. Methods of GraphView (view.js), kept here.
import { CARD_KINDS, FACT_KINDS, MANUAL_TYPES, OFF, cardColor, typeColor } from './style.js';
import { clip, typeName } from './view.js';

const esc = (value) => window.escapeHtml(value);
const attr = (value) => window.escapeAttr(value);
const REDUCED_MOTION = window.matchMedia('(prefers-reduced-motion: reduce)');
const motion = (ms) => (REDUCED_MOTION.matches ? 0 : ms);

// 32 hex characters (crypto.randomUUID needs https; the app is often opened over plain http)
export function newId(prefix) {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    return prefix + [...bytes].map((b) => b.toString(16).padStart(2, '0')).join('');
}

const isIdentifierType = (type) => type in (window.ENTITY_LABELS || {});
// an identifier type, and the value has its shape (a masked j***@mail.com or +4*****74 doesn't)
const fitsType = (type, value) => isIdentifierType(type) && !!window.pivotTypeFor(type, value);

// A record's field as a node of its own: the identifier the field name or the value says
// (masked ones too: drawn as that type, not looked up or added to the case), else a place,
// an organisation, a date, or a note
const SECRET_FIELD = /pass(word|wd|code)?|credential|secret|token|api.?key|cookie|session|hash|salt|\bpin\b|otp|cvv/i;
const MASKED_EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const MASKED_PHONE = /^\+?[\d*•x×#.\s()-]{6,}$/i;
function fieldType(label, value) {
    const name = String(label).toLowerCase();
    let type = window.pivotKeyType(label);
    if (type === 'email' && !value.includes('@')) type = null; // "Email verified: yes"
    if (type === 'phone' && !(MASKED_PHONE.test(value) && /\d/.test(value))) type = null;
    if (type && /\s/.test(value) && !['name', 'phone'].includes(type)) type = null;
    if (!type && MASKED_EMAIL.test(value)) type = 'email';
    else if (!type && value.startsWith('+') && MASKED_PHONE.test(value) && /\d/.test(value)) type = 'phone';
    else if (
        !type &&
        /^(names?|other names|names on commits|full ?name|real ?name)$/.test(name) &&
        window.pivotTypeFor('name', value)
    )
        type = 'name';
    else if (!type && /^https?:\/\/\S+$/i.test(value)) type = 'url';
    if (type) return type;
    if (/city|country|location|address|region|state|hometown|place|lives|based/.test(name)) return 'location';
    if (/company|organi[sz]ation|employer|works? at|school|university|college|team/.test(name)) return 'organisation';
    if (
        /created|joined|registered|since|last seen|last active|birth|date|updated|breached/.test(name) &&
        /\d/.test(value)
    )
        return 'event';
    return 'note';
}

// What a node id says about the node, for nodes that aren't drawn (folded or hidden)
function describeId(id, manualNodes) {
    if (id.startsWith('e:')) {
        const [type, ...rest] = id.slice(2).split(':');
        return { label: clip(rest.join(':')), color: typeColor(type), kind: typeName(type) };
    }
    if (id.startsWith('m:')) {
        const node = manualNodes.find((n) => n.id === id);
        return { label: clip(node?.label || 'Added node'), color: node?.color || typeColor(node?.type), kind: 'Yours' };
    }
    if (id.startsWith('g:')) return { label: clip(id.split(':').pop()), color: '#a78bfa', kind: 'Group' };
    if (id.startsWith('c:')) {
        // c:<kind>:<site>:<whose>
        const [kind, site, ...rest] = id.slice(2).split(':');
        return {
            label: clip([site, rest.join(':')].filter(Boolean).join(' · ')),
            color: cardColor(kind),
            kind: CARD_KINDS[kind]?.label || 'Record',
        };
    }
    if (id.startsWith('f:')) {
        const kind = id.split(':')[1];
        return { label: 'Shared', color: FACT_KINDS[kind]?.color || '#fbbf24', kind: FACT_KINDS[kind]?.label || kind };
    }
    return { label: 'Lookup', color: '#a78bfa', kind: 'Lookup' };
}

function nodeLabel(node) {
    return ['lookup', 'card'].includes(node.data('kind')) ? node.data('label').split('\n')[0] : node.data('label');
}

export const editing = {
    // -----------------------------------------------------------------------
    // The saved view, put back after the graph loads
    // -----------------------------------------------------------------------
    async restoreView() {
        const s = this.state.data;
        this.cy.add(s.manual_nodes.map((n) => ({ group: 'nodes', data: this.nodeData({ ...n, kind: 'manual' }) })));
        this.attachManualEdges();

        // folded: the deepest first, so each keeps what is folded inside it
        this.parentOf = this.fullTree().parentOf;
        const depth = (id) => {
            let d = 0;
            for (let at = id; this.parentOf.has(at); at = this.parentOf.get(at)) d++;
            return d;
        };
        for (const id of [...s.collapsed].sort((a, b) => depth(b) - depth(a))) {
            const node = this.cy.getElementById(id);
            if (node.length && node.data('open')) await this.fold(node, { quiet: true });
        }
        // opened: in waves, as what they are inside of opens; the pages of a wave are asked
        // for four at a time
        let pending = [...new Set(s.expanded)];
        const count = pending.length;
        let failed = 0;
        // what open() asks the server for (a stashed node comes back from the stash)
        const asks = (node) =>
            !this.stash.has(node.id()) &&
            (node.data('kind') === 'more' ||
                !['lookup', 'identifier', 'card', 'fact'].includes(node.data('kind')) ||
                node.data('hidden'));
        while (pending.length) {
            const ready = [];
            const later = [];
            for (const id of pending) {
                const node = this.cy.getElementById(id);
                if (!node.length) later.push(id);
                else if (node.data('kind') === 'more' || !(node.data('open') && node.outgoers('node').length))
                    ready.push(node);
            }
            if (!ready.length) break;
            for (let i = 0; i < ready.length; i += 4) {
                if (count > 8)
                    this.show(`Restoring the graph · ${count - later.length - ready.length + i} of ${count}`);
                const batch = ready.slice(i, i + 4);
                const pages = await Promise.all(
                    batch.map((node) =>
                        asks(node) ? this.api('graph/expand', { node: node.id() }).catch(() => false) : null
                    )
                );
                this.cy.startBatch();
                try {
                    for (const [j, node] of batch.entries()) {
                        if (node.removed()) continue;
                        if (pages[j] === false) {
                            failed++;
                            continue;
                        }
                        const options = { quiet: true, prefetched: pages[j] };
                        if (node.data('kind') === 'more') await this.loadMore(node, options);
                        else await this.open(node, options);
                    }
                } finally {
                    this.cy.endBatch();
                }
            }
            pending = later;
        }
        this.show('');
        if (failed)
            window.showTemporaryNotification?.(
                `${failed} of the opened branches could not be opened again. Reload the graph to try again.`,
                'error'
            );
        this.applyVisibility();
    },

    attachManualEdges() {
        const add = this.state.data.manual_edges
            .filter(
                (e) =>
                    !this.cy.getElementById(e.id).length &&
                    this.cy.getElementById(e.source).length &&
                    this.cy.getElementById(e.target).length
            )
            .map((e) => ({ group: 'edges', data: { ...e, kind: 'manual' } }));
        if (add.length) this.cy.add(add);
    },

    // -----------------------------------------------------------------------
    // Hidden and removed nodes (with what hangs only under them)
    // -----------------------------------------------------------------------
    applyVisibility() {
        if (!this.cy) return;
        const gone = [...this.state.data.hidden, ...this.state.data.removed];
        const { parentOf } = this.fullTree();
        this.cy.batch(() => {
            this.cy.elements('.is-hidden').removeClass('is-hidden');
            for (const id of gone) {
                const node = this.cy.getElementById(id);
                if (!node.length) continue;
                node.addClass('is-hidden');
                this.branch(node, parentOf).addClass('is-hidden');
            }
            this.cy.elements('.is-hidden:selected').unselect();
        });
        // filters and focus (find.js) hide in the same way
        this.applyFilters?.();
        this.applyFocus?.();
        if (this.panelNode && this.cy.getElementById(this.panelNode).is(OFF)) this.closePanel();
    },

    async hideNodes(ids, list = 'hidden', { record = true } = {}) {
        const s = this.state.data;
        ids = ids.filter((id) => !s.hidden.includes(id) && !s.removed.includes(id));
        if (!ids.length) return;
        const { parentOf } = this.fullTree();
        let going = this.cy.collection();
        ids.forEach((id) => {
            const node = this.cy.getElementById(id);
            if (node.length) going = going.union(node).union(this.branch(node, parentOf));
        });
        const duration = motion(180);
        if (duration && going.length)
            await Promise.all(
                going.map((n) =>
                    n
                        .animation({ style: { opacity: 0 } }, { duration })
                        .play()
                        .promise()
                )
            );
        going.removeStyle('opacity');
        this.state.change((state) => state[list].push(...ids));
        if (record)
            this.history.push({
                undo: () => this.showNodes(ids, { record: false }),
                redo: () => this.hideNodes(ids, list, { record: false }),
            });
        this.redrawChips(ids);
        this.applyVisibility();
        this.afterVisibilityChange();
        if (record && list === 'removed')
            window.showTemporaryNotification?.(
                ids.length > 1
                    ? `${ids.length} nodes taken off the graph (Ctrl+Z puts them back)`
                    : 'Taken off the graph (Ctrl+Z puts it back)'
            );
    },

    async showNodes(ids, { record = true } = {}) {
        const before = { hidden: [...this.state.data.hidden], removed: [...this.state.data.removed] };
        this.state.change((s) => {
            s.hidden = s.hidden.filter((x) => !ids.includes(x));
            s.removed = s.removed.filter((x) => !ids.includes(x));
        });
        if (record)
            this.history.push({
                undo: () => {
                    this.state.change((s) => Object.assign(s, before));
                    this.redrawChips(ids);
                    this.applyVisibility();
                    this.afterVisibilityChange();
                },
                redo: () => this.showNodes(ids, { record: false }),
            });
        this.redrawChips(ids);
        const wasHidden = this.cy.elements('.is-hidden');
        this.applyVisibility();
        const back = wasHidden.filter((n) => n.isNode() && !n.hasClass('is-hidden'));
        if (motion(1) && back.length) back.style({ opacity: 0 });
        await this.afterVisibilityChange();
        if (back.length)
            await Promise.all(
                back.map((n) =>
                    n
                        .animation({ style: { opacity: 1 } }, { duration: motion(220) })
                        .play()
                        .promise()
                )
            );
        back.removeStyle('opacity');
    },

    // Cards that hold one of ``ids``: with or without it now
    redrawChips(ids) {
        const gone = new Set(ids);
        this.cy.nodes('[kind = "card"]').forEach((n) => {
            if (n.data('holds')?.some((c) => gone.has(c.id))) this.setData(n, {});
        });
    },

    async afterVisibilityChange() {
        this.updateToolbar();
        this.updateStats();
        if (!this.tray.classList.contains('hidden')) this.renderTray();
        await this.relayout();
    },

    selectedOr(node) {
        const selected = this.cy.$('node:selected');
        return node && !selected.contains(node) ? node : selected.length ? selected : node || this.cy.collection();
    },

    // -----------------------------------------------------------------------
    // Toolbar and tray
    // -----------------------------------------------------------------------
    updateToolbar() {
        const s = this.state.data;
        const count = s.hidden.length + s.removed.length;
        // the count is in the "more" menu (moreMenu, chrome.js)
        const more = this.root.querySelector('[data-graph="moreMenu"]');
        more.title = count
            ? `More: add, link, tidy, ${count} hidden or removed… (M)`
            : 'More: add, link, tidy, hidden nodes… (M)';
        more.setAttribute('aria-label', more.title);
        this.root.querySelector('[data-graph="undo"]').disabled = !this.history.done.length;
        this.root.querySelector('[data-graph="redo"]').disabled = !this.history.undone.length;
        const web = this.layoutName() === 'web';
        const layoutButton = this.root.querySelector('[data-layout-button]');
        layoutButton.title = web
            ? 'Tree layout (left to right)'
            : 'Web layout: shared identifiers pull branches together';
        layoutButton.setAttribute('aria-label', layoutButton.title);
        layoutButton.classList.toggle('text-purple-300', web);
        this.root.querySelector('[data-filter-dot]').classList.toggle('hidden', !this.filtersActive());
        this.updateSnapButton();
    },

    toggleTray() {
        if (!this.tray.classList.contains('hidden')) {
            this.tray.classList.add('hidden');
            return;
        }
        if (this.summaryOpen()) this.showSummary(false);
        this.renderTray();
        this.tray.classList.remove('hidden');
    },

    renderTray() {
        const s = this.state.data;
        const row = (id) => {
            const node = this.cy.getElementById(id);
            const d = node.length
                ? {
                      label: nodeLabel(node),
                      color: node.data('color'),
                      kind: typeName(node.data('type')) || node.data('kind'),
                  }
                : describeId(id, s.manual_nodes);
            return `
                <div class="flex items-center gap-2 px-3 py-1.5 hover:bg-gray-800/60">
                    <span class="w-2.5 h-2.5 rounded-full shrink-0" style="background:${attr(d.color)}"></span>
                    <button type="button" data-tray-show="${attr(id)}" class="flex-1 min-w-0 text-left truncate text-gray-200 hover:text-white" title="Show it again">${esc(d.label)}</button>
                    <span class="text-[10px] text-gray-500 shrink-0">${esc(d.kind)}</span>
                </div>`;
        };
        const section = (title, ids, hint) =>
            ids.length
                ? `<div class="px-3 pt-3 pb-1 text-[11px] uppercase tracking-wider text-gray-500" title="${attr(hint)}">${esc(title)} · ${ids.length}</div>${ids.map(row).join('')}`
                : '';
        const empty = !s.hidden.length && !s.removed.length;
        this.tray.innerHTML = empty
            ? '<p class="px-4 py-3 text-gray-500">Nothing hidden. Select a node and press H to hide it, Delete to take it off the graph.</p>'
            : `${section('Hidden', s.hidden, 'Hidden from view (H)')}${section('Taken off the graph', s.removed, 'Removed from this graph only; the results stay in the case')}
               <div class="flex justify-end gap-2 px-3 py-2 mt-1 border-t border-gray-800">
                   <button type="button" data-tray-all class="text-xs text-purple-300 hover:text-white">Show all</button>
               </div>`;
    },

    onTrayClick(e) {
        const one = e.target.closest('[data-tray-show]');
        if (one) this.showNodes([one.dataset.trayShow]);
        else if (e.target.closest('[data-tray-all]'))
            this.showNodes([...this.state.data.hidden, ...this.state.data.removed]);
    },

    // -----------------------------------------------------------------------
    // Moving nodes
    // -----------------------------------------------------------------------
    dragStart(node) {
        const moving = this.cy.$('node:selected').contains(node) ? this.cy.$('node:selected') : node;
        this.dragging = moving.map((n) => ({
            id: n.id(),
            from: { ...n.position() },
            pinned: !!n.data('pinned'),
            saved: this.state.data.positions[n.id()] || null,
        }));
    },

    dragEnd() {
        const moved = (this.dragging || [])
            .map((d) => ({ ...d, to: { ...this.cy.getElementById(d.id).position() } }))
            .filter((d) => Math.abs(d.to.x - d.from.x) + Math.abs(d.to.y - d.from.y) > 1);
        this.dragging = null;
        if (!moved.length) return;
        const place = (items, which) => {
            this.state.change((s) => {
                s.pinned = s.pinned ?? Object.keys(s.positions);
                items.forEach((d) => {
                    const node = this.cy.getElementById(d.id);
                    const at = which === 'to' ? d.to : d.from;
                    const pin = which === 'to' || d.pinned;
                    if (node.length) {
                        node.position(at);
                        node.data('pinned', pin);
                    }
                    s.positions[d.id] = [Math.round(at.x), Math.round(at.y)];
                    s.pinned = s.pinned.filter((id) => id !== d.id);
                    if (pin) s.pinned.push(d.id);
                });
            });
        };
        place(moved, 'to');
        this.history.push({ undo: () => place(moved, 'from'), redo: () => place(moved, 'to') });
    },

    // -----------------------------------------------------------------------
    // Menus and keys
    // -----------------------------------------------------------------------
    pointAt(e) {
        const box = this.canvas.getBoundingClientRect();
        return { clientX: box.left + e.renderedPosition.x, clientY: box.top + e.renderedPosition.y };
    },

    elementMenu(ele, e) {
        this.hideTooltip();
        if (ele.isEdge()) {
            if (ele.data('kind') !== 'manual') return;
            const id = ele.id();
            window.openContextMenu(
                this.pointAt(e),
                [
                    { label: 'Edit the label…', icon: 'fa-pencil-alt', onClick: () => this.linkDialog(null, null, id) },
                    { label: 'Delete the link', icon: 'fa-trash', danger: true, onClick: () => this.deleteLink(id) },
                ],
                ele.data('label') || 'Your link'
            );
            return;
        }
        const node = ele;
        const kind = node.data('kind');
        if (kind === 'more') return;
        if (kind === 'pending') {
            if (node.data('status') === 'failed')
                window.openContextMenu(this.pointAt(e), [
                    { label: 'Dismiss', icon: 'fa-times', onClick: () => this.dismissPending(node) },
                ]);
            return;
        }
        const chip = this.chipAt(node, e.position);
        if (chip && !chip.more) return this.chipMenu(node, chip, this.pointAt(e));
        const targets = this.selectedOr(node);
        const many = targets.length > 1;
        const ids = targets.map((n) => n.id());
        const items = [];
        if (many) {
            items.push(
                ...(ids.length === 2
                    ? [
                          { label: 'Show the path between them', icon: 'fa-route', onClick: () => this.showPath() },
                          {
                              label: 'Link these two…',
                              icon: 'fa-link',
                              onClick: () => this.linkDialog(...this.selectionOrder(targets)),
                          },
                      ]
                    : []),
                { label: `Hide ${ids.length} nodes`, icon: 'fa-eye-slash', onClick: () => this.hideNodes(ids) },
                {
                    label: `Take ${ids.length} nodes off the graph`,
                    icon: 'fa-minus-circle',
                    onClick: () => this.hideNodes(ids, 'removed'),
                }
            );
            window.openContextMenu(this.pointAt(e), items, `${ids.length} selected`);
            return;
        }
        if (kind === 'identifier') items.push(...this.identifierItems(node), { divider: true });
        if (kind === 'card') {
            const link = node.data('url') && window.safeUrl(node.data('url'));
            items.push(
                { label: 'Everything it says', icon: 'fa-id-card', onClick: () => this.openPanel(node) },
                ...(link ? [{ label: 'Open the page', icon: 'fa-external-link-alt', href: link, newTab: true }] : []),
                { label: 'Focus on it', icon: 'fa-crosshairs', onClick: () => this.focusOn(node.id()) },
                { divider: true }
            );
        }
        if (['lookup', 'group', 'card', 'identifier'].includes(kind) && (node.data('hidden') || node.data('foldable')))
            items.push({
                label: node.data('open') && node.outgoers('node').length ? 'Fold' : 'Open',
                icon: 'fa-sitemap',
                onClick: () => this.toggle(node, { record: true }),
            });
        if (kind === 'manual') {
            items.push({
                label: 'Edit…',
                icon: 'fa-pencil-alt',
                onClick: () => this.nodeDialog({ editing: node.id() }),
            });
            if (this.canAddToCase(node.id()))
                items.push({
                    label: 'Add to the investigation…',
                    icon: 'fa-plus-circle',
                    onClick: () => this.nodeDialog({ editing: node.id(), addToCase: true }),
                });
        }
        items.push(
            { label: 'Link to…', icon: 'fa-link', onClick: () => this.startLink(node) },
            { divider: true },
            {
                label: many ? `Hide ${ids.length} nodes` : 'Hide',
                icon: 'fa-eye-slash',
                onClick: () => this.hideNodes(ids),
            },
            {
                label: many ? `Take ${ids.length} nodes off the graph` : 'Take off the graph',
                icon: 'fa-minus-circle',
                onClick: () => this.hideNodes(ids, 'removed'),
            }
        );
        if (kind === 'manual')
            items.push({
                label: 'Delete',
                icon: 'fa-trash',
                danger: true,
                onClick: () => this.deleteManualNode(node.id()),
            });
        if (node.data('by_hand'))
            items.push({
                label: 'Delete it from the investigation…',
                icon: 'fa-trash',
                danger: true,
                onClick: () => this.deleteResults(node),
            });
        if (kind === 'lookup' && !many) {
            const runs = node.data('runs') || [];
            // only whole results can be deleted (a follow-up goes with the result it is in)
            if (runs.length && runs.every((r) => !r.child_id))
                items.push(
                    { divider: true },
                    {
                        label: runs.length > 1 ? `Delete the ${runs.length} results too…` : 'Delete the result too…',
                        icon: 'fa-trash',
                        danger: true,
                        onClick: () => this.deleteResults(node),
                    }
                );
        }
        window.openContextMenu(this.pointAt(e), items, many ? `${ids.length} selected` : nodeLabel(node));
    },

    canvasMenu(e) {
        this.hideTooltip();
        const at = { ...e.position };
        const s = this.state.data;
        const gone = s.hidden.length + s.removed.length;
        window.openContextMenu(this.pointAt(e), [
            { label: 'Add here… (T)', icon: 'fa-plus', onClick: () => setTimeout(() => this.openAdd({ at })) },
            ...(gone
                ? [{ label: `Hidden and removed (${gone})`, icon: 'fa-eye', onClick: () => this.toggleTray() }]
                : []),
            { label: 'Fit to screen', icon: 'fa-expand', onClick: () => this.fit() },
        ]);
    },

    // The graph's keys, wherever the focus is while the graph is on screen: not while typing,
    // or while a dialog or a menu is open (they have their own keys)
    keysLive(e) {
        if (
            this.restoring ||
            !this.cy ||
            !this.root.isConnected ||
            this.root.closest('.hidden') ||
            !this.root.offsetParent
        )
            return false;
        const target = e.target instanceof Element ? e.target : null;
        if (target?.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"])')) return false;
        return !document.querySelector(
            '#graphDialog, #contextMenu, #pivotMenu, .modal:not(.hidden), [aria-modal="true"]:not(.hidden)'
        );
    },

    onKey(e) {
        if (!this.keysLive(e)) return;
        const mod = e.ctrlKey || e.metaKey;
        const key = e.key.toLowerCase();
        // the toolbar's other actions (Firefox keeps Ctrl+Shift+K for its console: M there)
        if ((key === 'm' && !mod && !e.altKey) || (mod && e.shiftKey && key === 'k')) {
            e.preventDefault();
            e.stopPropagation();
            this.moreMenu(this.root.querySelector('[data-graph="moreMenu"]'));
            return;
        }
        const selected = this.cy?.$('node:selected') || [];
        let handled = true;
        // Space: held and dragged it moves the graph, pressed it opens or folds (onKeyUp)
        if (e.key === ' ' && !mod && !e.altKey) {
            e.preventDefault();
            e.stopPropagation();
            if (!e.repeat && !this.spaceHeld) this.spaceHeld = { panned: false };
            this.canvas.style.cursor = 'grab';
            return;
        }
        // the graph's keys aren't the page's too (/ also goes to the lookup box in the header)
        if (key !== 'escape' && this.onFindKey(e)) {
            e.preventDefault();
            e.stopPropagation();
            return;
        }
        if (mod && key === 'z' && !e.shiftKey) this.undo();
        else if (mod && ((key === 'z' && e.shiftKey) || key === 'y')) this.redo();
        else if (mod || e.altKey) handled = false;
        else if (key === 'h' && selected.length) this.hideNodes(selected.map((n) => n.id()));
        else if ((key === 'delete' || key === 'backspace') && selected.length)
            this.hideNodes(
                selected.map((n) => n.id()),
                'removed'
            );
        else if (key === 't') this.openAdd();
        // the next step from the selected node (Tab on a button or a field moves on, as ever)
        else if (
            key === 'tab' &&
            !e.shiftKey &&
            selected.length === 1 &&
            selected.data('kind') !== 'more' &&
            !e.target.closest?.('button, a, input, select, textarea')
        )
            this.openStep(selected);
        else if (key === 'n') this.nodeDialog({});
        else if (key === 'w') this.toggleSummary();
        // leads (leads.js): the next one, a dead end, look it up (Enter on a button presses it)
        else if (key === 'g') this.nextLead();
        else if (key === 'd' && selected.length === 1) this.toggleDeadEnd(selected);
        else if (key === 'enter' && selected.length === 1 && !e.target.closest?.('button, a')) this.lookUp(selected);
        else if (key === 'l') {
            if (selected.length === 2) this.linkDialog(...this.selectionOrder(selected));
            else this.startLink(selected.length === 1 ? selected : null);
        } else if (key === 'escape') {
            if (!this.cancelLink() && !this.leaveSomething()) {
                if (!this.tray.classList.contains('hidden')) this.tray.classList.add('hidden');
                else if (!this.filterPanel.classList.contains('hidden')) this.filterPanel.classList.add('hidden');
                else if (this.summaryOpen()) this.toggleSummary(false);
                else if (this.panelNode) this.closePanel();
                else this.cy?.$(':selected').unselect();
            }
        } else if (key === '0') this.fit();
        else if (key === '+' || key === '=') this.zoomIn();
        else if (key === '-') this.zoomOut();
        else handled = false;
        if (handled) {
            e.preventDefault();
            e.stopPropagation();
        }
    },

    onKeyUp(e) {
        if (e.key !== ' ' || !this.spaceHeld) return;
        const held = this.spaceHeld;
        this.spaceHeld = null;
        this.canvas.style.cursor = this.spacePan ? 'grabbing' : '';
        e.preventDefault();
        e.stopPropagation();
        if (!held.panned && this.keysLive(e)) this.toggleSelected();
    },

    // The selected node opened or folded (Space)
    toggleSelected() {
        const node = this.cy.$('node:selected');
        if (node.length !== 1) return;
        if (node.data('kind') === 'more') this.loadMore(node, { record: true });
        else if (['identifier', 'card', 'lookup', 'group'].includes(node.data('kind')))
            this.toggle(node, { record: true });
    },

    // Space + drag moves the graph, whatever is under the pointer (a node isn't dragged)
    watchSpacePan() {
        const stop = (e) => {
            e.preventDefault();
            e.stopPropagation();
        };
        this.root.addEventListener(
            'mousedown',
            (e) => {
                if (!this.spaceHeld || e.button !== 0 || !e.target.closest('.graph-canvas')) return;
                stop(e);
                this.spacePan = { x: e.clientX, y: e.clientY };
                this.canvas.style.cursor = 'grabbing';
            },
            true
        );
        window.addEventListener(
            'mousemove',
            (e) => {
                if (!this.spacePan) return;
                stop(e);
                const dx = e.clientX - this.spacePan.x;
                const dy = e.clientY - this.spacePan.y;
                this.spacePan = { x: e.clientX, y: e.clientY };
                if (!dx && !dy) return;
                if (this.spaceHeld) this.spaceHeld.panned = true;
                this.stopZoom();
                this.moved = true;
                this.cy.panBy({ x: dx, y: dy });
            },
            true
        );
        window.addEventListener(
            'mouseup',
            (e) => {
                if (!this.spacePan) return;
                stop(e);
                this.spacePan = null;
                this.canvas.style.cursor = this.spaceHeld ? 'grab' : '';
            },
            true
        );
        // the window lost the keys (another window took them): no Space held any more
        window.addEventListener('blur', () => {
            this.spaceHeld = null;
            this.spacePan = null;
            if (this.canvas) this.canvas.style.cursor = '';
        });
    },

    async undo() {
        if (!(await this.history.undo())) return;
        this.applyVisibility();
        await this.afterVisibilityChange();
    },

    async redo() {
        if (!(await this.history.redo())) return;
        this.applyVisibility();
        await this.afterVisibilityChange();
    },

    // -----------------------------------------------------------------------
    // Links drawn by the analyst
    // -----------------------------------------------------------------------
    startLink(from = null) {
        this.cancelLink();
        this.linking = { from: from?.length ? from.id() : null };
        if (from?.length) from.addClass('link-from');
        this.modeBar.textContent = from?.length
            ? 'Click the node to link it to · Esc to cancel'
            : 'Click the first node of the link · Esc to cancel';
        this.modeBar.classList.remove('hidden');
        this.root.focus({ preventScroll: true });
    },

    finishLink(node) {
        if (node.data('kind') === 'more') return;
        if (!this.linking.from) return this.startLink(node);
        const from = this.linking.from;
        this.cancelLink();
        if (from !== node.id()) this.linkDialog(from, node.id());
    },

    cancelLink() {
        if (!this.linking) return false;
        this.cy.$('.link-from').removeClass('link-from');
        this.modeBar.classList.add('hidden');
        this.linking = null;
        return true;
    },

    // A link to what nothing found (a starting point, a node of the analyst's own) makes it a
    // step from where the link comes from: it takes its place in the tree
    addLink(edge, { record = true } = {}) {
        const target = this.cy.getElementById(edge.target);
        const loose = target.data('root') || target.data('kind') === 'manual';
        const place = loose && this.pinnedIds().includes(edge.target) ? this.state.data.positions[edge.target] : null;
        const pin = (on) => {
            this.state.change((s) => {
                s.pinned = (s.pinned ?? Object.keys(s.positions)).filter((id) => id !== edge.target);
                if (on) {
                    s.pinned.push(edge.target);
                    s.positions[edge.target] = place;
                } else delete s.positions[edge.target];
            });
            this.cy.getElementById(edge.target).data('pinned', on);
        };
        if (place) pin(false);
        this.state.change((s) => s.manual_edges.push(edge));
        this.attachManualEdges();
        this.relayout({ anchor: edge.source });
        if (record)
            this.history.push({
                undo: () => {
                    if (place) pin(true);
                    this.deleteLink(edge.id, { record: false });
                },
                redo: () => this.addLink(edge, { record: false }),
            });
    },

    deleteLink(id, { record = true } = {}) {
        const edge = this.state.data.manual_edges.find((e) => e.id === id);
        if (!edge) return;
        this.state.change((s) => {
            s.manual_edges = s.manual_edges.filter((e) => e.id !== id);
        });
        this.cy.getElementById(id).remove();
        this.relayout({ anchor: edge.source });
        if (record)
            this.history.push({
                undo: () => this.addLink(edge, { record: false }),
                redo: () => this.deleteLink(id, { record: false }),
            });
    },

    setLinkLabel(id, label, { record = true } = {}) {
        const edge = this.state.data.manual_edges.find((e) => e.id === id);
        if (!edge) return;
        const before = edge.label || '';
        this.state.change(() => {
            edge.label = label;
        });
        this.cy.getElementById(id).data('label', label);
        if (record)
            this.history.push({
                undo: () => this.setLinkLabel(id, before, { record: false }),
                redo: () => this.setLinkLabel(id, label, { record: false }),
            });
    },

    // -----------------------------------------------------------------------
    // Nodes added by the analyst
    // -----------------------------------------------------------------------
    // One to the right of ``from``, linked to it: the next step of the trail (Tab)
    addStep(node, from) {
        if (!this.cy.getElementById(from).length) throw new Error('That node is no longer on the graph');
        const edge = { id: newId('l:'), source: from, target: node.id, label: '' };
        const apply = () => {
            this.state.change((s) => {
                s.manual_nodes.push(node);
                s.manual_edges.push(edge);
            });
            this.cy.add({ group: 'nodes', data: this.nodeData({ ...node, kind: 'manual' }) });
            this.attachManualEdges();
            this.show('');
            this.updateStats();
            this.cy.$(':selected').unselect();
            this.cy.getElementById(node.id).select();
            return this.relayout({ anchor: from, grown: new Set([node.id]) });
        };
        const undo = () => {
            this.deleteManualNode(node.id, { record: false });
            return this.relayout({ anchor: from });
        };
        this.history.push({ undo, redo: apply });
        return apply();
    },

    addManualNode(node, at, { record = true } = {}) {
        this.state.change((s) => {
            s.manual_nodes.push(node);
            // it stays where it was put
            s.pinned = [...(s.pinned ?? Object.keys(s.positions)).filter((id) => id !== node.id), node.id];
            s.positions[node.id] = [Math.round(at.x), Math.round(at.y)];
        });
        const added = this.cy.add({
            group: 'nodes',
            data: this.nodeData({ ...node, kind: 'manual' }),
            position: { ...at },
        });
        added.data('pinned', true);
        this.attachManualEdges();
        this.show('');
        if (record)
            this.history.push({
                undo: () => this.deleteManualNode(node.id, { record: false }),
                redo: () => this.addManualNode(node, at, { record: false }),
            });
        if (motion(1)) {
            added.style({ opacity: 0, width: 4, height: 4 });
            added
                .animation(
                    { style: { opacity: 1, width: added.data('w'), height: added.data('h') } },
                    { duration: motion(380), easing: 'cubic-bezier(0.34, 1.4, 0.64, 1)' }
                )
                .play()
                .promise()
                .then(() => added.removeStyle('opacity width height'));
        }
        this.updateStats();
    },

    updateManualNode(id, values, { record = true } = {}) {
        const index = this.state.data.manual_nodes.findIndex((n) => n.id === id);
        if (index < 0) return;
        const before = this.state.data.manual_nodes[index];
        const after = { ...before, ...values, id };
        this.state.change((s) => {
            s.manual_nodes[index] = after;
        });
        const node = this.cy.getElementById(id);
        if (node.length) {
            const { order } = node.data();
            node.data({ picture: null, ...this.nodeData({ ...after, kind: 'manual' }), order, pinned: true });
        }
        if (this.panelNode === id) this.openPanel(node);
        if (record)
            this.history.push({
                undo: () => this.updateManualNode(id, before, { record: false }),
                redo: () => this.updateManualNode(id, after, { record: false }),
            });
    },

    // -----------------------------------------------------------------------
    // A record's fields as nodes (the panel's "Add fields to the graph")
    // -----------------------------------------------------------------------
    // The record's facts that can be added: each with the type it would get, and why not
    // when it can't (already added from here, or already on the graph as an identifier)
    fieldChoices(card, details = {}) {
        const { manual_nodes, manual_edges } = this.state.data;
        const byId = new Map(manual_nodes.map((n) => [n.id, n]));
        const norm = (value) => String(value).trim().toLowerCase();
        const added = new Set(
            manual_edges
                .filter((e) => e.source === card.id && byId.has(e.target))
                .map((e) => `${norm(e.label)}\n${norm(byId.get(e.target).note || byId.get(e.target).label)}`)
        );
        const drawn = new Set(
            [...(details.exposed || []), ...(details.identifiers || [])].flatMap((x) =>
                [x.value, x.display].filter(Boolean).map(norm)
            )
        );
        const seen = new Set();
        const choices = [];
        for (const [field, raw] of card.facts || []) {
            const label = String(field ?? '').trim();
            const value = String(raw ?? '').trim();
            const key = `${norm(label)}\n${norm(value)}`;
            if (!label || !value || value.length > 5000 || SECRET_FIELD.test(label) || seen.has(key)) continue;
            seen.add(key);
            const type = fieldType(label, value);
            choices.push({
                label,
                value,
                type,
                masked: isIdentifierType(type) && !fitsType(type, value),
                why: added.has(key) ? 'Already added' : drawn.has(norm(value)) ? 'On the graph' : '',
            });
        }
        return choices;
    },

    // one of the analyst's nodes that is a whole identifier (not masked)
    canAddToCase(id) {
        const node = this.state.data.manual_nodes.find((n) => n.id === id);
        return !!node && fitsType(node.type, node.label);
    },

    addFieldsDialog(card, details) {
        const choices = this.fieldChoices(card, details);
        const options = (chosen) =>
            `<optgroup label="Identifier">${Object.entries(window.ENTITY_LABELS || {})
                .map(([v, l]) => `<option value="${attr(v)}" ${v === chosen ? 'selected' : ''}>${esc(l)}</option>`)
                .join('')}</optgroup><optgroup label="Your own">${Object.entries(MANUAL_TYPES)
                .filter(([v]) => v !== 'image')
                .map(
                    ([v, t]) => `<option value="${attr(v)}" ${v === chosen ? 'selected' : ''}>${esc(t.label)}</option>`
                )
                .join('')}</optgroup>`;
        const rows = choices
            .map(
                (c, i) => `
            <div class="flex items-start gap-3 py-2 border-b border-gray-800 last:border-0">
                <input type="checkbox" name="pick" value="${i}" class="pick-box mt-1" aria-label="Add ${attr(c.label)}" ${c.why ? 'disabled' : ''}>
                <div class="min-w-0 flex-1 ${c.why ? 'opacity-50' : ''}">
                    <div class="text-xs text-gray-500">${esc(c.label)}${c.why ? ` · ${esc(c.why)}` : ''}${c.masked ? ' <span class="tag">masked</span>' : ''}</div>
                    <div class="text-sm text-gray-200 break-all">${esc(c.value)}</div>
                </div>
                <select name="type${i}" aria-label="Add it as" class="field field-sm w-36 shrink-0" ${c.why ? 'disabled' : ''}>${options(c.type)}</select>
            </div>`
            )
            .join('');
        const form = this.dialog(
            'Add fields to the graph',
            `<p class="text-sm text-gray-400">Each one becomes a node linked to this record, as the type next to it. The saved result doesn't change.</p>
            <div class="max-h-[55vh] overflow-y-auto custom-scrollbar pr-1">${rows}</div>`,
            (f) =>
                this.addFieldNodes(
                    card.id,
                    [...f.querySelectorAll('[name="pick"]:checked')].map((box) => ({
                        ...choices[box.value],
                        type: f.elements[`type${box.value}`].value,
                    }))
                ),
            { submit: 'Add' }
        );
        const submit = form.querySelector('[type="submit"]');
        const count = () => {
            const n = form.querySelectorAll('[name="pick"]:checked').length;
            submit.disabled = !n;
            submit.textContent = n ? `Add ${n}` : 'Add';
        };
        // choosing a type ticks the field
        form.addEventListener('change', (e) => {
            const select = e.target.closest('select');
            if (select) select.parentElement.querySelector('[name="pick"]').checked = true;
            count();
        });
        count();
    },

    // One node per field, linked from the record by the field's name; one step of undo
    addFieldNodes(source, fields) {
        const s = this.state.data;
        if (!fields.length) throw new Error('Tick the fields to add');
        if (!this.cy.getElementById(source).length) throw new Error('The record is no longer on the graph');
        if (s.manual_nodes.length + fields.length > 1000 || s.manual_edges.length + fields.length > 2000)
            throw new Error('A graph holds up to 1,000 nodes and 2,000 links of your own');
        const nodes = fields.map(({ type, value }) => ({
            id: newId('m:'),
            type,
            label: value.length <= 200 ? value : [...value].slice(0, 199).join('') + '…',
            note: value.length > 200 ? value : '',
        }));
        const edges = fields.map(({ label }, i) => ({
            id: newId('l:'),
            source,
            target: nodes[i].id,
            label: label.slice(0, 200),
        }));
        const apply = () => {
            this.state.change((state) => {
                state.manual_nodes.push(...nodes);
                state.manual_edges.push(...edges);
            });
            this.cy.batch(() => {
                this.cy.add(nodes.map((n) => ({ group: 'nodes', data: this.nodeData({ ...n, kind: 'manual' }) })));
                this.attachManualEdges();
            });
            this.updateStats();
            return this.relayout({ anchor: source, grown: new Set(nodes.map((n) => n.id)) });
        };
        const undo = () => {
            for (const node of nodes) this.deleteManualNode(node.id, { record: false });
            return this.relayout({ anchor: source });
        };
        this.history.push({ undo, redo: apply });
        return apply();
    },

    deleteManualNode(id, { record = true } = {}) {
        const s = this.state.data;
        const node = s.manual_nodes.find((n) => n.id === id);
        if (!node) return;
        const edges = s.manual_edges.filter((e) => e.source === id || e.target === id);
        const at = s.positions[id] || [0, 0];
        this.state.change((state) => {
            state.manual_nodes = state.manual_nodes.filter((n) => n.id !== id);
            state.manual_edges = state.manual_edges.filter((e) => !edges.includes(e));
            state.hidden = state.hidden.filter((x) => x !== id);
            state.removed = state.removed.filter((x) => x !== id);
            delete state.positions[id];
        });
        this.cy.getElementById(id).remove();
        if (this.panelNode === id) this.closePanel();
        this.updateStats();
        if (record)
            this.history.push({
                undo: () => {
                    this.addManualNode(node, { x: at[0], y: at[1] }, { record: false });
                    edges.forEach((e) => this.addLink(e, { record: false }));
                },
                redo: () => this.deleteManualNode(id, { record: false }),
            });
    },

    // The lookup's results go too (they can't be brought back): the app's own delete
    async deleteResults(node) {
        const runs = node.data('runs') || (node.data('result_ids') || []).map((id) => ({ result_id: id }));
        const ok = await window.appConfirm(
            `${node.data('by_hand') ? 'What you added is' : runs.length > 1 ? `All ${runs.length} runs of this lookup are` : 'This result is'} deleted from the investigation, with what only ${runs.length > 1 ? 'they' : 'it'} found. This can't be undone.`,
            { title: 'Delete the result?', confirmLabel: 'Delete', danger: true }
        );
        if (!ok) return;
        for (const run of runs) {
            const response = await fetch(
                `/api/investigations/${encodeURIComponent(this.investigationId)}/results/${encodeURIComponent(run.result_id)}`,
                { method: 'DELETE' }
            );
            if (!response.ok && response.status !== 404) {
                window.showTemporaryNotification?.(`Could not delete it (HTTP ${response.status})`, 'error');
                break;
            }
        }
        document.dispatchEvent(
            new CustomEvent('investigation:updated', { detail: { investigationId: this.investigationId } })
        );
        await this.state.flush();
        await this.load();
    },

    // -----------------------------------------------------------------------
    // Dialogs: a node (new or the analyst's own), a link's label
    // -----------------------------------------------------------------------
    // submit: the button's label; onSubmit null: no button (Close only)
    dialog(title, body, onSubmit, { submit = 'Save' } = {}) {
        document.getElementById('graphDialog')?.remove();
        const before = document.activeElement;
        const overlay = document.createElement('div');
        overlay.id = 'graphDialog';
        overlay.className = 'modal fixed inset-0 bg-black/70 flex items-center justify-center z-[85] p-4';
        overlay.setAttribute('role', 'dialog');
        overlay.setAttribute('aria-modal', 'true');
        overlay.innerHTML = `
            <form class="modal-panel bg-gray-900 rounded-lg p-6 max-w-lg w-full border border-gray-800 max-h-[92vh] overflow-y-auto custom-scrollbar space-y-4">
                <div class="flex justify-between items-center">
                    <h2 class="text-lg font-bold text-white">${esc(title)}</h2>
                    <button type="button" data-dialog-close class="text-gray-400 hover:text-white" aria-label="Close"><i class="fas fa-times"></i></button>
                </div>
                ${body}
                <p data-dialog-error class="hidden text-sm text-red-400"></p>
                <div class="flex justify-end gap-3 pt-3 border-t border-gray-800">
                    <button type="button" data-dialog-close class="px-4 py-2 bg-gray-800 hover:bg-gray-700 text-gray-300 rounded-lg">${onSubmit ? 'Cancel' : 'Close'}</button>
                    ${onSubmit ? `<button type="submit" class="px-5 py-2 bg-purple-600 hover:bg-purple-500 disabled:opacity-50 text-white font-medium rounded-lg">${esc(submit)}</button>` : ''}
                </div>
            </form>`;
        const close = () => {
            overlay.remove();
            (before || this.root).focus?.({ preventScroll: true });
        };
        const form = overlay.querySelector('form');
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay || e.target.closest('[data-dialog-close]')) close();
        });
        overlay.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                e.stopPropagation();
                close();
            }
        });
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            if (!onSubmit) return;
            const error = form.querySelector('[data-dialog-error]');
            const submit = form.querySelector('[type="submit"]');
            submit.disabled = true;
            error.classList.add('hidden');
            try {
                await onSubmit(form);
                close();
            } catch (problem) {
                error.textContent = problem.message;
                error.classList.remove('hidden');
            } finally {
                submit.disabled = false;
            }
        });
        document.body.appendChild(overlay);
        requestAnimationFrame(() => overlay.classList.add('modal-open'));
        // the first field, or the button (Esc closes it either way)
        (
            form.querySelector('input:not([type="hidden"]), select, textarea') || form.querySelector('[type="submit"]')
        )?.focus();
        return form;
    },

    linkDialog(source, target, editing = null) {
        const edge = editing ? this.state.data.manual_edges.find((e) => e.id === editing) : null;
        const name = (id) => {
            const node = this.cy.getElementById(id);
            return node.length ? nodeLabel(node) : id;
        };
        const field =
            'w-full bg-gray-950 border border-gray-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-purple-500';
        this.dialog(
            edge ? 'Edit the link' : 'Link two nodes',
            `${edge ? '' : `<p class="text-sm text-gray-400 break-all">${esc(name(source))} → ${esc(name(target))}</p>`}
             <div>
                <label for="graphLinkLabel" class="block text-sm text-gray-300 mb-1">Label <span class="text-gray-500">(optional)</span></label>
                <input id="graphLinkLabel" name="label" maxlength="200" value="${attr(edge?.label || '')}" placeholder="same person, owns, logged in from…" class="${field}">
             </div>`,
            async (form) => {
                const label = form.elements.label.value.trim();
                if (edge) this.setLinkLabel(edge.id, label);
                else this.addLink({ id: newId('l:'), source, target, label });
            }
        );
    },

    // nodeDialog({}) adds a node at the middle of the screen; {at} adds it there;
    // type, label: filled in; {editing: id} edits the analyst's node; addToCase: ticked from the start
    nodeDialog({ at = null, editing = null, addToCase = false, type = null, label = '', from = null } = {}) {
        const current = editing ? this.state.data.manual_nodes.find((n) => n.id === editing) : null;
        const field =
            'w-full bg-gray-950 border border-gray-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-purple-500';
        const option = (value, label) =>
            `<option value="${attr(value)}" ${(current?.type || type || 'person') === value ? 'selected' : ''}>${esc(label)}</option>`;
        const ownTypes = Object.entries(MANUAL_TYPES)
            .map(([value, t]) => option(value, t.label))
            .join('');
        const identifierTypes = Object.entries(window.ENTITY_LABELS || {})
            .map(([value, label]) => option(value, label))
            .join('');
        const form = this.dialog(
            current ? 'Edit your node' : 'Add a node',
            `<div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                    <label for="graphNodeType" class="block text-sm text-gray-300 mb-1">Type</label>
                    <select id="graphNodeType" name="type" class="${field}">
                        <optgroup label="Your own">${ownTypes}</optgroup>
                        <optgroup label="Identifier">${identifierTypes}</optgroup>
                    </select>
                </div>
                <div>
                    <label for="graphNodeColor" class="block text-sm text-gray-300 mb-1">Colour</label>
                    <input id="graphNodeColor" name="color" type="color" value="${attr(current?.color || typeColor(current?.type || type || 'person'))}" class="h-[42px] w-full bg-gray-950 border border-gray-700 rounded-lg px-1">
                </div>
                <div class="sm:col-span-2">
                    <label for="graphNodeLabel" class="block text-sm text-gray-300 mb-1">Label</label>
                    <input id="graphNodeLabel" name="label" required maxlength="200" value="${attr(current?.label || label.slice(0, 200))}" placeholder="A name, an address, the value of an identifier" class="${field}">
                </div>
                <div class="sm:col-span-2">
                    <label for="graphNodeNote" class="block text-sm text-gray-300 mb-1">Note <span class="text-gray-500">(optional)</span></label>
                    <textarea id="graphNodeNote" name="note" rows="3" maxlength="5000" class="${field} text-sm">${esc(current?.note || '')}</textarea>
                </div>
                <div class="sm:col-span-2">
                    <label for="graphNodeUrl" class="block text-sm text-gray-300 mb-1">Link <span class="text-gray-500">(optional)</span></label>
                    <input id="graphNodeUrl" name="url" type="url" maxlength="2000" value="${attr(current?.url || '')}" placeholder="https://…" class="${field}">
                </div>
                <div class="sm:col-span-2">
                    <label for="graphNodeImage" class="block text-sm text-gray-300 mb-1">Picture <span class="text-gray-500">(optional)</span></label>
                    <input id="graphNodeImage" name="image" type="file" accept="image/*" class="w-full text-sm text-gray-400 file:mr-2 file:py-2 file:px-3 file:rounded-lg file:border-0 file:bg-gray-700 file:text-white">
                    ${current?.image ? '<label class="flex items-center gap-2 text-xs text-gray-400 mt-2"><input type="checkbox" name="dropImage" class="pick-box"> Remove the current picture</label>' : ''}
                </div>
                <label data-add-to-case class="sm:col-span-2 hidden items-start gap-2 text-sm text-gray-300">
                    <input type="checkbox" name="addToCase" class="pick-box mt-0.5" ${addToCase ? 'checked' : ''}>
                    <span>Add to the investigation<span class="block text-xs text-gray-500">It becomes a real identifier, saved as something added by hand: the pivot menu and the rest of the app know it.</span></span>
                </label>
            </div>`,
            async (f) => {
                const type = f.elements.type.value;
                const label = f.elements.label.value.trim();
                const url = f.elements.url.value.trim();
                if (!label) throw new Error('Give it a label');
                if (url && !/^https?:\/\/\S+$/i.test(url))
                    throw new Error('The link must start with http:// or https://');
                const values = {
                    type,
                    label,
                    note: f.elements.note.value.trim(),
                    url: url || null,
                    color: f.elements.color.value || null,
                    image: f.elements.dropImage?.checked ? null : current?.image || null,
                };
                const file = f.elements.image.files[0];
                if (file) values.image = await this.uploadPicture(file);
                const place = current
                    ? this.cy.getElementById(current.id).position()
                    : this.snapToGrid(at || this.freeSpot(this.modelCenter()));
                if (isIdentifierType(type) && f.elements.addToCase.checked)
                    return this.addToInvestigation(values, place, current?.id);
                if (current) this.updateManualNode(current.id, values);
                else if (from) await this.addStep({ id: newId('m:'), ...values }, from);
                else this.addManualNode({ id: newId('m:'), ...values }, place);
            }
        );
        // the colour follows the type until the analyst picks one
        let colorTouched = !!current?.color;
        const caseBox = form.querySelector('[data-add-to-case]');
        const syncType = () => {
            const type = form.elements.type.value;
            caseBox.classList.toggle('hidden', !isIdentifierType(type));
            caseBox.classList.toggle('flex', isIdentifierType(type));
            if (!colorTouched) form.elements.color.value = typeColor(type);
        };
        form.elements.color.addEventListener('input', () => (colorTouched = true));
        form.elements.type.addEventListener('change', syncType);
        syncType();
        if (current && addToCase) form.elements.label.focus();
    },

    modelCenter() {
        const pan = this.cy.pan();
        const zoom = this.cy.zoom();
        return { x: (this.canvas.clientWidth / 2 - pan.x) / zoom, y: (this.canvas.clientHeight / 2 - pan.y) / zoom };
    },

    // Two selected nodes in the order they were clicked (the link goes from the first)
    selectionOrder(nodes) {
        const ids = nodes.map((n) => n.id());
        const clicked = (this.selectedAt || []).filter((id) => ids.includes(id));
        return [...clicked, ...ids.filter((id) => !clicked.includes(id))].slice(0, 2);
    },

    async uploadPicture(file) {
        const body = new FormData();
        body.append('image', file);
        const response = await fetch(`/api/investigations/${encodeURIComponent(this.investigationId)}/note-images`, {
            method: 'POST',
            body,
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `The picture was not saved (HTTP ${response.status})`);
        return data.url.split('/').pop();
    },

    // A node that is an identifier, added to the case for real: saved as something added
    // by hand (the app's own "Add manually"), then drawn as that identifier where the
    // node was, with its links. Not undone with Ctrl+Z: it is a result now.
    async addToInvestigation(values, place, replacing = null) {
        const base = `/api/investigations/${encodeURIComponent(this.investigationId)}`;
        const body = new FormData();
        body.append('title', `${typeName(values.type)} added in the graph`);
        body.append('identifiers', values.label);
        body.append('type', values.type);
        if (values.note) body.append('text', values.note);
        if (values.url) body.append('url', values.url);
        const response = await fetch(`${base}/manual`, { method: 'POST', body });
        const saved = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(saved.detail || `It was not added (HTTP ${response.status})`);
        const found = await fetch(`${base}/results/${encodeURIComponent(saved.result_id)}/entities`).then((r) =>
            r.ok ? r.json() : { entities: [] }
        );
        const entities = found.entities || [];
        const entity = entities.find((e) => e.type === values.type) || entities[0];
        if (!entity) {
            // saved as text only: keep the node as it was, say why
            throw new Error(
                `"${values.label}" was saved, but not recognised as ${typeName(values.type).toLowerCase()}.`
            );
        }
        const id = `e:${entity.key}`;
        this.state.change((s) => {
            s.pinned = [...(s.pinned ?? Object.keys(s.positions)).filter((x) => x !== id && x !== replacing), id];
            s.positions[id] = [Math.round(place.x), Math.round(place.y)];
            // a node of its own, whatever record holds it too
            if (!s.pulled.includes(id)) s.pulled.push(id);
            if (replacing) {
                s.manual_nodes = s.manual_nodes.filter((n) => n.id !== replacing);
                s.manual_edges = s.manual_edges.map((e) => ({
                    ...e,
                    source: e.source === replacing ? id : e.source,
                    target: e.target === replacing ? id : e.target,
                }));
                s.hidden = s.hidden.filter((x) => x !== replacing);
                s.removed = s.removed.filter((x) => x !== replacing);
                delete s.positions[replacing];
            }
        });
        document.dispatchEvent(
            new CustomEvent('investigation:updated', { detail: { investigationId: this.investigationId } })
        );
        await this.state.flush();
        await this.load();
        await this.revealNode(id);
        window.showTemporaryNotification?.(`${typeName(entity.type)} added to the investigation`);
        return id;
    },
};
