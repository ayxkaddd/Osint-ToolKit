// Adding to the graph without a form: T and typing (what it is, is recognised as it is typed),
// files dropped on the graph or pasted (kept in the investigation, as "Add manually" keeps
// them). Methods of GraphView (view.js), kept here.
import { MANUAL_TYPES, OFF, TYPE_ICONS } from './style.js';
import { box, overlaps } from './layout.js';
import { newId } from './edit.js';
import { typeName } from './view.js';

const esc = (value) => window.escapeHtml(value);
const attr = (value) => window.escapeAttr(value);
const FILES_MAX = 20; // at once, and the size of one, as the server has them (constants.py)
const FILE_MAX_BYTES = 50 * 1024 * 1024;
const LABEL_MAX = 200;

const DATE = /^(\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{4})$/;
// "12 Main Street", "Lviv, Ukraine", "вул. Шевченка 5": a few words with a number or a comma
const isPlace = (text, words) =>
    words.length >= 2 && words.length <= 8 && /\p{L}{2}/u.test(text) && /\d|,/.test(text) && !/[.!?]$/.test(text);

// What typed text could be, the likeliest first: [{type, value, shown?, country?, own?}]. ``found`` is
// the server's answer (/api/lookup/detect), null when there is none.
export function readings(text, found) {
    const typed = text.trim();
    if (!typed) return [];
    const words = typed.split(/\s+/);
    const sentence = typed.length > 60 || words.length > 5 || /\n/.test(typed);
    const date = DATE.test(typed);
    const own = (type) => ({ type, value: typed, own: true });
    const known = date
        ? []
        : (found?.candidates || [])
              .filter((c) => c.type !== 'text')
              .map((c) => ({ type: c.type, value: c.value, shown: c.display || c.value, key: c.key }));
    // a number written without its country code: the full numbers it could be, never guessed
    if (!date)
        for (const s of (found?.suggestions || []).slice(0, 3))
            known.push({
                type: 'phone',
                value: s.value,
                shown: s.display,
                country: s.country,
                key: `phone:${s.value}`,
            });
    const place = isPlace(typed, words) && !known.length;
    const first = date ? ['event'] : sentence ? ['note'] : place ? ['location'] : [];
    const rest = ['person', 'organisation', 'location', 'event', 'note'].filter((t) => !first.includes(t));
    // one that reads like a sentence is a note before it is anybody's name
    return sentence
        ? [...first.map(own), ...known, ...rest.map(own)]
        : date || place
          ? [...first.map(own), ...known, ...rest.map(own)]
          : [...known, ...rest.map(own)];
}

const iconFor = (type) => MANUAL_TYPES[type]?.icon || TYPE_ICONS[type] || 'circle';

export const adding = {
    // -----------------------------------------------------------------------
    // T: a box where the pointer is; Enter adds what it was recognised as
    // -----------------------------------------------------------------------
    buildAdding() {
        this.addBox = this.root.querySelector('.graph-add');
        this.dropHint = this.root.querySelector('.graph-drop');
        const input = (this.addInput = this.addBox.querySelector('textarea'));
        this.addList = this.addBox.querySelector('[data-add-list]');
        input.addEventListener('input', () => this.readTyped());
        input.addEventListener('keydown', (e) => {
            if (e.isComposing) return;
            const step = { ArrowDown: 1, ArrowUp: -1 }[e.key] || (e.key === 'Tab' ? (e.shiftKey ? -1 : 1) : 0);
            if (e.key === 'Escape') this.closeAdd();
            else if (e.key === 'Enter' && !e.shiftKey) this.addTyped();
            else if (step && this.addReadings?.length) {
                const count = this.addReadings.length;
                this.addPick = (this.addPick + step + count) % count;
                this.addPicked = true;
                this.showReadings();
            } else return;
            e.preventDefault();
            e.stopPropagation();
        });
        this.addBox.addEventListener('click', (e) => {
            const row = e.target.closest('[data-reading]');
            if (row) {
                this.addPick = Number(row.dataset.reading);
                this.addPicked = true;
                this.addTyped();
            } else if (e.target.closest('[data-add-details]')) {
                const reading = this.addReadings?.[this.addPick];
                const at = this.addAt;
                const from = this.addFrom;
                const text = input.value.trim();
                this.closeAdd();
                this.nodeDialog({ at, from, type: reading?.type, label: reading?.value || text });
            }
        });
        // a picture or another file pasted into the box
        input.addEventListener('paste', (e) => {
            const files = [...(e.clipboardData?.files || [])];
            if (!files.length) return;
            e.preventDefault();
            const { addAt, addFrom } = this;
            this.closeAdd();
            this.addFiles(
                files.map((f, i) => this.named(f, i, files.length)),
                addAt,
                addFrom
            );
        });
        // where the pointer is over the graph: what is added goes there
        this.canvas.addEventListener('pointermove', (e) => (this.pointer = { x: e.clientX, y: e.clientY }));
        this.canvas.addEventListener('pointerleave', () => (this.pointer = null));
        this.watchFiles();
    },

    // A point of the window as a place on the graph
    placeOf(x, y) {
        const b = this.canvas.getBoundingClientRect();
        const pan = this.cy.pan();
        const zoom = this.cy.zoom();
        return { x: (x - b.left - pan.x) / zoom, y: (y - b.top - pan.y) / zoom };
    },

    pointerPlace() {
        return this.pointer ? this.placeOf(this.pointer.x, this.pointer.y) : this.modelCenter();
    },

    // The box to the right of ``node``: what is added there is its next step
    openStep(node) {
        const p = node.position();
        this.openAdd({ at: { x: p.x + node.width() / 2 + 40, y: p.y }, from: node.id() });
    },

    openAdd({ at = this.pointerPlace(), text = '', from = null } = {}) {
        this.hideTooltip();
        this.addAt = at;
        this.addFrom = from;
        this.addReadings = [];
        this.addPick = 0;
        this.addPicked = false;
        this.addInput.value = text;
        this.addBox.classList.remove('hidden');
        const zoom = this.cy.zoom();
        const pan = this.cy.pan();
        const area = this.viewArea();
        const fit = (v, min, max) => Math.round(Math.max(min, Math.min(v, max)));
        this.addBox.style.left = `${fit(at.x * zoom + pan.x - 20, area.x1 + 8, area.x2 - this.addBox.offsetWidth - 8)}px`;
        this.addBox.style.top = `${fit(at.y * zoom + pan.y - 20, 56, area.y2 - 330)}px`;
        this.addInput.focus({ preventScroll: true });
        this.readTyped();
    },

    closeAdd() {
        if (!this.addBox || this.addBox.classList.contains('hidden')) return false;
        this.addBox.classList.add('hidden');
        clearTimeout(this.addTimer);
        this.addAsked = null;
        this.root.focus({ preventScroll: true });
        return true;
    },

    // What is in the box, recognised: asked a moment after the last key
    readTyped() {
        const text = this.addInput.value.trim();
        // a note of several lines (Shift+Enter, or pasted) is seen whole
        this.addInput.rows = Math.min(5, Math.max(1, text.split('\n').length));
        clearTimeout(this.addTimer);
        this.addPicked = false;
        if (!text) {
            this.addAsked = null;
            this.addReadings = [];
            this.showReadings();
            return;
        }
        this.addTimer = setTimeout(() => this.recognise(text), 120);
    },

    // One question per text: Enter waits for the answer to the one it is about
    recognise(text) {
        if (this.addAsked?.text === text) return this.addAsked.done;
        const asked = { text };
        this.addAsked = asked;
        asked.done = (async () => {
            let found = null;
            // the server reads up to 500 letters; more is a note
            if (text.length <= 500)
                try {
                    const response = await fetch(`/api/lookup/detect?q=${encodeURIComponent(text)}`);
                    if (response.ok) found = await response.json();
                } catch {
                    /* the types of one's own are offered */
                }
            if (this.addAsked !== asked) return;
            this.addReadings = readings(text, found);
            this.addPick = 0;
            this.showReadings();
            const [best] = this.addReadings;
            if (!best?.key) return;
            // in the case already: Enter goes to it instead of adding it again
            const there = await this.onGraph(best);
            if (this.addAsked !== asked || !there) return;
            best.there = there;
            this.showReadings();
        })();
        return asked.done;
    },

    // The node (or the card that holds it) of an identifier the case has, or null
    async onGraph(reading) {
        const id = `e:${reading.key}`;
        if (this.cy.getElementById(id).length) return id;
        const mine = this.state.data.manual_nodes.find((n) => n.type === reading.type && n.label === reading.value);
        if (mine) return mine.id;
        try {
            const { matches } = await this.api('graph/search', { q: reading.value });
            return matches.some((m) => m.id === id) ? id : null;
        } catch {
            return null;
        }
    },

    showReadings() {
        this.addList.innerHTML = (this.addReadings || [])
            .map((r, i) => {
                const on = i === this.addPick;
                const shown = r.country
                    ? `${r.shown} · ${r.country}`
                    : !r.own && r.shown !== r.value
                      ? r.shown
                      : r.value;
                const says = r.there ? 'On the graph: go to it' : r.own ? '' : shown;
                return `<button type="button" tabindex="-1" data-reading="${i}" aria-selected="${on}" role="option"
                    class="w-full flex items-center gap-2.5 px-3 py-1.5 text-left ${on ? 'bg-gray-800 text-white' : 'text-gray-300 hover:bg-gray-800'}">
                    <i class="${window.faIcon(attr(iconFor(r.type)))} w-4 text-[13px] text-center text-gray-400 shrink-0" aria-hidden="true"></i>
                    <span class="shrink-0">${esc(typeName(r.type))}</span>
                    <span class="ml-auto truncate text-xs ${r.there ? 'text-purple-300' : 'text-gray-500'}">${esc(says)}</span>
                </button>`;
            })
            .join('');
        this.addList.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' });
    },

    async addTyped() {
        const text = this.addInput.value.trim();
        if (!text) return void this.closeAdd();
        if (!this.addPicked) {
            clearTimeout(this.addTimer);
            const asked = this.recognise(text);
            await asked;
            // changed or closed while it was being recognised
            if (this.addBox.classList.contains('hidden') || this.addInput.value.trim() !== text) return;
        }
        const reading = this.addReadings[this.addPick];
        if (!reading) return;
        const at = this.addAt;
        const from = this.addFrom;
        this.closeAdd();
        if (reading.there) {
            // in the case already: a link to it from where the box was opened
            if (from && from !== reading.there && this.cy.getElementById(reading.there).length)
                this.addLink({ id: newId('l:'), source: from, target: reading.there, label: '' });
            return void this.revealNode(reading.there);
        }
        this.putTyped(reading, at, from);
    },

    // One node of the analyst's own, where the box was, selected (Enter then looks it up)
    putTyped({ type, value }, at, from = null) {
        const letters = [...value];
        const long = letters.length > LABEL_MAX;
        const node = {
            id: newId('m:'),
            type,
            label: long ? letters.slice(0, LABEL_MAX - 1).join('') + '…' : value,
            note: long ? value.slice(0, 5000) : '',
            ...(type === 'url' && /^https?:\/\/\S+$/i.test(value) && value.length <= 2000 ? { url: value } : {}),
        };
        if (from) return void this.addStep(node, from);
        this.addManualNode(node, this.snapToGrid(this.freeSpot(at)));
        this.cy.$(':selected').unselect();
        this.cy.getElementById(node.id).select();
    },

    // -----------------------------------------------------------------------
    // Files dropped on the graph, or pasted
    // -----------------------------------------------------------------------
    watchFiles() {
        const has = (e) => {
            const types = [...(e.dataTransfer?.types || [])];
            return types.includes('Files') || types.includes('text/uri-list') || types.includes('text/plain');
        };
        const ready = () => this.cy && !this.restoring;
        const hint = (on) => this.dropHint.classList.toggle('hidden', !on);
        this.root.addEventListener('dragover', (e) => {
            if (!has(e)) return;
            e.preventDefault(); // or the browser opens the file instead of the page
            e.dataTransfer.dropEffect = ready() ? 'copy' : 'none';
            hint(ready());
        });
        this.root.addEventListener('dragleave', (e) => {
            if (!this.root.contains(e.relatedTarget)) hint(false);
        });
        this.root.addEventListener('drop', (e) => {
            if (!has(e)) return;
            hint(false);
            // text dropped in a field is the field's
            if (e.target.closest?.('input, textarea')) return;
            e.preventDefault();
            if (!ready()) return;
            const at = this.placeOf(e.clientX, e.clientY);
            const files = [...e.dataTransfer.files];
            if (files.length) return void this.addFiles(files, at);
            const link = e.dataTransfer.getData('text/uri-list').split('\n')[0].trim();
            const text = link || e.dataTransfer.getData('text/plain').trim();
            if (text) this.openAdd({ at, text });
        });
        window.addEventListener('paste', (e) => {
            if (!this.keysLive(e)) return;
            const files = [...(e.clipboardData?.files || [])];
            const text = e.clipboardData?.getData('text/plain').trim();
            if (!files.length && !text) return;
            e.preventDefault();
            if (!files.length) return this.openAdd({ text });
            this.addFiles(
                files.map((f, i) => this.named(f, i, files.length)),
                this.pointerPlace()
            );
        });
    },

    // A pasted screenshot has no name of its own
    named(file, i, count) {
        if (file.name && file.name !== 'image.png') return file;
        const stamp = new Date().toLocaleString().replace(/[/:]/g, '-');
        return new File([file], `Screenshot ${stamp}${count > 1 ? ` (${i + 1})` : ''}.png`, { type: file.type });
    },

    // Each file is kept in the case as it is, a result of its own, and drawn where it was
    // dropped; the identifiers in a text file are read. Not undone with Ctrl+Z (its menu deletes it).
    async addFiles(files, at, from = null) {
        const say = (text, kind) => window.showTemporaryNotification?.(text, kind);
        if (files.length > FILES_MAX) return void say(`At most ${FILES_MAX} files at once`, 'error');
        const problems = [];
        const added = [];
        this.modeBar.classList.remove('hidden');
        for (const [i, file] of files.entries()) {
            this.modeBar.textContent = `Adding ${file.name}${files.length > 1 ? ` (${i + 1} of ${files.length})` : ''}…`;
            try {
                if (file.size > FILE_MAX_BYTES) throw new Error('too large (max 50 MB)');
                added.push({ id: await this.saveFile(file), picture: /^image\//.test(file.type) });
            } catch (error) {
                problems.push(`${file.name}: ${error.message}`);
            }
        }
        this.modeBar.classList.add('hidden');
        if (added.length) await this.drawFiles(added, at, from);
        if (problems.length) say(`Not added: ${problems.join('; ')}`, 'error');
        else say(added.length > 1 ? `${added.length} files added to the investigation` : 'Added to the investigation');
    },

    // -> the id of its node
    async saveFile(file) {
        // a folder has no bytes to read
        await file
            .slice(0, 1)
            .arrayBuffer()
            .catch(() => {
                throw new Error('it could not be read (a folder?)');
            });
        const body = new FormData();
        body.append('title', file.name.slice(0, LABEL_MAX));
        body.append('files', file, file.name);
        const response = await fetch(`/api/investigations/${encodeURIComponent(this.investigationId)}/manual`, {
            method: 'POST',
            body,
        });
        const saved = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(saved.detail || `HTTP ${response.status}`);
        return `c:document:${saved.result_id}::0`; // its record's card (cards.py)
    },

    async drawFiles(added, at, from = null) {
        // their places first: the graph then draws them there, side by side (next steps from
        // a node take their places in the tree)
        const spots = [];
        for (const { picture } of added) spots.push(this.freeSpot(at, { w: 288, h: picture ? 240 : 80 }, spots));
        if (!from)
            this.state.change((s) => {
                s.pinned = s.pinned ?? Object.keys(s.positions);
                added.forEach(({ id }, i) => {
                    s.positions[id] = [Math.round(spots[i].x), Math.round(spots[i].y)];
                    s.pinned.push(id);
                });
            });
        // an update that began before they were saved doesn't have them
        while (this.merging) await new Promise((done) => setTimeout(done, 50));
        await this.mergeFresh();
        // the rest of the page shows the new results too
        document.dispatchEvent(
            new CustomEvent('investigation:updated', { detail: { investigationId: this.investigationId } })
        );
        const nodes = this.cy.nodes().filter((n) => added.some((a) => a.id === n.id()));
        if (!nodes.length) return;
        if (from) nodes.forEach((n) => this.addLink({ id: newId('l:'), source: from, target: n.id(), label: '' }));
        this.cy.$(':selected').unselect();
        nodes.select();
    },

    // The nearest place around ``at`` for a node of that size where nothing is
    freeSpot(at, size = { w: 220, h: 64 }, more = []) {
        const around = (p) => ({
            x1: p.x - size.w / 2,
            x2: p.x + size.w / 2,
            y1: p.y - size.h / 2,
            y2: p.y + size.h / 2,
        });
        const taken = [
            ...this.cy
                .nodes()
                .not(OFF)
                .map((n) => box(n, n.position())),
            ...more.map(around),
        ];
        for (let ring = 0; ring < 40; ring++)
            for (let step = 0; step < Math.max(1, ring * 8); step++) {
                const angle = (2 * Math.PI * step) / Math.max(1, ring * 8);
                const p = { x: at.x + ring * 80 * Math.cos(angle), y: at.y + ring * 60 * Math.sin(angle) };
                const b = around(p);
                if (!taken.some((t) => overlaps(t, b))) return p;
            }
        return at;
    },
};
