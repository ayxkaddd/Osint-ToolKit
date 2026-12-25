// Pivots from the graph: an identifier's menu (look up with another module, copy,
// assessment, note), the lookups running on it drawn as pending nodes, and the new
// branch growing out of it when the lookup finishes. Methods of GraphView (view.js).
import { clip, typeName } from './view.js';

const REDUCED_MOTION = window.matchMedia('(prefers-reduced-motion: reduce)');
const motion = (ms) => (REDUCED_MOTION.matches ? 0 : ms);
export const TRIAGE = {
    confirmed: { label: 'Confirmed', icon: 'fa-check-circle' },
    important: { label: 'Important', icon: 'fa-star' },
    false_positive: { label: 'False positive', icon: 'fa-times-circle' },
};

export const pivoting = {
    // The result a lookup on this node is attached under: the latest result of the record
    // it is in (the card it hangs under in the tree, or the card itself). Nothing for what
    // was typed.
    parentResultFor(node) {
        let at = node.data('kind') === 'card' ? node : this.cy.getElementById(this.parentOf.get(node.id()) || '');
        for (let hops = 0; at.length && hops < 20; hops++) {
            const kind = at.data('kind');
            if (kind === 'card') return at.data('result_ids')?.slice(-1)[0] || null;
            if (kind === 'lookup') return at.data('result_id') || null;
            at = this.cy.getElementById((kind === 'group' ? at.data('owner') : this.parentOf.get(at.id())) || '');
        }
        return null;
    },

    // The app's pivot menu at the node (the menu is placed under an element: one where the node is)
    pivotFrom(node) {
        const box = this.canvas.getBoundingClientRect();
        const at = node.renderedPosition();
        this.pivotAt(box.left + at.x, box.top + at.y + node.renderedHeight() / 2, node.data(), node);
    },

    pivotAt(x, y, { type, value }, node) {
        let anchor = document.getElementById('graphPivotAnchor');
        if (!anchor) {
            anchor = document.createElement('span');
            anchor.id = 'graphPivotAnchor';
            anchor.setAttribute('aria-hidden', 'true');
            anchor.className = 'fixed w-px h-px pointer-events-none';
            document.body.appendChild(anchor);
        }
        anchor.style.left = `${x}px`;
        anchor.style.top = `${y}px`;
        // after this click is done: the page closes the pivot menu on any click outside it
        setTimeout(() => window.openPivotMenu(type, value, anchor, { parentResultId: this.parentResultFor(node) }));
    },

    // -----------------------------------------------------------------------
    // The identifiers on a record's card (tiles.js): looked up from there, or put on the
    // graph as nodes of their own
    // -----------------------------------------------------------------------
    // The app's pivot menu under the chip, as anywhere else a chip is clicked
    lookUpChip(node, chip) {
        const { left, top } = this.canvas.getBoundingClientRect();
        const zoom = this.cy.zoom();
        const p = node.renderedPosition();
        const d = node.data();
        this.pivotAt(
            left + p.x + (chip.x - d.w / 2) * zoom,
            top + p.y + (chip.y + chip.h - d.h / 2) * zoom,
            chip,
            node
        );
    },

    chipMenu(node, chip, at) {
        window.openContextMenu(
            at,
            [
                {
                    label: 'Look up with another module…',
                    icon: 'fa-search',
                    onClick: () => setTimeout(() => this.lookUpChip(node, chip)),
                },
                { label: 'Copy', icon: 'fa-copy', onClick: () => window.copyTextToClipboard?.(chip.value) },
                { divider: true },
                {
                    label: 'Put it on the graph on its own',
                    icon: 'fa-arrow-up-right-from-square',
                    onClick: () => this.pullOut(chip.id, node.id()),
                },
            ],
            chip.label
        );
    },

    // ``id`` out of the card ``from`` (or back on it): the server says what is a node
    async pullOut(id, from, { record = true, back = false } = {}) {
        this.state.change((s) => {
            s.pulled = s.pulled.filter((x) => x !== id);
            if (!back) s.pulled.push(id);
        });
        if (record)
            this.history.push({
                undo: () => this.pullOut(id, from, { record: false, back: !back }),
                redo: () => this.pullOut(id, from, { record: false, back }),
            });
        if (!(await this.state.flush())) return;
        await this.mergeFresh({ around: this.cy.getElementById(from) });
        const node = this.cy.getElementById(id);
        if (!back && node.length) {
            this.cy.$(':selected').unselect();
            node.select();
        }
        if (this.panelNode === from) this.openPanel(this.cy.getElementById(from));
    },

    identifierItems(node) {
        const d = node.data();
        const triage = (status) => ({
            label: TRIAGE[status].label,
            icon: TRIAGE[status].icon,
            checked: d.status === status,
            onClick: () => this.setTriage(node.id(), d.status === status ? null : status),
        });
        return [
            {
                label: 'Look up with another module…',
                icon: 'fa-search',
                // after this click is done: the page closes the pivot menu on any click outside it
                onClick: () => setTimeout(() => this.pivotFrom(node)),
            },
            { label: 'Copy', icon: 'fa-copy', onClick: () => window.copyTextToClipboard?.(d.value) },
            { divider: true },
            triage('confirmed'),
            triage('important'),
            triage('false_positive'),
            {
                label: d.note ? 'Edit the note…' : 'Add a note…',
                icon: 'fa-sticky-note',
                onClick: () => this.noteDialog(node.id()),
            },
            { divider: true },
            { label: 'Focus on it', icon: 'fa-crosshairs', onClick: () => this.focusOn(node.id()) },
            {
                label: 'Where it was found',
                icon: 'fa-list',
                href: `/api/investigations/${encodeURIComponent(this.investigationId)}/view?identifier=${encodeURIComponent(d.value)}#identifiers`,
            },
        ];
    },

    // Assessment and note are the case's own (PATCH .../entities), not only the graph's
    async saveTriage(id, status, note) {
        const response = await fetch(`/api/investigations/${encodeURIComponent(this.investigationId)}/entities`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ key: id.slice(2), status, note }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        const node = this.cy.getElementById(id);
        if (node.length) this.setData(node, { status: data.entity.status, note: data.entity.note });
        if (this.panelNode === id) this.openPanel(node);
    },

    async setTriage(id, status) {
        try {
            await this.saveTriage(id, status, this.cy.getElementById(id).data('note') || null);
            window.showTemporaryNotification?.(
                status ? `Marked ${TRIAGE[status].label.toLowerCase()}` : 'Assessment cleared'
            );
        } catch (error) {
            window.showTemporaryNotification?.(`Not saved: ${error.message}`, 'error');
        }
    },

    noteDialog(id) {
        const node = this.cy.getElementById(id);
        if (!node.length) return;
        this.dialog(
            'Note',
            `<p class="text-sm text-gray-400 break-all">${window.escapeHtml(typeName(node.data('type')))} · ${window.escapeHtml(node.data('display') || node.data('value'))}</p>
             <textarea name="note" rows="5" maxlength="5000" placeholder="What you know about it"
                class="w-full bg-gray-950 border border-gray-700 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-purple-500">${window.escapeHtml(node.data('note') || '')}</textarea>`,
            (form) => this.saveTriage(id, node.data('status') || null, form.elements.note.value.trim() || null)
        );
    },

    // -----------------------------------------------------------------------
    // Lookups running on identifiers of this case: pending nodes, then the branch
    // -----------------------------------------------------------------------
    watchJobs() {
        document.addEventListener('jobs:started', (e) => this.onJobStarted(e.detail));
        document.addEventListener('jobs:updated', (e) => this.onJobsUpdated(e.detail || []));
        document.addEventListener('investigation:updated', (e) => {
            if (!e.detail?.investigationId || e.detail.investigationId === this.investigationId) this.mergeFresh();
        });
        // lookups started anywhere else (another page or tab) are noticed too, while the
        // graph is on screen; refreshJobs then follows them every 2 s until they finish
        this.activeJobs = new Set();
        setInterval(() => {
            if (this.cy && document.visibilityState === 'visible' && !this.root.closest('.hidden'))
                window.refreshJobs?.();
        }, 8000);
    },

    onJobStarted(job) {
        if (!job || !this.cy) return;
        if (job.investigation_id !== this.investigationId) {
            // background lookups are saved to the investigation being recorded
            if (!this.root.closest('.hidden'))
                window.showTemporaryNotification?.(
                    'This lookup is saved to the investigation being recorded, not this one. Press "Record here" to save lookups to this case.',
                    'info'
                );
            return;
        }
        this.onJobsUpdated([job]);
    },

    onJobsUpdated(jobs) {
        if (!this.cy) return;
        let finished = false;
        // the first list after the page opened: what was already there is not news
        const first = !this.knownJobs;
        this.knownJobs = this.knownJobs || new Set();
        for (const job of jobs) {
            if (job.investigation_id !== this.investigationId) continue;
            const pending = this.cy.getElementById(`p:${job.id}`);
            const active = job.status === 'queued' || job.status === 'running';
            // started and done between two looks (a quick lookup started elsewhere)
            const wasActive = this.activeJobs.has(job.id) || (!first && !this.knownJobs.has(job.id));
            this.knownJobs.add(job.id);
            if (active) this.activeJobs.add(job.id);
            else this.activeJobs.delete(job.id);
            if (!pending.length) {
                if (active) this.addPending(job);
                // done without a pending node (its identifier wasn't drawn): the graph still grows
                else if (wasActive && job.status === 'done') finished = true;
            } else if (job.status === 'done') this.finishPending(pending, job);
            else if (pending.data('status') !== 'failed') this.setData(pending, this.pendingData(job));
        }
        if (finished) this.mergeFresh();
    },

    pendingData(job) {
        const p = job.progress || {};
        const status = job.status === 'queued' || job.status === 'running' ? 'running' : 'failed';
        const progress =
            job.status === 'queued'
                ? 'waiting…'
                : job.status === 'running'
                  ? `running${p.total ? ` ${p.done || 0}/${p.total}` : p.done ? ` ${p.done}` : '…'}${p.found ? ` · ${p.found} found` : ''}`
                  : job.status === 'cancelled'
                    ? 'cancelled · click to dismiss'
                    : 'failed · click to dismiss';
        const title = clip(job.module_name, 30);
        return {
            label: `${title}\n${progress}`,
            status,
            error: job.error || (job.status === 'cancelled' ? 'Cancelled' : null),
            module_name: job.module_name,
            value: job.value,
            head: 'Looking up',
        };
    },

    addPending(job) {
        const key = `${job.entity_type}:${job.value}`;
        let from = this.cy.getElementById(`e:${key}`);
        // an account's address or id is drawn as its card, what a record holds is on its card
        if (!from.length)
            from = this.cy
                .nodes('[kind = "card"]')
                .filter((n) => n.data('own')?.includes(key) || n.data('holds')?.some((c) => c.id === `e:${key}`))
                .first();
        if (!from.length) return;
        const id = `p:${job.id}`;
        const data = {
            id,
            kind: 'pending',
            job: job.id,
            order: this.order++,
            color: '#a855f7',
            ...this.pendingData(job),
        };
        const added = this.cy.add([
            { group: 'nodes', data: this.withTile(data) },
            { group: 'edges', data: { id: `${from.id()}>${id}`, source: from.id(), target: id, kind: 'searched' } },
        ]);
        this.grow(added.nodes(), from);
        this.spin();
    },

    // The pending node goes; what the lookup found grows out of the identifier
    async finishPending(pending, job) {
        const from = pending.incomers('node').first();
        // its cards take the pending node's place
        if (from.length) this.placeHints.set(from.id(), { ...pending.position() });
        pending.remove();
        await this.mergeFresh({ around: from.length ? from : null });
        if (job.result_id && from.length) {
            const found = from
                .outgoers('node')
                .filter((n) => (n.data('result_ids') || []).includes(job.result_id) || n.data('kind') === 'group');
            this.pulse(found.union(found.outgoers('node')));
        }
    },

    dismissPending(node) {
        node.remove();
        this.relayout();
    },

    // The dashes round a running lookup's card move slowly (tiles.js lookOf)
    spin() {
        if (this.spinning || !motion(1)) return;
        this.spinning = true;
        const tick = () => {
            if (!this.cy?.nodes('[kind = "pending"][status = "running"]').length) {
                this.spinning = false;
                return;
            }
            this.spinOffset = ((this.spinOffset || 0) + 3) % 400;
            this.scheduleLanes();
            setTimeout(tick, 50);
        };
        tick();
    },

    pulse(nodes) {
        if (!motion(1) || !nodes?.length) return;
        nodes.addClass('pulse');
        setTimeout(() => nodes.removeClass('pulse'), 1400);
    },

    // What the server has now that isn't drawn yet (a finished lookup, something added
    // elsewhere), added and grown; what is drawn gets its new counts. Nothing is added
    // under a lookup or group the analyst folded.
    async mergeFresh({ around = null } = {}) {
        if (!this.cy || this.merging) return;
        this.merging = true;
        try {
            const graph = await this.api('graph');
            this.statsData = graph.stats;
            this.setCase(graph.case);
            // a finished lookup settles its identifier's lead: the list of leads is asked again
            this.leadsData = null;
            // folded by the analyst, or closed by the server's budget: what is new waits in it
            const folded = (id) => {
                const node = this.cy.getElementById(id);
                if (!node.length || node.data('open')) return false;
                if (node.data('kind') === 'group') return true;
                return this.stash.has(id) || this.state.data.collapsed.includes(id) || node.data('hidden') > 0;
            };
            const fresh = [];
            // on a record's card now (no longer among the best leads, say): not a node any more
            const onCards = new Set(graph.nodes.flatMap((n) => (n.chips || []).map((c) => c.id)));
            this.cy
                .nodes('[kind = "identifier"]')
                .filter((n) => onCards.has(n.id()) && !n.outgoers('node').length)
                .remove();
            // what a node hangs under may have changed (its home, its rank): the tree again
            this.treeCache = null;
            for (const n of graph.nodes) {
                const node = this.cy.getElementById(n.id);
                if (node.length) {
                    const { order, open, foldable, pinned } = node.data();
                    this.setData(node, { ...this.nodeData(n), order, open, foldable, pinned });
                    continue;
                }
                const from = graph.edges.filter((e) => e.target === n.id).map((e) => e.source);
                if (from.length && from.every(folded)) continue;
                fresh.push(n);
            }
            const added = this.cy.add(this.elements(fresh, graph.edges));
            // and links between nodes that were already drawn
            this.cy.add(this.elements([], graph.edges));
            // (and how much a link says, when a new record changed it)
            for (const e of graph.edges) {
                const edge = this.cy.getElementById(e.id);
                if (edge.length && edge.data('level') !== e.level) edge.data('level', e.level);
            }
            this.loadPeople();
            this.loadTimes();
            // what new children grew under is open now (a double-click folds it)
            added
                .nodes()
                .incomers('node')
                .not('[kind = "group"]')
                .forEach((n) => n.data('open') || this.setData(n, { open: true }));
            this.attachManualEdges();
            if (!added.nodes().length) {
                this.refreshFoldable(this.cy.nodes());
                this.updateStats();
                this.loadSummary();
                // a pending node may have gone: the rows close up
                await this.relayout();
                return;
            }
            this.show('');
            this.loadSummary();
            // a lookup started here grows into view; what came from elsewhere waits off the screen
            await this.grow(added.nodes(), around, null, { anchor: around?.id(), reveal: !!around });
            this.pulse(added.nodes());
        } catch (error) {
            window.showTemporaryNotification?.(`The graph was not updated (${error.message})`, 'error');
        } finally {
            this.merging = false;
        }
    },
};
