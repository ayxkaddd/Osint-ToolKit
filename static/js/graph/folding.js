// Opening and folding what is under a node, "+N more", and folding everything.
// Mixed into GraphView (view.js).
import { ANIMATE_MAX, motion } from './view.js';

export const folding = {
    async toggle(node, options = {}) {
        if (node.data('busy')) return;
        if (node.data('open') && node.outgoers('node').length) await this.fold(node, options);
        else await this.open(node, options);
        // its panel's Fold / +N button says what it does now
        if (this.panelNode === node.id() && node.inside()) this.openPanel(node);
    },

    // record: remember it in the saved view and in undo; quiet: no animation or layout
    // (several at once while the saved view is put back)
    // prefetched: the page of graph/expand, already asked for (restoreView)
    async open(node, { record = false, quiet = false, prefetched = null } = {}) {
        const id = node.id();
        let added;
        if (this.stash.has(id)) {
            const saved = this.stash.get(id);
            this.stash.delete(id);
            const ids = new Set(this.cy.nodes().map((n) => n.id()));
            const nodes = saved.filter((e) => e.group === 'nodes' && !ids.has(e.data.id));
            nodes.forEach((e) => ids.add(e.data.id));
            const edges = saved.filter(
                (e) =>
                    e.group === 'edges' &&
                    ids.has(e.data.source) &&
                    ids.has(e.data.target) &&
                    !this.cy.getElementById(e.data.id).length
            );
            added = this.cy.add([...nodes, ...edges]);
        } else {
            if (['lookup', 'identifier', 'card', 'fact'].includes(node.data('kind')) && !node.data('hidden')) return;
            node.data('busy', true);
            try {
                const page = prefetched || (await this.api('graph/expand', { node: id }));
                added = this.cy.add(this.elements(page.nodes, page.edges));
            } catch (error) {
                window.showTemporaryNotification?.(`Could not open it: ${error.message}`, 'error');
                return;
            } finally {
                node.data('busy', false);
            }
        }
        this.setData(node, { open: true, hidden: 0 });
        this.attachManualEdges();
        if (record) {
            this.state.change((s) => {
                s.collapsed = s.collapsed.filter((x) => x !== id);
                if (!s.expanded.includes(id)) s.expanded.push(id);
            });
            this.history.push({ undo: () => this.foldById(id), redo: () => this.openById(id) });
        }
        if (quiet) return;
        await this.grow(added.nodes(), node, null, { anchor: id });
    },

    async loadMore(more, { record = false, quiet = false, prefetched = null } = {}) {
        if (more.data('busy')) return;
        more.data('busy', true);
        let page;
        try {
            page = prefetched || (await this.api('graph/expand', { node: more.id() }));
        } catch (error) {
            more.data('busy', false);
            window.showTemporaryNotification?.(`Could not load more: ${error.message}`, 'error');
            return;
        }
        const from = more.position();
        if (more.data('of')) this.placeHints.set(more.data('of'), { ...from });
        more.remove();
        const added = this.cy.add(this.elements(page.nodes, page.edges));
        this.attachManualEdges();
        if (record) this.state.add('expanded', more.id());
        if (quiet) return;
        this.applyVisibility();
        await this.grow(added.nodes(), null, from, { anchor: more.data('of') });
    },

    // New nodes start small and clear at their parent and spring out to their places.
    // ``anchor``, ``reveal``: as relayout's (the view keeps the anchor still, then shows them)
    async grow(nodes, parent, from = null, { anchor = parent?.id(), reveal = true } = {}) {
        nodes.forEach((n) => {
            // opened again: it goes back to where it was
            if (n.data('placed')) {
                n.scratch('_to', { ...n.position() });
                n.data('placed', false);
            }
            // from the parent given, else from what links to it, else the middle of the screen
            const origin = n.incomers('node').not(nodes).first();
            const start = from || parent?.position() || (origin.length ? origin.position() : this.modelCenter());
            n.position({ x: start.x, y: start.y });
        });
        this.applyVisibility();
        this.refreshFoldable(this.cy.nodes());
        this.updateStats();
        await this.relayout({ grown: new Set(nodes.map((n) => n.id())), anchor, reveal });
    },

    // What hangs only under this node, in the tree: what folds into it. A node another
    // branch also links to stays (with what hangs under it).
    branch(node, parentOf = this.fullTree().parentOf) {
        const children = new Map();
        parentOf.forEach((parent, child) => {
            if (!children.has(parent)) children.set(parent, []);
            children.get(parent).push(child);
        });
        const under = new Set();
        const collect = (id) =>
            (children.get(id) || []).forEach((child) => {
                under.add(child);
                collect(child);
            });
        collect(node.id());
        let changed = true;
        while (changed) {
            changed = false;
            for (const id of [...under]) {
                const elsewhere = this.cy
                    .getElementById(id)
                    .incomers('node')
                    .some((src) => src.id() !== node.id() && !under.has(src.id()));
                if (elsewhere) {
                    const keep = new Set([id]);
                    const gather = (k) => (children.get(k) || []).forEach((c) => (keep.add(c), gather(c)));
                    gather(id);
                    keep.forEach((k) => under.delete(k));
                    changed = true;
                }
            }
        }
        return this.cy.nodes().filter((n) => under.has(n.id()));
    },

    async fold(node, { record = false, quiet = false } = {}) {
        const id = node.id();
        const folding = this.branch(node);
        if (!folding.length) {
            // all that is under it hangs under other nodes too: nothing would go
            if (!quiet)
                window.showTemporaryNotification?.(
                    'Nothing to fold: what is under it is also under other nodes',
                    'info'
                );
            return;
        }
        if (record) {
            this.state.change((s) => {
                s.expanded = s.expanded.filter((x) => x !== id);
                if (!s.collapsed.includes(id)) s.collapsed.push(id);
            });
            this.history.push({ undo: () => this.openById(id), redo: () => this.foldById(id) });
        }
        const edges = folding.connectedEdges();
        // what its +N badge says: the nodes right under it that fold away
        const { parentOf } = this.fullTree();
        const under = folding.filter((n) => parentOf.get(n.id()) === id).length;
        this.stash.set(node.id(), [...folding.jsons(), ...edges.jsons()]);
        node.data('busy', true);
        const duration = quiet || folding.length > ANIMATE_MAX ? 0 : motion(220);
        if (duration) {
            await Promise.all(
                folding.map((n) =>
                    n.animation({ position: node.position() }, { duration, easing: 'ease-in-cubic' }).play().promise()
                )
            );
        }
        if (folding.some((n) => n.id() === this.panelNode)) this.closePanel();
        this.cy.remove(folding);
        node.data('busy', false);
        this.setData(node, { open: false, hidden: Math.max(node.data('hidden') || 0, under) });
        if (quiet) return;
        this.refreshFoldable(this.cy.nodes());
        this.updateStats();
        await this.relayout({ anchor: id });
    },

    async openById(id) {
        const node = this.cy.getElementById(id);
        if (node.length && !(node.data('open') && node.outgoers('node').length)) await this.open(node);
        this.state.change((s) => {
            s.collapsed = s.collapsed.filter((x) => x !== id);
            if (!s.expanded.includes(id)) s.expanded.push(id);
        });
    },

    async foldById(id) {
        const node = this.cy.getElementById(id);
        if (node.length && node.data('open')) await this.fold(node);
        this.state.change((s) => {
            s.expanded = s.expanded.filter((x) => x !== id);
            if (!s.collapsed.includes(id)) s.collapsed.push(id);
        });
    },

    // Everything folded at once: one layout, and one step to undo
    async collapseAll() {
        const ids = await this.foldMany(
            this.cy
                .nodes('[kind = "lookup"], [kind = "group"], [kind = "card"], [kind = "identifier"]')
                .filter((n) => n.data('open') && n.outgoers('node').length)
                .map((n) => n.id())
        );
        if (!ids.length) return;
        this.history.push({ undo: () => this.openMany(ids), redo: () => this.foldMany(ids) });
        this.fit();
    },

    // Fold these quietly, the deepest first (each keeps what is folded inside it), then lay
    // out once; the ones that folded
    async foldMany(ids) {
        const { parentOf } = this.fullTree();
        const depth = (id) => {
            let d = 0;
            for (let at = id; parentOf.has(at); at = parentOf.get(at)) d++;
            return d;
        };
        const folded = [];
        for (const id of [...ids].sort((a, b) => depth(b) - depth(a))) {
            const node = this.cy.getElementById(id);
            if (!node.inside() || !node.data('open') || !node.outgoers('node').length) continue;
            await this.fold(node, { quiet: true });
            if (!node.data('open')) folded.push(id);
        }
        this.state.change((s) => {
            s.expanded = s.expanded.filter((x) => !folded.includes(x));
            s.collapsed = [...new Set([...s.collapsed, ...folded])];
        });
        this.afterFolding();
        await this.relayout({ animate: false });
        return folded;
    },

    // Open these again quietly, the outermost first, then lay out once
    async openMany(ids) {
        for (const id of [...ids].reverse()) {
            const node = this.cy.getElementById(id);
            if (node.length && !node.data('open')) await this.open(node, { quiet: true });
        }
        this.state.change((s) => {
            s.collapsed = s.collapsed.filter((x) => !ids.includes(x));
            s.expanded = [...new Set([...s.expanded, ...ids])];
        });
        this.applyVisibility();
        this.afterFolding();
        await this.relayout({ animate: false });
    },

    afterFolding() {
        this.refreshFoldable(this.cy.nodes());
        this.updateStats();
    },
};
