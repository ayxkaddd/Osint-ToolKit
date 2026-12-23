// Leads: identifiers a module can look up that none has ("open"), looked up with something
// found ("done") or with nothing ("dead_end"). The server says which and ranks the open ones
// (graph.py _assess_leads); the analyst settles one by hand (checked some other way, or not
// worth it), kept in the saved view (``leads``). G goes to the next lead, D marks a dead end,
// Enter looks the selected identifier up. Methods of GraphView (view.js).

export const LEAD_NAMES = {
    open: 'Not looked up yet',
    done: 'Looked up',
    dead_end: 'Dead end',
};

export const LINK_NAMES = { strong: 'Strong link', fair: 'Fair link', weak: 'Weak link' };

export const leading = {
    // What the server says, unless the analyst settled it
    leadOf(id, auto) {
        return this.state.data.leads?.[id] || auto || null;
    },

    // ``mark``: "done", "dead_end", or null for what the server says
    async markLead(id, mark, { record = true } = {}) {
        const before = this.state.data.leads?.[id] || null;
        if (before === mark) return;
        this.state.change((s) => {
            s.leads = { ...(s.leads || {}) };
            if (mark) s.leads[id] = mark;
            else delete s.leads[id];
        });
        const node = this.cy.getElementById(id);
        if (node.length) this.setData(node, { lead: this.leadOf(id, node.data('lead_auto')) });
        if (record) {
            this.history.push({
                undo: () => this.markLead(id, before, { record: false }),
                redo: () => this.markLead(id, mark, { record: false }),
            });
            window.showTemporaryNotification?.(
                mark === 'dead_end'
                    ? 'Marked a dead end · Ctrl+Z to undo'
                    : mark === 'done'
                      ? 'Marked checked · Ctrl+Z to undo'
                      : 'Back to what the lookups say'
            );
        }
        if (node.length && this.panelNode === id) this.openPanel(node);
        this.renderActions();
        // the list of leads is the server's: asked again once the change is saved
        this.leadsData = null;
        await this.state.flush();
        this.loadSummary();
    },

    // D: a dead end, or not any more
    toggleDeadEnd(node) {
        const chip = this.leadChipOn(node);
        if (chip) return this.markLead(chip.id, this.state.data.leads?.[chip.id] === 'dead_end' ? null : 'dead_end');
        if (node?.data('kind') !== 'identifier') {
            window.showTemporaryNotification?.('Select an identifier to mark it a dead end', 'info');
            return;
        }
        const id = node.id();
        if (this.state.data.leads?.[id] === 'dead_end') return this.markLead(id, null);
        if (node.data('lead_auto') === 'dead_end') {
            window.showTemporaryNotification?.('Looked up and nothing was found: a dead end already', 'info');
            return;
        }
        return this.markLead(id, 'dead_end');
    },

    toggleChecked(node) {
        const id = node.id();
        return this.markLead(id, this.state.data.leads?.[id] === 'done' ? null : 'done');
    },

    // The pivot menu for an identifier: at ``anchor`` (a button), else at the node
    lookUp(node, anchor = null) {
        const chip = this.leadChipOn(node);
        if (chip) return this.lookUpChip(node, chip);
        // typed by the analyst: in the case first, so what the lookup finds hangs under it
        if (node?.data('kind') === 'manual' && this.canAddToCase(node.id())) return this.lookUpTyped(node);
        if (node?.data('kind') !== 'identifier') {
            window.showTemporaryNotification?.('Select an identifier to look it up', 'info');
            return;
        }
        // after this click is done: the page closes the pivot menu on any click outside it
        setTimeout(() =>
            anchor
                ? window.openPivotMenu(node.data('type'), node.data('value'), anchor, {
                      parentResultId: this.parentResultFor(node),
                  })
                : this.pivotFrom(node)
        );
    },

    async lookUpTyped(node) {
        const own = this.state.data.manual_nodes.find((n) => n.id === node.id());
        let id;
        try {
            id = await this.addToInvestigation(own, { ...node.position() }, own.id);
        } catch (error) {
            window.showTemporaryNotification?.(error.message, 'error');
            return;
        }
        const added = this.cy.getElementById(id);
        if (added.length) this.lookUp(added);
    },

    // The lead G went to, when it is on this record's card
    leadChipOn(node) {
        if (node?.data('kind') !== 'card') return null;
        return node.data('tile')?.chips.find((c) => c.id && c.id === this.leadAt) || null;
    },

    async leads() {
        if (!this.leadsData) this.leadsData = (await this.api('graph/summary')).leads;
        return this.leadsData;
    },

    // G: the best lead not looked up yet, then the next one: shown, selected, its panel open
    async nextLead() {
        let rows;
        try {
            rows = (await this.leads()).next || [];
        } catch (error) {
            window.showTemporaryNotification?.(`The leads could not be loaded (${error.message})`, 'error');
            return;
        }
        if (!rows.length) {
            window.showTemporaryNotification?.(
                'No leads left: every identifier a module can look up has been looked up or settled',
                'info'
            );
            return;
        }
        const at = rows.findIndex((r) => r.id === this.leadAt);
        const row = rows[(at + 1) % rows.length];
        this.leadAt = row.id;
        await this.revealNode(row.id);
        this.setMode(
            `Lead ${rows.indexOf(row) + 1} of ${rows.length}: G for the next · Enter to look it up · D: dead end`
        );
        clearTimeout(this.leadModeTimer);
        this.leadModeTimer = setTimeout(() => this.modeBar.textContent.startsWith('Lead ') && this.setMode(''), 6000);
    },

    // Left out as a false positive: what it linked is apart again (Ctrl+Z puts it back)
    async leaveOut(id, { record = true } = {}) {
        const node = this.cy.getElementById(id);
        try {
            await this.saveTriage(id, 'false_positive', node.data('note') || null);
        } catch (error) {
            window.showTemporaryNotification?.(`Not saved: ${error.message}`, 'error');
            return;
        }
        if (record) {
            this.history.push({
                undo: async () => {
                    await this.saveTriage(id, null, this.cy.getElementById(id).data('note') || null);
                    await this.state.flush();
                    await this.load();
                },
                redo: () => this.leaveOut(id, { record: false }),
            });
            window.showTemporaryNotification?.('Left out as a false positive · Ctrl+Z puts it back');
        }
        // what hangs where changes: the graph again, as saved
        this.closePanel();
        await this.state.flush();
        await this.load();
    },
};
