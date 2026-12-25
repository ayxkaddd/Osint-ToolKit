// Tree layout: the investigation left to right. What was looked up first on the left, the
// cards found for it (accounts, breaches...) one column right, what each card holds beyond
// it, each as tall as its card (tiles.js). Cytoscape only moves nodes.
//
// The graph isn't a tree (an identifier can be in two records), so each node hangs under
// its home (the server's ``home``), or else the first node that reaches it from the roots;
// its other links are "cross" links, drawn dashed. A link the analyst drew makes what
// nothing found (a starting point, a node of their own) a child of where it comes from.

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

// A link the tree follows: found, searched, follow-ups; a drawn link only into a node of the
// analyst's own or a starting point, which nothing else moves
const treeEdge = (edge) =>
    edge.data('kind') === 'manual'
        ? edge.target().data('kind') === 'manual' || !!edge.target().data('root')
        : !edge.target().data('root');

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
    const roots = nodes.filter((n) => !hasParent(n)).sort(byOrder);
    walk(roots.toArray());
    const topLevel = roots.toArray().filter((n) => !parentOf.has(n.id()));
    // whatever is left (loops with no way in) starts its own tree, a starting point first
    const left = nodes.sort(byOrder).toArray();
    for (const node of [...left.filter((n) => n.data('root')), ...left]) {
        if (!seen.has(node.id())) {
            topLevel.push(node);
            walk([node]);
        }
    }
    return { parentOf, childrenOf, topLevel };
}

// ---------------------------------------------------------------------------
// The tree is the investigation's trail, left to right:
// - what was looked up first is at the left and stays there; what a lookup found is in the
//   column to its right, and a lookup of one of those carries the line on from it;
// - a node's children are one column, in the server's order. The node is level with the child
//   the trail goes furthest through (a straight line to follow), else in their middle;
// - a branch goes as high as the outline of the ones above it lets it;
// - several starting points are one column, the oldest on top, with the case's card left of
//   them (``head``, drawn by lanes.js: it isn't a node);
// - links that aren't the tree's (a later record mentioning an earlier value) are ``aside``:
//   shown when an end is under the pointer or selected.
// The case's card and the summaries shown zoomed out are in ``decor``.
// ---------------------------------------------------------------------------
const LANE = 72; // from a node's right edge to its children's left edge: the links are in it
const BETWEEN = 14; // between two cards, one over the other
const ROWS = 5; // between two lines of an opened list
const GAP = GRID * 2; // between trees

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

// A node's size: its card's (tiles.js)
const sizeOf = (node) => ({ w: node.data('w') || 200, h: node.data('h') || 52 });
const widthOf = (node) => sizeOf(node).w;

// When a starting point was begun
const began = (node) => {
    const d = node.data();
    return String(d.first_seen || d.runs?.[d.runs.length - 1]?.timestamp || d.timestamp || '9999');
};

// Where a parent is, against children at ``ys``: level with the one whose branch goes
// furthest, if one does, else in their middle
const level = (ys, depths) => {
    const deepest = Math.max(...depths);
    const trail = depths.indexOf(deepest);
    if (deepest > 0 && depths.lastIndexOf(deepest) === trail) return ys[trail];
    return (ys[0] + ys[ys.length - 1]) / 2;
};

// Positions for the nodes on screen; ``parentOf`` is over every node, shown or hidden
// (what folds or hides with a node). ``whole``: spanningTree(cy.nodes()) when the caller has
// it already. ``head``: the size of the case's card, {w, h}
export function treeLayout(cy, whole = null, head = null) {
    // not ':visible': Cytoscape counts a clear node as not visible, and new nodes start clear
    const visible = cy.nodes().not(OFF);
    const everything = visible.length === cy.nodes().length;
    const { parentOf, childrenOf, topLevel } = everything && whole ? whole : spanningTree(visible);
    const node = (id) => cy.getElementById(id);

    // A subtree, relative to its root at (0, 0): where each node goes, its outline, how far it
    // reaches up and down, and how many steps long it is
    const block = (id) => {
        const own = sizeOf(node(id));
        const pad = (node(id).data('row') ? ROWS : BETWEEN) / 2;
        const pos = new Map([[id, { x: 0, y: 0 }]]);
        const outline = new Outline();
        outline.add(-own.w / 2, own.w / 2, -own.h / 2 - pad, own.h / 2 + pad);
        const kids = (childrenOf.get(id) || []).map(node);
        const done = (depth) => ({ pos, outline, depth, up: -outline.top(), down: outline.bottom() });
        if (!kids.length) return done(0);

        // the children's left edge: a link runs from the right edge to it, over nothing
        const x0 = own.w / 2 + LANE;
        const items = kids.map((kid) => {
            const sub = block(kid.id());
            const half = widthOf(kid) / 2;
            return { sub, half, outline: sub.outline.moved(half, 0) };
        });
        // one column: the first child, then each next one as high as the outlines let it (a
        // card fits beside what hangs under the one above it)
        const stacked = new Outline();
        const ys = items.map((it, n) => {
            const shape = it.outline.moved(x0, 0);
            const y = n ? stacked.room(shape) : 0;
            stacked.join(shape.moved(0, y));
            return y;
        });
        const mid = level(
            ys,
            items.map((it) => it.sub.depth)
        );
        items.forEach((it, n) => {
            const at = { x: x0 + it.half, y: ys[n] - mid };
            it.sub.pos.forEach((p, k) => pos.set(k, { x: p.x + at.x, y: p.y + at.y }));
            outline.join(it.outline.moved(x0, at.y));
        });
        // the links from the parent to them take the gap: nothing else goes in it
        outline.add(own.w / 2, x0, Math.min(0, ys[0] - mid) - 4, Math.max(0, ys[ys.length - 1] - mid) + 4);
        return done(1 + Math.max(...items.map((it) => it.sub.depth)));
    };

    // -- the starting points, one under another, the oldest on top --
    // something added by hand and left where it was put is where it is, not a starting point
    const byHand = (n) => n.data('pinned') && (n.data('kind') === 'manual' || n.data('by_hand'));
    const starts = topLevel
        .filter((root) => (childrenOf.get(root.id()) || []).length || !byHand(root))
        .map((root, i) => ({ root, i, when: began(root) }))
        .sort((a, b) => (a.when < b.when ? -1 : a.when > b.when ? 1 : a.i - b.i))
        .map((s) => s.root);
    const headed = head && starts.length > 1;
    const left = headed ? head.w + LANE : 0;
    const positions = new Map();
    const decor = { units: [], case: null };
    const ys = [];
    const depths = [];
    let top = 0;
    for (const root of starts) {
        const b = block(root.id());
        const at = { x: left + widthOf(root) / 2, y: top + b.up };
        b.pos.forEach((p, id) => positions.set(id, { x: p.x + at.x, y: p.y + at.y }));
        const right = Math.max(...[...b.pos].map(([id, p]) => p.x + widthOf(node(id)) / 2));
        decor.units.push({
            x1: left - GRID / 2,
            x2: at.x + right + GRID / 2,
            y1: top - GRID / 2,
            y2: at.y + b.down + GRID / 2,
            roots: [root.id()],
            nodes: [...b.pos.keys()],
        });
        ys.push(at.y);
        depths.push(b.depth);
        top = at.y + b.down + GAP;
    }
    if (headed) {
        const y = level(ys, depths);
        decor.case = {
            x1: 0,
            x2: head.w,
            y1: y - head.h / 2,
            y2: y + head.h / 2,
            roots: starts.map((r) => r.id()),
        };
    }

    cy.batch(() => {
        cy.edges().forEach((edge) => {
            const tree = parentOf.get(edge.target().id()) === edge.source().id();
            edge.toggleClass('cross', !tree);
            // a link the analyst drew is always shown
            edge.toggleClass('aside', !tree && edge.data('kind') !== 'manual');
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
