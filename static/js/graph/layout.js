// Tree layout: left to right, like osintframework.com. What was looked up on the left,
// the cards found for it (accounts, breaches...) one column right, what each card holds
// beyond it, each as tall as its card (tiles.js). Cytoscape only moves nodes.
//
// The graph isn't a tree (an identifier can be in two records), so each node hangs under
// its home (the server's ``home``), or else the first node that reaches it from the roots;
// its other links are "cross" links, drawn dashed. Links the analyst drew only place
// their own nodes.

import { OFF } from './style.js';

// The background's dots and snapping (snap.js) are this far apart
export const GRID = 32;
const COLUMN = GRID * 9;
const ROW = GRID * 2;

// The order of a node's children (and of the trees), the same however and whenever
// they were drawn, so a reload or a new branch never reorders rows: the server's order
// (``rank``: the records that say most first, then what they hold), then groups, "+N
// more", what the analyst added, and lookups still running last
const KIND_RANK = { identifier: 0, card: 0, fact: 0, lookup: 0, manual: 1, group: 2, more: 3, pending: 5 };
const sortKey = (node) => {
    const d = node.data();
    const when =
        d.kind === 'lookup'
            ? (d.runs?.[d.runs.length - 1]?.timestamp ?? d.timestamp ?? '')
            : d.kind === 'pending'
              ? '9999'
              : (d.first_seen ?? '');
    const rank = d.rank ?? (KIND_RANK[d.kind] ?? 9) * 1_000_000;
    return [rank, String(when), String(d.value ?? d.key ?? d.offset ?? node.id())];
};
const byOrder = (a, b) => {
    const x = sortKey(a);
    const y = sortKey(b);
    if (x[0] !== y[0]) return x[0] - y[0];
    if (x[1] !== y[1]) return x[1] < y[1] ? -1 : 1;
    return x[2] < y[2] ? -1 : x[2] > y[2] ? 1 : 0;
};

// A link the tree follows: found, searched, follow-ups; a drawn link only to a drawn node
const treeEdge = (edge) => edge.data('kind') !== 'manual' || edge.target().data('kind') === 'manual';

// Which node each of ``nodes`` hangs under, taking only links between them. An identifier
// found by several lookups hangs under its home (the lookup that found it first, or a
// group of it) whenever that is drawn, so lookups run later don't move it.
export function spanningTree(nodes) {
    const inside = new Set(nodes.map((n) => n.id()));
    const parentOf = new Map();
    const childrenOf = new Map();
    const seen = new Set();
    const waiting = new Map(); // child id -> the first node that reached it, if its home never does

    // the node a group (or a group's "+N more") stands in for
    const ownerOf = (node) => {
        const d = node.data();
        // a section is a node of the tree itself: what is in it hangs under it
        if (d.kind === 'group') return d.section ? node.id() : d.owner;
        if (d.kind === 'more') {
            const of = node.cy().getElementById(d.of);
            return of.data('kind') === 'group' ? of.data('owner') : d.of;
        }
        return node.id();
    };
    const isHome = (parent, child) => !child.data('home') || ownerOf(parent) === child.data('home');
    const homeDrawn = (child) =>
        !!child.data('home') &&
        child
            .incomers('edge')
            .filter(treeEdge)
            .sources()
            .some((src) => inside.has(src.id()) && isHome(src, child));
    const attach = (child, parent) => {
        seen.add(child.id());
        waiting.delete(child.id());
        parentOf.set(child.id(), parent.id());
        if (!childrenOf.has(parent.id())) childrenOf.set(parent.id(), []);
        childrenOf.get(parent.id()).push(child.id());
    };

    const walk = (starts) => {
        let frontier = starts.filter((n) => !seen.has(n.id()));
        frontier.forEach((n) => seen.add(n.id()));
        while (frontier.length) {
            const next = [];
            for (const node of frontier) {
                node.outgoers('edge')
                    .filter(treeEdge)
                    .targets()
                    .filter((child) => inside.has(child.id()) && !seen.has(child.id()))
                    .sort(byOrder)
                    .forEach((child) => {
                        if (!isHome(node, child) && homeDrawn(child)) {
                            if (!waiting.has(child.id())) waiting.set(child.id(), node);
                            return;
                        }
                        attach(child, node);
                        next.push(child);
                    });
            }
            frontier = next;
        }
        // a home that is never reached (a loop of lookups): the first node that reached it
        for (const [id, parent] of [...waiting]) {
            if (seen.has(id)) continue;
            const child = parent.cy().getElementById(id);
            attach(child, parent);
            walk([child]);
        }
    };

    const hasParent = (n) =>
        n
            .incomers('edge')
            .filter(treeEdge)
            .sources()
            .some((src) => inside.has(src.id()));
    const roots = nodes.filter((n) => n.data('root') || !hasParent(n)).sort(byOrder);
    walk(roots.toArray());
    const topLevel = roots.toArray().filter((n) => !parentOf.has(n.id()));
    // whatever is left (loops with no way in) starts its own tree
    for (const node of nodes.sort(byOrder).toArray()) {
        if (!seen.has(node.id())) {
            topLevel.push(node);
            walk([node]);
        }
    }
    return { parentOf, childrenOf, topLevel };
}

// ---------------------------------------------------------------------------
// The tree, laid out to fill the screen, not one tall column:
// - a node's children go in the column to its right, the first level with it; many
//   children with nothing under them (accounts, breach records) fill a grid, row by row,
//   so a new one takes the next free cell and nothing else moves;
// - a branch goes as high as the outline of the ones above it lets it, so what hangs under one
//   child leaves no hole under it; the gap a parent's links are in stays free;
// - the children are in lanes by kind (accounts, breaches, identifiers...), each with a
//   heading when there are several;
// - separate trees that something links (a password, an identifier in both) are one
//   cluster, framed and labelled with what links them;
// - the trees and clusters are packed side by side into columns, as wide as the graph is
//   tall, each into the shortest column so far.
// Headings, frames, the grids' links and the summaries shown zoomed out are drawn under
// the graph (lanes.js) from ``decor``.
// ---------------------------------------------------------------------------
const LANE = 72; // from a node's right edge to its children's left edge: the links are in it
const BETWEEN = 14; // between two cards, one over the other or side by side
const GRID_MIN = 5; // this many children with nothing under them, in a row: a grid
const GRID_COLS = 4;
const TILE = 272; // a card's width (tiles.js)
const HEAD = GRID - 4; // a lane's or a cluster's heading
const GAP = GRID * 2; // between trees, and between the packed columns
const BUS = GRID; // above branches in columns: the line joining them
const WRAP = GRID * 80; // branches taller than this together go in columns

const moveBus = (bus, at) => ({
    ...bus,
    y: bus.y + at.y,
    columns: bus.columns.map((c) => ({
        x: c.x + at.x,
        ticks: c.ticks.map((t) => ({ ...t, x: t.x + at.x, y: t.y + at.y })),
    })),
});

// The outline of what is placed: how high and how low it reaches in each 16 px of width
const SLICE = 16;
class Outline {
    constructor() {
        this.slices = new Map(); // slice -> [top, bottom]
    }

    add(x1, x2, y1, y2) {
        for (let i = Math.floor(x1 / SLICE); i * SLICE < x2; i++) {
            const s = this.slices.get(i);
            if (!s) this.slices.set(i, [y1, y2]);
            else {
                s[0] = Math.min(s[0], y1);
                s[1] = Math.max(s[1], y2);
            }
        }
    }

    join(other) {
        other.slices.forEach(([y1, y2], i) => this.add(i * SLICE, (i + 1) * SLICE, y1, y2));
    }

    moved(dx, dy) {
        const out = new Outline();
        this.slices.forEach(([y1, y2], i) => out.add(i * SLICE + dx, (i + 1) * SLICE + dx, y1 + dy, y2 + dy));
        return out;
    }

    // How far down ``other`` must go to be under all of this
    room(other) {
        let y = -Infinity;
        other.slices.forEach(([top], i) => {
            const s = this.slices.get(i);
            if (s) y = Math.max(y, s[1] - top);
        });
        return Number.isFinite(y) ? y : 0;
    }

    top() {
        return Math.min(...[...this.slices.values()].map((s) => s[0]));
    }

    bottom() {
        return Math.max(...[...this.slices.values()].map((s) => s[1]));
    }

    right() {
        return (Math.max(...this.slices.keys()) + 1) * SLICE;
    }
}

// The lane a child goes in, in this order
const LANES = ['account', 'person', 'breach', 'registration', 'network', 'place', 'document', 'record', 'mention'];
const laneOf = (node) => {
    const d = node.data();
    if (d.kind === 'card') return d.card;
    if (d.kind === 'group') return d.section ? 'sections' : d.card || 'identifiers';
    if (d.kind === 'more') return laneOf(node.cy().getElementById(d.of));
    if (d.kind === 'fact') return 'facts';
    if (d.kind === 'lookup' || d.kind === 'pending') return 'lookups';
    return 'identifiers';
};
const laneRank = (lane) => {
    const i = LANES.indexOf(lane);
    return i >= 0 ? i : ({ sections: -1, identifiers: 20, facts: 21, lookups: 22 }[lane] ?? 30);
};

// A node's size: its card's (tiles.js)
const sizeOf = (node) => ({ w: node.data('w') || 200, h: node.data('h') || 52 });
const widthOf = (node) => sizeOf(node).w;

// Positions for the nodes on screen; ``parentOf`` is over every node, shown or hidden
// (what folds or hides with a node); ``decor``: lanes, grids and clusters (lanes.js).
// ``whole``: spanningTree(cy.nodes()) when the caller has it already
export function treeLayout(cy, whole = null) {
    // not ':visible': Cytoscape counts a clear node as not visible, and new nodes start clear
    const visible = cy.nodes().not(OFF);
    const everything = visible.length === cy.nodes().length;
    const { parentOf, childrenOf, topLevel } = everything && whole ? whole : spanningTree(visible);
    const node = (id) => cy.getElementById(id);
    const inGrid = new Set();

    // Childless cards in a grid: each goes in the column that is shortest so far, so cards of
    // any height leave no holes and a new one moves nothing. ``at``: their centres, from the
    // grid's left edge and its first card's centre
    const gridOf = (run) => {
        const sizes = run.map(sizeOf);
        const cell = Math.max(...sizes.map((s) => s.w));
        // lines of a list: longer columns than cards
        const rows = run.every((k) => k.data('row'));
        const cols = Math.min(GRID_COLS, Math.ceil(run.length / (rows ? 10 : 3)));
        const gap = rows ? 5 : BETWEEN;
        const tops = Array(cols).fill(0);
        const middle = sizes[0].h / 2;
        const at = sizes.map(({ w, h }) => {
            const col = tops.indexOf(Math.min(...tops));
            const y = tops[col] + h / 2 - middle;
            tops[col] += h + gap;
            return { x: col * (cell + BETWEEN) + w / 2, y };
        });
        const tall = Math.max(...tops) - gap;
        return {
            run,
            at,
            up: middle + BETWEEN / 2 + 8,
            down: tall - middle + BETWEEN / 2 + 8,
            w: cols * (cell + BETWEEN) - BETWEEN,
        };
    };

    // A subtree, relative to its root at (0, 0): where each node goes, its outline, how far it
    // reaches up and down and right, and its decor
    const block = (id) => {
        const own = sizeOf(node(id));
        const pos = new Map([[id, { x: 0, y: 0 }]]);
        const decor = { lanes: [], grids: [], buses: [] };
        const outline = new Outline();
        outline.add(-own.w / 2, own.w / 2, -own.h / 2 - BETWEEN / 2, own.h / 2 + BETWEEN / 2);
        const kids = (childrenOf.get(id) || []).map(node);
        const whole = () => ({
            pos,
            decor,
            outline,
            up: -outline.top(),
            down: outline.bottom(),
            right: outline.right(),
        });
        if (!kids.length) return whole();

        // the children's left edge: a link runs from the right edge to it, over nothing
        const x0 = own.w / 2 + LANE;
        const lanes = new Map();
        kids.forEach((k) => {
            const lane = laneOf(k);
            if (!lanes.has(lane)) lanes.set(lane, []);
            lanes.get(lane).push(k);
        });
        const ordered = [...lanes.entries()].sort((a, b) => laneRank(a[0]) - laneRank(b[0]));
        const headed = ordered.length > 1 && kids.length > GRID_MIN;

        // what is placed one under another: subtrees, and grids of children with nothing under
        // them; each with its left edge at 0 and its root (or a grid's first card) level with 0
        const items = [];
        for (const [lane, members] of ordered) {
            const first = items.length;
            let i = 0;
            while (i < members.length) {
                let j = i;
                while (j < members.length && !(childrenOf.get(members[j].id()) || []).length) j++;
                if (j - i >= GRID_MIN) {
                    const grid = gridOf(members.slice(i, j));
                    const shape = new Outline();
                    shape.add(-8, grid.w + 8, -grid.up, grid.down);
                    items.push({ ...grid, outline: shape });
                    i = j;
                } else {
                    const sub = block(members[i].id());
                    const half = widthOf(members[i]) / 2;
                    items.push({
                        node: members[i],
                        sub,
                        half,
                        w: half + sub.right,
                        outline: sub.outline.moved(half, 0),
                    });
                    i += 1;
                }
            }
            if (headed) {
                // the lane's heading, over its first item
                const it = items[first];
                const over = it.run ? -it.up : -sizeOf(it.node).h / 2 - BETWEEN / 2;
                it.heading = { lane, count: members.length, y: over - HEAD / 2 + 2 };
                it.outline = it.outline.moved(0, 0);
                it.outline.add(0, TILE, over - HEAD, over);
            }
        }

        // an item with its left edge at x, level with y
        const place = (item, x, y, bused) => {
            if (item.heading) {
                const { lane, count, y: up } = item.heading;
                decor.lanes.push({ x: x + 2, y: y + up, lane, count });
            }
            if (item.run) {
                item.run.forEach((k, n) => {
                    pos.set(k.id(), { x: x + item.at[n].x, y: y + item.at[n].y });
                    inGrid.add(k.id());
                });
                decor.grids.push({
                    from: bused ? null : id,
                    x1: x - 8,
                    x2: x + item.w + 8,
                    y1: y - item.up + BETWEEN / 2,
                    y2: y + item.down - BETWEEN / 2,
                });
            } else {
                const at = { x: x + item.half, y };
                item.sub.pos.forEach((p, k) => pos.set(k, { x: p.x + at.x, y: p.y + at.y }));
                const d = item.sub.decor;
                d.lanes.forEach((l) => decor.lanes.push({ ...l, x: l.x + at.x, y: l.y + at.y }));
                d.grids.forEach((g) =>
                    decor.grids.push({ ...g, x1: g.x1 + at.x, x2: g.x2 + at.x, y1: g.y1 + at.y, y2: g.y2 + at.y })
                );
                d.buses.forEach((b) => decor.buses.push(moveBus(b, at)));
                if (bused) inGrid.add(item.node.id());
            }
            outline.join(item.outline.moved(x, y));
        };

        // one column: the first child level with its parent, each next one as high as the
        // outlines let it (a card fits beside what hangs under the one above it)
        const stacked = new Outline();
        const ys = items.map((it, n) => {
            const shape = it.outline.moved(x0, 0);
            const y = n ? stacked.room(shape) : 0;
            stacked.join(shape.moved(0, y));
            return y;
        });
        if (items.length < 3 || stacked.bottom() - stacked.top() <= WRAP) {
            items.forEach((it, n) => place(it, x0, ys[n], false));
            // the links from the parent to them take the gap: nothing else goes in it
            outline.add(own.w / 2, x0, Math.min(...ys) - 4, Math.max(...ys) + 4);
            return whole();
        }

        // many branches: in columns side by side, joined by a bus (lanes.js), each column
        // filled in order up to a height that makes them about 16:10
        const top = -own.h / 2;
        const size = (it) => ({ up: -it.outline.top(), h: it.outline.bottom() - it.outline.top() });
        const area = items.reduce((sum, it) => sum + (it.w + GAP) * size(it).h, 0);
        const target = Math.max(...items.map((it) => size(it).h), Math.sqrt(area / 1.6));
        const columns = [];
        items.forEach((it) => {
            let col = columns[columns.length - 1];
            if (!col || (col.h && col.h + size(it).h > target)) {
                col = { h: 0, w: 0, items: [] };
                columns.push(col);
            }
            col.items.push(it);
            col.h += size(it).h;
            col.w = Math.max(col.w, it.w);
        });
        const bus = { from: id, y: top + BUS / 2, columns: [] };
        let cx = x0;
        columns.forEach((col) => {
            let at = top + BUS;
            const ticks = [];
            col.items.forEach((it) => {
                const { up, h } = size(it);
                place(it, cx, at + up, true);
                ticks.push({ y: at + up, x: it.run ? cx - 8 : cx, node: it.node?.id() });
                at += h;
            });
            bus.columns.push({ x: cx - GRID, ticks });
            outline.add(cx - GRID - 4, cx, top, ticks[ticks.length - 1].y + 4);
            cx += col.w + GAP;
        });
        outline.add(own.w / 2, bus.columns[columns.length - 1].x, top, top + BUS);
        decor.buses.push(bus);
        return whole();
    };

    // -- separate trees: clusters of the ones something links, then packed in columns --
    const treeOf = new Map();
    const blocks = topLevel.map((root, t) => {
        const b = block(root.id());
        b.pos.forEach((_, id) => treeOf.set(id, t));
        return { ...b, root, t };
    });
    const unionOf = blocks.map((_, t) => t);
    const find = (t) => (unionOf[t] === t ? t : (unionOf[t] = find(unionOf[t])));
    const links = new Map(); // cluster -> what links its trees
    const linkers = []; // [tree, the node that links it to another tree]
    cy.edges()
        .not(OFF)
        .forEach((e) => {
            const a = treeOf.get(e.source().id());
            const b = treeOf.get(e.target().id());
            if (a === undefined || b === undefined || a === b) return;
            unionOf[find(a)] = find(b);
            const linker = [e.target(), e.source()].find((n) => ['fact', 'identifier'].includes(n.data('kind')));
            if (linker) linkers.push([a, linker]);
        });
    linkers.forEach(([a, n]) => {
        {
            const root = find(a);
            if (!links.has(root)) links.set(root, new Map());
            const label =
                n.data('kind') === 'fact'
                    ? `${n.data('name')} ${n.data('label')}`
                    : String(n.data('display') || n.data('value'));
            // a short username, a name, an IP: says little on its own (graph.py _assess_links)
            const weak = n.data('link') === 'weak';
            links.get(root).set(n.id(), { label: label.length > 30 ? `${label.slice(0, 29)}…` : label, weak });
        }
    });
    // units: a cluster's trees one under another, or a tree on its own; in the trees' order
    const units = [];
    const unitOf = new Map();
    blocks.forEach((b) => {
        const root = find(b.t);
        if (!unitOf.has(root)) {
            unitOf.set(root, { trees: [], cluster: false, root });
            units.push(unitOf.get(root));
        }
        unitOf.get(root).trees.push(b);
    });
    // what was looked up and found nothing (yet): one grid, after the rest
    const lone = units.filter((u) => u.trees.length === 1 && u.trees[0].pos.size === 1);
    const loose = lone.length >= GRID_MIN ? { trees: lone.map((u) => u.trees[0]), loose: true } : null;
    if (loose) units.splice(0, units.length, ...units.filter((u) => !lone.includes(u)));
    units.forEach((u) => {
        u.ox = widthOf(u.trees[0].root) / 2;
        u.cluster = u.trees.length > 1;
        // a cluster's trees side by side too, in columns filled in order (about 16:10)
        const size = (b) => ({ w: widthOf(b.root) / 2 + b.right + GAP, h: b.up + b.down + GAP });
        const area = u.trees.reduce((sum, b) => sum + size(b).w * size(b).h, 0);
        const target = Math.max(...u.trees.map((b) => size(b).h), Math.sqrt(area / 1.6));
        const top = u.cluster ? HEAD : 0;
        let colX = 0;
        let colW = 0;
        let y = 0;
        let h = 0;
        u.trees.forEach((b) => {
            const { w, h: th } = size(b);
            if (y && y + th > target) {
                colX += colW;
                colW = 0;
                y = 0;
            }
            b.at = { x: colX + widthOf(b.root) / 2 - u.ox, y: top + y + b.up };
            y += th;
            colW = Math.max(colW, w);
            h = Math.max(h, y);
        });
        u.w = colX + colW;
        u.h = top + h - GAP;
    });
    if (loose) {
        const grid = gridOf(loose.trees.map((b) => b.root));
        loose.trees.forEach((b, i) => {
            b.at = { x: grid.at[i].x, y: HEAD + grid.up + grid.at[i].y };
        });
        Object.assign(loose, { ox: 0, w: grid.w + GAP, h: HEAD + grid.up + grid.down });
        units.push(loose);
    }

    // columns, filled in order up to a height that makes the whole about 16:10 (a tree
    // taller than that has a column of its own); the columns as wide as their widest tree
    const area = units.reduce((sum, u) => sum + u.w * (u.h + GAP), 0);
    const target = Math.max(...units.map((u) => u.h), Math.sqrt(area / 1.6));
    const cols = [];
    units.forEach((u) => {
        let col = cols[cols.length - 1];
        if (!col || (col.h && col.h + u.h > target)) {
            col = { h: 0, w: 0, units: [] };
            cols.push(col);
        }
        u.col = col;
        u.y = col.h;
        col.h += u.h + GAP;
        col.w = Math.max(col.w, u.w);
        col.units.push(u);
    });
    let x = 0;
    cols.forEach((c) => {
        c.x = x;
        x += c.w + GAP;
    });

    const positions = new Map();
    const decor = { lanes: [], grids: [], buses: [], clusters: [], units: [] };
    units.forEach((u) => {
        const ux = u.col.x + u.ox;
        u.trees.forEach((b) => {
            const at = { x: ux + b.at.x, y: u.y + b.at.y };
            b.pos.forEach((p, id) => positions.set(id, { x: p.x + at.x, y: p.y + at.y }));
            b.decor.lanes.forEach((l) => decor.lanes.push({ ...l, x: l.x + at.x, y: l.y + at.y }));
            b.decor.grids.forEach((g) =>
                decor.grids.push({ ...g, x1: g.x1 + at.x, x2: g.x2 + at.x, y1: g.y1 + at.y, y2: g.y2 + at.y })
            );
            b.decor.buses.forEach((bus) => decor.buses.push(moveBus(bus, at)));
        });
        const box = {
            x1: u.col.x - GRID / 2,
            x2: u.col.x + u.w - GAP + GRID / 2,
            y1: u.y - GRID / 2,
            y2: u.y + u.h + GRID / 2,
        };
        if (u.cluster) {
            const by = [...(links.get(u.root)?.values() || [])];
            decor.clusters.push({
                ...box,
                links: by.slice(0, 3).map((l) => l.label),
                // only weak links hold the trees together: worth checking before taking them as one
                weak: by.length > 0 && by.every((l) => l.weak),
            });
        }
        if (u.loose) {
            decor.lanes.push({
                x: box.x1 + GRID / 2 + 4,
                y: box.y1 + HEAD / 2,
                lane: 'nothing',
                count: u.trees.length,
            });
            decor.grids.push({ ...box, y1: box.y1 + HEAD + 2 });
        }
        // far out, a tree's summary takes its column's width (a short tree's name still fits)
        decor.units.push({
            ...box,
            x2: Math.max(box.x2, u.col.x + u.col.w - GAP + GRID / 2),
            loose: u.loose ? u.trees.length : 0,
            roots: u.trees.map((b) => b.root.id()),
            nodes: u.trees.flatMap((b) => [...b.pos.keys()]),
        });
    });

    const isUnder = (id, above) => {
        for (let up = parentOf.get(id); up; up = parentOf.get(up)) if (up === above) return true;
        return false;
    };
    cy.batch(() => {
        cy.edges().forEach((edge) => {
            const tree = parentOf.get(edge.target().id()) === edge.source().id();
            edge.toggleClass('cross', !tree);
            // a grid's links are drawn as one, to its frame (lanes.js)
            // so is one that says what the tree does (a domain to a subdomain in its section)
            edge.toggleClass(
                'in-grid',
                tree
                    ? inGrid.has(edge.target().id())
                    : edge.data('kind') !== 'manual' && isUnder(edge.target().id(), edge.source().id())
            );
        });
    });
    const all = everything ? parentOf : (whole || spanningTree(cy.nodes())).parentOf;
    return { positions, parentOf: all, decor };
}

// ---------------------------------------------------------------------------
// New nodes, placed without moving anything already on screen. In the tree, the
// children of a node go in the column to its right, as one block starting level with
// it (or where ``hints`` says: a finished lookup where its pending node was), moved up
// or down to the nearest place where they overlap nothing. In the web, around it.
// ---------------------------------------------------------------------------
export function box(node, at) {
    const { w, h } = sizeOf(node);
    return { x1: at.x - w / 2 - 6, x2: at.x + w / 2 + 6, y1: at.y - h / 2 - 5, y2: at.y + h / 2 + 5 };
}

export const overlaps = (a, b) => a.x1 < b.x2 && b.x1 < a.x2 && a.y1 < b.y2 && b.y1 < a.y2;

// fresh: nodes needing a place, in the order they came; parentOf: the tree over every node;
// settled: Map id -> {node, at} of the nodes that keep (or go back to) their place.
// Returns a Map id -> {x, y} for the fresh ones.
export function placeNew(fresh, parentOf, settled, { web = false, hints = new Map() } = {}) {
    const at = new Map();
    const taken = [],
        cells = new Map();
    function visit(b, fn) {
        for (let x = Math.floor(b.x1 / COLUMN); x <= Math.floor(b.x2 / COLUMN); x++)
            for (let y = Math.floor(b.y1 / ROW); y <= Math.floor(b.y2 / ROW); y++) if (fn(x + ',' + y)) return true;
        return false;
    }
    const addBox = (b) => {
        taken.push(b);
        visit(b, (key) => {
            if (!cells.has(key)) cells.set(key, []);
            cells.get(key).push(b);
        });
    };
    for (const s of settled.values()) addBox(box(s.node, s.at));
    const occupied = (b) => visit(b, (key) => cells.get(key)?.some((t) => overlaps(t, b)));
    const where = (node) => at.get(node.id()) || settled.get(node.id())?.at || null;
    const freshIds = new Set(fresh.map((n) => n.id()));
    // parents first: a fresh child of a fresh node waits until its parent has a place
    const byParent = new Map();
    fresh.sort(byOrder).forEach((node) => {
        const parent = parentOf.get(node.id()) || null;
        if (!byParent.has(parent)) byParent.set(parent, []);
        byParent.get(parent).push(node);
    });
    const cy = fresh.length ? fresh[0].cy() : null;
    const bottomLeft = () => {
        const all = [...taken];
        if (!all.length) return { x: 0, y: 0 };
        return { x: Math.min(...all.map((b) => b.x1)) + 6, y: Math.max(...all.map((b) => b.y2)) + ROW * 1.5 };
    };
    // nodes one under another, their left edges at x: each one's centre, from the first one's
    const stack = (nodes, x) => {
        let y = 0;
        return nodes.map((node, i) => {
            const { w, h } = sizeOf(node);
            if (i) y += h / 2;
            const at = { x: x + w / 2, y };
            y += h / 2 + BETWEEN;
            return at;
        });
    };
    const fits = (nodes, places, y0) =>
        nodes.every((node, i) => !occupied(box(node, { x: places[i].x, y: y0 + places[i].y })));

    let pending = [...byParent.keys()];
    for (let round = 0; pending.length && round < 50; round++) {
        const later = [];
        for (const parentId of pending) {
            const kids = byParent.get(parentId);
            const parent = parentId ? cy.getElementById(parentId) : null;
            const origin = parent && where(parent);
            if (parent && !origin && freshIds.has(parentId)) {
                later.push(parentId);
                continue;
            }
            if (!origin) {
                // a new root: under everything, on the left
                const start = bottomLeft();
                const places = stack(kids, start.x);
                kids.forEach((node, i) => {
                    const p = { x: places[i].x, y: start.y + places[i].y };
                    at.set(node.id(), p);
                    addBox(box(node, p));
                });
                continue;
            }
            if (web) {
                kids.forEach((node, i) => {
                    let p = null;
                    for (let ring = 1; ring < 30 && !p; ring++)
                        for (let step = 0; step < ring * 6 && !p; step++) {
                            const angle = (2 * Math.PI * (step + i * 0.37)) / (ring * 6);
                            const q = {
                                x: origin.x + ring * 170 * Math.cos(angle),
                                y: origin.y + ring * 90 * Math.sin(angle),
                            };
                            const b = box(node, q);
                            if (!occupied(b)) p = q;
                        }
                    p = p || { x: origin.x + COLUMN, y: origin.y };
                    at.set(node.id(), p);
                    addBox(box(node, p));
                });
                continue;
            }
            const places = stack(kids, origin.x + widthOf(parent) / 2 + LANE);
            const hint = hints.get(parentId);
            const start = hint ? hint.y : origin.y - places[places.length - 1].y / 2;
            let y0 = null;
            for (let step = 0; step < 600 && y0 === null; step++) {
                // 0, +½ row, -½ row, +1, -1, ...: the nearest free place
                const offset = Math.ceil(step / 2) * (ROW / 2) * (step % 2 ? 1 : -1);
                if (fits(kids, places, start + offset)) y0 = start + offset;
            }
            if (y0 === null) y0 = bottomLeft().y;
            kids.forEach((node, i) => {
                const p = { x: places[i].x, y: y0 + places[i].y };
                at.set(node.id(), p);
                addBox(box(node, p));
            });
        }
        pending = later;
    }
    return at;
}
