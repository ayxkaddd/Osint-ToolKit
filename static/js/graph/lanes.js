// What the tree layout draws besides nodes (layout.js ``decor``): under the graph, the dots and
// the case's card with its links to the starting points; over it, the nodes' cards (tiles.js)
// and, zoomed far out, a summary of each tree ("jdoe · 34 accounts · 6 breaches"), when the nodes are too small to read.
// Methods of GraphView (view.js).
import { GRID } from './layout.js';
import { CARD_KINDS } from './style.js';
import { drawTile, FONT } from './tiles.js';

// Under this zoom the trees are summed up
const SUMMARY_ZOOM = 0.2;
const LINE = '#4b4f68';

// The triangle at the end of a link: [tip, one corner, the other]
export function arrowHead(from, to, size = 7) {
    const angle = Math.atan2(to.y - from.y, to.x - from.x);
    const corner = (turn) => ({
        x: to.x - size * Math.cos(angle + turn),
        y: to.y - size * Math.sin(angle + turn),
    });
    return [to, corner(0.45), corner(-0.45)];
}

export const laning = {
    buildLanes() {
        this.under = this.root.querySelector('.graph-under');
        this.over = this.root.querySelector('.graph-over');
    },

    // once per frame, whatever asked for it
    scheduleLanes() {
        if (this.lanesFrame) return;
        this.lanesFrame = requestAnimationFrame(() => {
            this.lanesFrame = null;
            this.drawLanes();
        });
    },

    // Drawn in the same frame as the graph (Cytoscape's "render": something moved, changed or was
    // restyled), so the cards never lag behind their links
    syncLanes() {
        this.drawLanes();
    },

    canvasFor(canvas) {
        const ratio = window.devicePixelRatio || 1;
        const w = canvas.clientWidth;
        const h = canvas.clientHeight;
        if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
            canvas.width = Math.round(w * ratio);
            canvas.height = Math.round(h * ratio);
        }
        const ctx = canvas.getContext('2d');
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.clearRect(0, 0, w, h);
        return ctx;
    },

    // Dots, moving and scaling with the graph; zoomed out, every second one, then every fourth
    drawGrid(ctx, zoom, pan) {
        const w = this.under.clientWidth;
        const h = this.under.clientHeight;
        let step = GRID * zoom;
        while (step < 20) step *= 2;
        const size = zoom > 1.4 ? 2 : 1.4;
        ctx.fillStyle = 'rgba(110, 113, 137, 0.32)';
        for (let x = ((pan.x % step) + step) % step; x < w; x += step)
            for (let y = ((pan.y % step) + step) % step; y < h; y += step) ctx.fillRect(x, y, size, size);
    },

    drawLanes() {
        if (!this.cy || !this.under) return;
        const under = this.canvasFor(this.under);
        const over = this.canvasFor(this.over);
        const zoom = this.cy.zoom();
        const pan = this.cy.pan();
        this.drawGrid(under, zoom, pan);
        const view = {
            x1: -pan.x / zoom,
            y1: -pan.y / zoom,
            x2: (this.under.clientWidth - pan.x) / zoom,
            y2: (this.under.clientHeight - pan.y) / zoom,
        };
        this.drawPeople(under, { zoom, pan, view });
        const decor = this.decor;
        if (decor) this.drawDecor(under, { decor, zoom, pan, view });
        // the cards, in the graph's own coordinates
        over.save();
        over.translate(pan.x, pan.y);
        over.scale(zoom, zoom);
        this.drawTiles(over, zoom, view);
        over.restore();
        // far out: each tree summed up over it
        if (decor && zoom < SUMMARY_ZOOM) {
            const to = { sx: (x) => x * zoom + pan.x, sy: (y) => y * zoom + pan.y, zoom };
            for (const u of decor.units)
                if (u.x2 >= view.x1 && u.x1 <= view.x2 && u.y2 >= view.y1 && u.y1 <= view.y2)
                    this.drawSummary(over, u, to);
        }
    },

    // The case's card left of several starting points, and its link to each, on ``under`` (the
    // screen's, or an exported picture's)
    drawDecor(under, { decor, zoom, pan, view }) {
        const at = decor.case;
        if (!at || !this.caseTile) return;
        const sx = (x) => x * zoom + pan.x;
        const sy = (y) => y * zoom + pan.y;
        under.strokeStyle = under.fillStyle = LINE;
        under.lineWidth = Math.max(0.8, 1.2 * zoom);
        for (const [from, to] of this.caseLinks(at)) {
            const low = Math.max(from.y, to.y);
            const high = Math.min(from.y, to.y);
            if (to.x < view.x1 || from.x > view.x2 || low < view.y1 || high > view.y2) continue;
            under.beginPath();
            under.moveTo(sx(from.x), sy(from.y));
            under.lineTo(sx(to.x), sy(to.y));
            under.stroke();
            const [tip, a, b] = arrowHead(from, to);
            under.beginPath();
            under.moveTo(sx(tip.x), sy(tip.y));
            under.lineTo(sx(a.x), sy(a.y));
            under.lineTo(sx(b.x), sy(b.y));
            under.fill();
        }
        if (at.x2 < view.x1 || at.x1 > view.x2 || at.y2 < view.y1 || at.y1 > view.y2) return;
        under.save();
        under.translate(sx(at.x1), sy(at.y1));
        under.scale(zoom, zoom);
        drawTile(under, this.caseTile, { zoom });
        under.restore();
    },

    // From the case's card to each starting point on screen: [[from, to]]
    caseLinks(at) {
        const from = { x: at.x2, y: (at.y1 + at.y2) / 2 };
        return at.roots
            .map((id) => this.cy.getElementById(id))
            .filter((n) => n.length && !n.is('.is-hidden, .filtered, .unfocused'))
            .map((n) => [from, { x: n.position('x') - n.width() / 2, y: n.position('y') }]);
    },

    // "jdoe@mail.com · 34 accounts · 6 breaches (2 passwords) · 12 identifiers · 5 to look up"
    drawSummary(ctx, unit, { sx, sy, zoom }) {
        const kinds = new Map();
        let identifiers = 0;
        let passwords = 0;
        let leads = 0;
        for (const id of unit.nodes) {
            const n = this.cy.getElementById(id);
            if (!n.length || n.is('.is-hidden, .filtered, .unfocused')) continue;
            const d = n.data();
            if (d.kind === 'card') {
                kinds.set(d.card, (kinds.get(d.card) || 0) + 1);
                if (d.card === 'breach' && d.flags?.includes('password')) passwords += 1;
            } else if (d.kind === 'group' && d.open) continue;
            else if (d.kind === 'group' && d.card) kinds.set(d.card, (kinds.get(d.card) || 0) + d.count);
            else if (d.kind === 'group') identifiers += d.count;
            else if (d.kind === 'identifier' && !unit.roots.includes(id)) identifiers += 1;
            if (d.kind === 'identifier' && d.lead === 'open') leads += 1;
        }
        const name = (id) => {
            const d = this.cy.getElementById(id).data() || {};
            return String(d.display || d.value || d.title || (d.label || '').split('\n')[0] || id);
        };
        const title = name(unit.roots[0]);
        const parts = [...kinds.entries()]
            .sort((a, b) => b[1] - a[1])
            .map(([kind, n]) => {
                const word = (CARD_KINDS[kind]?.plural || kind).toLowerCase();
                return `${n} ${n === 1 ? (CARD_KINDS[kind]?.label || kind).toLowerCase() : word}${kind === 'breach' && passwords ? ` (${passwords} with a password)` : ''}`;
            });
        if (identifiers) parts.push(`${identifiers} identifier${identifiers === 1 ? '' : 's'}`);
        if (leads) parts.push(`${leads} to look up`);

        const x = sx(unit.x1);
        const y = sy(unit.y1);
        const w = (unit.x2 - unit.x1) * zoom;
        const h = (unit.y2 - unit.y1) * zoom;
        if (w < 40 || h < 16) return;
        ctx.beginPath();
        ctx.roundRect(x, y, w, h, 10);
        ctx.fillStyle = 'rgba(15, 16, 23, 0.78)';
        ctx.fill();
        ctx.strokeStyle = LINE;
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.save();
        ctx.beginPath();
        ctx.rect(x + 8, y, w - 16, h);
        ctx.clip();
        ctx.textBaseline = 'top';
        ctx.fillStyle = '#ffffff';
        ctx.font = `600 13px ${FONT}`;
        ctx.fillText(title, x + 10, y + 8);
        ctx.font = `11px ${FONT}`;
        ctx.fillStyle = '#c2c4d2';
        // as many lines as the box has room for
        let line = '';
        let at = y + 28;
        for (const part of parts) {
            const next = line ? `${line} · ${part}` : part;
            if (ctx.measureText(next).width > w - 20 && line) {
                if (at + 14 > y + h) break;
                ctx.fillText(line, x + 10, at);
                at += 15;
                line = part;
            } else line = next;
        }
        if (line && at + 12 <= y + h) ctx.fillText(line, x + 10, at);
        ctx.restore();
    },
};
