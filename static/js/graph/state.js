// The saved view (graph.json on the server) and undo / redo.
// Every change is sent whole a moment after the last one (PUT .../graph/state).

const SAVE_DELAY = 800;
const HISTORY_MAX = 200;

// The layout positions are made for (view.js); those of an older one are carried over (carry)
export const LAYOUT_VERSION = 6;
// from the places of layout 5 (cards 236 x 52, 288 apart, rows 64) to this one's (272 wide,
// taller): about the same picture, wider and taller
const SCALE = { x: 1.2, y: 1.9 };

const emptyState = () => ({
    version: LAYOUT_VERSION,
    positions: {},
    expanded: [],
    collapsed: [],
    hidden: [],
    removed: [],
    manual_nodes: [],
    manual_edges: [],
    viewport: null,
    filters: null,
    layout: 'tree',
    pulled: [],
});

// A view saved for an older layout: what the analyst moved keeps about the place it had among
// the rest, as it was is kept in ``old_places``, and an identifier they moved stays a node of
// its own (``pulled``) though its record's card could hold it
function carry(data, version) {
    const pinned = data.pinned ?? Object.keys(data.positions);
    if (!Object.keys(data.positions).length) return;
    data.old_places = data.old_places || {
        ...(version ? { version } : {}),
        positions: data.positions,
        pinned,
    };
    const moved = pinned.filter((id) => data.positions[id]);
    data.positions = Object.fromEntries(
        moved.map((id) => {
            const [x, y] = data.positions[id];
            return [id, [Math.round(x * SCALE.x), Math.round(y * SCALE.y)]];
        })
    );
    data.pinned = moved;
    data.pulled = [...new Set([...data.pulled, ...moved.filter((id) => id.startsWith('e:'))])];
}

export class SavedView {
    constructor(investigationId) {
        this.url = `/api/investigations/${encodeURIComponent(investigationId)}/graph/state`;
        this.data = emptyState();
        this.timer = null;
        this.quiet = 0; // > 0 while the saved view is being put back: nothing to save
        this.failed = false;
        this.dirty = false; // changed since the last save the server took
        // updated_at of the saved view this tab is based on: the server refuses a save over a
        // newer one (another tab saved since, 409 = conflict)
        this.revision = 'new';
        this.conflict = false;
        // told 'saved', 'unsaved', 'saving', 'failed' or 'conflict' (the toolbar shows it)
        this.onStatus = () => {};
        // saving doesn't work: ask before the page is left
        window.addEventListener('beforeunload', (event) => {
            if (this.failed && this.dirty) event.preventDefault();
        });
        // leaving the page doesn't lose the last change
        const leave = () => this.timer && this.flush({ keepalive: true });
        window.addEventListener('pagehide', leave);
        document.addEventListener('visibilitychange', () => document.visibilityState === 'hidden' && leave());
    }

    load(saved) {
        const data = { ...emptyState(), ...(saved || {}) };
        this.revision = data.updated_at || 'new';
        delete data.updated_at;
        // (what is open, hidden, added and linked stays as it is)
        const version = (saved || {}).version;
        if (version !== LAYOUT_VERSION) {
            this.outdated = Object.keys(data.positions).length > 0;
            carry(data, version);
            // where the view was means nothing now: the graph fits the screen again
            delete data.viewport;
            data.version = LAYOUT_VERSION;
        }
        this.data = data;
        this.failed = this.dirty = this.conflict = false;
        this.onStatus('saved');
    }

    // change((state) => ...) then save
    change(edit) {
        edit(this.data);
        if (this.quiet) return;
        this.dirty = true;
        if (this.conflict) return;
        if (!this.saving && !this.failed) this.onStatus('unsaved');
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.flush(), SAVE_DELAY);
    }

    async whileRestoring(work) {
        this.quiet++;
        try {
            return await work();
        } finally {
            this.quiet--;
        }
    }

    // Saves now; true once the server has the view. One save at a time, in order: a change
    // made while one is on its way is sent after it.
    async flush({ keepalive = false } = {}) {
        clearTimeout(this.timer);
        this.timer = null;
        if (this.conflict) return false;
        if (this.saving) return this.saving;
        if (!this.dirty) return true;
        this.saving = this.drain(keepalive);
        try {
            return await this.saving;
        } finally {
            this.saving = null;
        }
    }

    async drain(keepalive) {
        while (this.dirty) {
            this.dirty = false;
            this.onStatus('saving');
            try {
                const response = await fetch(this.url, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json', 'X-Graph-Revision': this.revision },
                    body: JSON.stringify(this.data),
                    keepalive,
                });
                if (!response.ok) {
                    this.conflict = response.status === 409;
                    throw new Error('HTTP ' + response.status);
                }
                this.revision = (await response.json()).updated_at;
                this.retries = 0;
                this.failed = false;
            } catch (error) {
                // one message, not one per change
                if (this.conflict)
                    window.showTemporaryNotification?.(
                        'The graph view was changed in another tab, so changes here are not saved. Reload the graph to get that view.',
                        'error'
                    );
                else if (!this.failed)
                    window.showTemporaryNotification?.(`The graph view was not saved (${error.message})`, 'error');
                this.dirty = this.failed = true;
                this.onStatus(this.conflict ? 'conflict' : 'failed');
                clearTimeout(this.timer);
                // tried again a few times, then with the next change
                this.retries = (this.retries || 0) + 1;
                if (!this.conflict && this.retries <= 3)
                    this.timer = setTimeout(() => this.flush(), 1000 * 2 ** this.retries);
                return false;
            }
        }
        this.onStatus('saved');
        return true;
    }

    has(list, id) {
        return this.data[list].includes(id);
    }

    add(list, id) {
        this.change((s) => {
            if (!s[list].includes(id)) s[list].push(id);
        });
    }

    drop(list, id) {
        this.change((s) => {
            s[list] = s[list].filter((x) => x !== id);
        });
    }
}

// Undo / redo of what the analyst did in this session: each entry knows how to undo
// and redo itself (by node ids, so it still works after nodes were redrawn)
export class History {
    constructor(onChange) {
        this.done = [];
        this.undone = [];
        this.busy = false;
        this.onChange = onChange;
    }

    push(entry) {
        this.done.push(entry);
        if (this.done.length > HISTORY_MAX) this.done.shift();
        this.undone = [];
        this.onChange();
    }

    async undo() {
        return this.step(this.done, this.undone, 'undo');
    }

    async redo() {
        return this.step(this.undone, this.done, 'redo');
    }

    async step(from, to, how) {
        if (this.busy || !from.length) return null;
        const entry = from.pop();
        this.busy = true;
        try {
            await entry[how]();
        } finally {
            this.busy = false;
        }
        to.push(entry);
        this.onChange();
        return entry;
    }
}
