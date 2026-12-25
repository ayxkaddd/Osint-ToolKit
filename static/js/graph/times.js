// The time bar under the graph (GET .../graph/times): accounts and other records by date above
// the line, breaches below it, the ones that leaked a password in red. A click picks a year (a
// month in a short span), a drag a period: what is from then stands out, the rest steps back.
// Methods of GraphView (view.js).
import { OFF } from './style.js';
import { FONT } from './tiles.js';
import { esc } from './view.js';

const MONTHS_UP_TO = 5; // years: a longer span is drawn by year
const LEFT = 76; // the rows' names
const RIGHT = 8;
const AXIS = 14;
const ROWS_MAX = 300;
const NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const BAR = '#7b87a6';
const LEAKED = '#f87171';

// "2019" -> its first and last day, as "2019-04" and a day are too (no month has a day past 31,
// and only the order counts)
export const spanOf = (date) =>
    date.length === 4
        ? [`${date}-01-01`, `${date}-12-31`]
        : date.length === 7
          ? [`${date}-01`, `${date}-31`]
          : [date, date];

export function binsOf(events) {
    if (!events.length) return { unit: 'year', bins: [] };
    const years = events.map((e) => Number(e.date.slice(0, 4)));
    const [first, last] = [Math.min(...years), Math.max(...years)];
    const bins = [];
    const unit = last - first < MONTHS_UP_TO ? 'month' : 'year';
    for (let y = first; y <= last; y++) {
        if (unit === 'year') bins.push({ from: `${y}-01-01`, to: `${y}-12-31`, label: String(y) });
        else
            NAMES.forEach((name, m) => {
                const month = `${y}-${String(m + 1).padStart(2, '0')}`;
                bins.push({ from: `${month}-01`, to: `${month}-31`, label: `${name} ${y}` });
            });
    }
    // what is known only by its year isn't in any month: "loose", drawn across the year
    for (const b of bins) b.events = [];
    const loose = new Map();
    for (const e of events) {
        const year = e.date.slice(0, 4);
        if (unit === 'month' && e.date.length === 4) loose.set(year, [...(loose.get(year) || []), e]);
        else bins.find((b) => b.from <= spanOf(e.date)[0] && spanOf(e.date)[0] <= b.to)?.events.push(e);
    }
    return { unit, bins, loose };
}

export const within = (event, range) => {
    const [from, to] = spanOf(event.date);
    return from <= range.to && to >= range.from;
};

const counted = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const tally = (events) => {
    const breaches = events.filter((e) => e.kind === 'breach').length;
    const accounts = events.filter((e) => e.kind === 'account').length;
    const rest = events.length - breaches - accounts;
    return [
        accounts && counted(accounts, 'account', 'accounts'),
        breaches && counted(breaches, 'breach', 'breaches'),
        rest && counted(rest, 'other record', 'other records'),
    ]
        .filter(Boolean)
        .join(', ');
};

export const timing = {
    buildTimes() {
        this.times = this.root.querySelector('.graph-times');
        this.timesCanvas = this.times.querySelector('canvas');
        this.timesData = null;
        this.timeRange = null;
        const part = (name) => this.times.querySelector(`[data-times-${name}]`);
        this.timesPart = {
            text: part('text'),
            list: part('list'),
            clear: part('clear'),
            rows: part('rows'),
            tip: part('tip'),
        };
        try {
            this.timesOn = localStorage.getItem('graphTimes') === 'open';
        } catch {
            this.timesOn = false;
        }
        this.times.addEventListener('click', (e) => {
            if (e.target.closest('[data-times-close]')) this.toggleTimes();
            else if (e.target.closest('[data-times-clear]')) this.clearTimes();
            else if (e.target.closest('[data-times-list]')) this.listTimes();
            const reveal = e.target.closest('[data-reveal-node]');
            if (reveal) this.revealNode(reveal.dataset.revealNode);
        });
        const canvas = this.timesCanvas;
        let from = null;
        canvas.addEventListener('pointerdown', (e) => {
            from = this.timeBinAt(e);
            if (from === null) return;
            canvas.setPointerCapture(e.pointerId);
            this.timeWas = this.timeRange;
            this.pickTimes(from, from);
        });
        canvas.addEventListener('pointermove', (e) => {
            const at = this.timeBinAt(e);
            this.showTimeTip(at, e);
            if (from !== null && at !== null) this.pickTimes(from, at);
        });
        canvas.addEventListener('pointerup', () => {
            // a click on the one already picked lets it go
            const [was, now] = [this.timeWas, this.timeRange];
            if (from !== null && was && now && was.from === now.from && was.to === now.to) this.clearTimes();
            from = null;
        });
        canvas.addEventListener('pointercancel', () => (from = null));
        canvas.addEventListener('pointerleave', () => this.timesPart.tip.classList.add('hidden'));
        new ResizeObserver(() => this.drawTimes()).observe(canvas);
        this.placeTimes();
    },

    toggleTimes() {
        this.timesOn = !this.timesOn;
        try {
            localStorage.setItem('graphTimes', this.timesOn ? 'open' : 'closed');
        } catch {
            /* for this page only */
        }
        if (!this.timesOn) this.clearTimes();
        this.placeTimes();
        if (this.timesOn) this.loadTimes();
    },

    timesHeight() {
        return this.timesOn ? this.times.offsetHeight : 0;
    },

    // What sits at the bottom of the graph goes over the bar
    placeTimes() {
        this.times.classList.toggle('hidden', !this.timesOn);
        const button = this.root.querySelector('[data-times-button]');
        button.setAttribute('aria-pressed', String(this.timesOn));
        button.classList.toggle('!text-purple-300', this.timesOn);
        for (const name of ['legend', 'stats', 'minimap', 'mode', 'summary'])
            this.root.querySelector(`.graph-${name}`).style.marginBottom = this.timesOn ? '132px' : '';
        this.fitTimes();
    },

    // Beside the side panel, not under it
    fitTimes() {
        const open = !this.panel.classList.contains('hidden');
        this.times.style.right = open ? `${this.panel.offsetWidth}px` : '';
    },

    async loadTimes() {
        if (!this.timesOn || !this.cy) return;
        const request = (this.timesRequest = (this.timesRequest || 0) + 1);
        try {
            const data = await this.api('graph/times');
            if (request !== this.timesRequest) return;
            this.timesData = { ...data, ...binsOf(data.events) };
        } catch (error) {
            if (request === this.timesRequest && !this.timesData)
                this.timesPart.text.textContent = `The dates could not be loaded (${error.message})`;
            return;
        }
        this.applyTimes();
        this.sayTimes();
        this.drawTimes();
    },

    // -- picking a period --

    timeBinAt(e) {
        const n = this.timesData?.bins.length;
        if (!n) return null;
        const box = this.timesCanvas.getBoundingClientRect();
        const at = Math.floor(((e.clientX - box.left - LEFT) / (box.width - LEFT - RIGHT)) * n);
        return Math.min(n - 1, Math.max(0, at));
    },

    pickTimes(a, b) {
        const bins = this.timesData.bins;
        const [from, to] = [bins[Math.min(a, b)], bins[Math.max(a, b)]];
        if (this.timeRange?.from === from.from && this.timeRange.to === to.to) return;
        this.timeRange = {
            from: from.from,
            to: to.to,
            label: from === to ? from.label : `${from.label} to ${to.label}`,
        };
        this.applyTimes();
        this.sayTimes();
        this.drawTimes();
    },

    clearTimes() {
        if (!this.timeRange) return false;
        this.timeRange = null;
        this.applyTimes();
        this.sayTimes();
        this.drawTimes();
        return true;
    },

    timeEvents() {
        const range = this.timeRange;
        return range && this.timesData ? this.timesData.events.filter((e) => within(e, range)) : [];
    },

    // What is from the period, and the way to it; only what changes is restyled
    applyTimes() {
        if (!this.cy) return;
        if (!this.timeRange || !this.timesData) {
            this.cy.batch(() => this.cy.elements('.time-dim').removeClass('time-dim'));
            return;
        }
        const keep = new Set();
        const folded = new Set();
        for (const e of this.timeEvents()) {
            const n = this.cy.getElementById(e.id);
            if (n.length && !n.is(OFF)) keep.add(e.id);
            else folded.add(`${e.home}|${e.kind}`);
        }
        this.timeFolded = this.timeEvents().filter((e) => !keep.has(e.id)).length;
        // the lists the others are folded in
        this.cy.nodes('[kind = "group"][card]').forEach((g) => {
            if (folded.has(`${g.data('owner')}|${g.data('card')}`)) keep.add(g.id());
        });
        const { parentOf } = this.fullTree();
        for (const id of [...keep])
            for (let up = parentOf.get(id); up && !keep.has(up); up = parentOf.get(up)) keep.add(up);
        this.cy.batch(() => {
            const mark = (el, dim) => el.hasClass('time-dim') !== dim && el.toggleClass('time-dim', dim);
            this.cy.nodes().forEach((n) => void mark(n, !keep.has(n.id())));
            this.cy.edges().forEach((e) => void mark(e, !keep.has(e.data('source')) || !keep.has(e.data('target'))));
        });
    },

    sayTimes() {
        const { text, list, clear, rows } = this.timesPart;
        const events = this.timeEvents();
        const data = this.timesData;
        if (this.timeRange)
            text.textContent = `${this.timeRange.label}: ${tally(events) || 'nothing'}${this.timeFolded ? ` (${this.timeFolded} folded on the graph)` : ''}`;
        else if (data?.events.length)
            text.textContent = `${counted(data.events.length, 'record has', 'records have')} a date${data.undated ? `, ${data.undated} ${data.undated === 1 ? 'has' : 'have'} none` : ''}. Click or drag to pick a period.`;
        else text.textContent = 'No record in this case has a date yet.';
        list.classList.toggle('hidden', !events.length);
        clear.classList.toggle('hidden', !this.timeRange);
        if (!events.length) rows.classList.add('hidden');
        if (!rows.classList.contains('hidden')) this.renderTimeRows(events);
    },

    listTimes() {
        const rows = this.timesPart.rows;
        rows.classList.toggle('hidden');
        if (!rows.classList.contains('hidden')) this.renderTimeRows(this.timeEvents());
    },

    renderTimeRows(events) {
        const what = (e) =>
            e.made
                ? 'account made'
                : { breach: e.password ? 'breach, password leaked' : 'breach', account: 'account' }[e.kind] || e.kind;
        this.timesPart.rows.innerHTML =
            events
                .slice(0, ROWS_MAX)
                .map(
                    (e) =>
                        `<button type="button" data-reveal-node="${window.escapeAttr(e.id)}" class="w-full flex items-baseline gap-3 px-1.5 py-1 rounded-md text-left hover:bg-gray-800" title="Show it on the graph"><span class="w-20 shrink-0 text-gray-500 tabular-nums">${esc(e.date)}</span><span class="min-w-0 flex-1 truncate text-gray-200">${esc(e.title)}</span><span class="shrink-0 ${e.password ? 'text-red-300' : 'text-gray-500'}">${esc(what(e))}</span></button>`
                )
                .join('') +
            (events.length > ROWS_MAX
                ? `<p class="px-1.5 py-1 text-gray-500">and ${events.length - ROWS_MAX} more</p>`
                : '');
    },

    // -- drawing --

    showTimeTip(at, e) {
        const tip = this.timesPart.tip;
        const data = this.timesData;
        tip.classList.toggle('hidden', at === null);
        if (at === null) return;
        const bin = data.bins[at];
        const loose = data.loose?.get(bin.from.slice(0, 4)) || [];
        tip.textContent = `${bin.label}: ${tally(bin.events) || 'nothing'}${loose.length ? ` · sometime in ${bin.from.slice(0, 4)}: ${tally(loose)}` : ''}`;
        const x = e.clientX - this.times.getBoundingClientRect().left;
        tip.style.left = `${Math.max(4, Math.min(x + 8, this.times.clientWidth - tip.offsetWidth - 4))}px`;
    },

    drawTimes() {
        if (!this.timesOn) return;
        const ctx = this.canvasFor(this.timesCanvas);
        const data = this.timesData;
        if (!data?.bins.length) return;
        const W = this.timesCanvas.clientWidth;
        const H = this.timesCanvas.clientHeight - AXIS;
        const step = (W - LEFT - RIGHT) / data.bins.length;
        const below = (e) => e.kind === 'breach';
        const loose = [...(data.loose?.entries() || [])];
        const count = (rows, side) => rows.filter((e) => below(e) === side).length;
        const all = [...data.bins.map((b) => b.events), ...loose.map(([, rows]) => rows)];
        // one scale for both sides, the line where their highest bars leave it
        const [up, down] = [false, true].map((side) => Math.max(1, ...all.map((rows) => count(rows, side))));
        const unit = (H - 8) / (up + down);
        const line = 4 + up * unit;
        const high = (n) => (n ? Math.max(2, n * unit - 1) : 0);
        const bars = (rows, x, w, alpha) => {
            ctx.globalAlpha = alpha;
            ctx.fillStyle = BAR;
            const top = high(count(rows, false));
            const breaches = rows.filter(below);
            const leaked = high(breaches.filter((e) => e.password).length);
            const rest = high(breaches.filter((e) => !e.password).length);
            const bar = (y, h, corners) => {
                if (!h) return;
                ctx.beginPath();
                ctx.roundRect(
                    x,
                    y,
                    w,
                    h,
                    corners.map((r) => Math.min(r, h, w / 2))
                );
                ctx.fill();
            };
            bar(line - 1 - top, top, [3, 3, 0, 0]);
            bar(line + 1 + leaked + (leaked && rest ? 1 : 0), rest, [0, 0, 3, 3]);
            ctx.fillStyle = LEAKED;
            bar(line + 1, leaked, rest ? [0, 0, 0, 0] : [0, 0, 3, 3]);
            ctx.globalAlpha = 1;
        };
        const range = this.timeRange;
        const picked = data.bins.map((b) => !range || (b.from >= range.from && b.to <= range.to));
        if (range) {
            const a = picked.indexOf(true);
            ctx.fillStyle = 'rgba(168, 85, 247, 0.14)';
            ctx.fillRect(LEFT + a * step, 0, (picked.lastIndexOf(true) - a + 1) * step, H);
        }
        // known by their year only: faint, across it
        for (const [year, rows] of loose) {
            const a = data.bins.findIndex((b) => b.from.startsWith(year));
            bars(rows, LEFT + a * step + 1, step * 12 - 2, 0.25);
        }
        const wide = Math.max(1, Math.min(step - 2, 24));
        data.bins.forEach((b, i) => bars(b.events, LEFT + i * step + (step - wide) / 2, wide, picked[i] ? 1 : 0.35));
        ctx.fillStyle = '#3a3d4d';
        ctx.fillRect(LEFT, line - 0.5, W - LEFT - RIGHT, 1);
        // words: the two sides, and the years as far apart as they fit
        ctx.font = `10px ${FONT}`;
        ctx.fillStyle = '#9a9db2';
        ctx.textBaseline = 'middle';
        ctx.fillText(
            data.events.some((e) => !below(e) && e.kind !== 'account') ? 'Records' : 'Accounts',
            0,
            Math.max(6, line - 10)
        );
        ctx.fillText('Breaches', 0, Math.min(H - 5, line + 10));
        let end = 0;
        data.bins.forEach((b, i) => {
            if (data.unit === 'month' && !b.from.endsWith('-01-01')) return;
            const x = LEFT + i * step + (data.unit === 'year' ? step / 2 - 12 : 2);
            if (x < end) return;
            end = x + 34;
            ctx.fillText(b.from.slice(0, 4), x, H + AXIS / 2 + 1);
        });
    },
};
