// Browser code without a browser: node --test tests/*.test.mjs (pytest doesn't run these)
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { createRequire } from 'node:module';
import { SavedView } from '../static/js/graph/state.js';
import { placeNew, box, overlaps, treeLayout } from '../static/js/graph/layout.js';
import { stylesheet } from '../static/js/graph/style.js';
import { TILE, badgeOf, countOf, fitText, textWidth, tileOf, wrapText } from '../static/js/graph/tiles.js';
const cyFactory = createRequire(import.meta.url)('../static/vendor/cytoscape/cytoscape.min.js');
globalThis.window = globalThis.document = { addEventListener() {}, appConfirm: async () => true };

test('a change made during a save is sent after it, on the revision the server gave', async () => {
    const state = new SavedView('case');
    const calls = [];
    let finish;
    globalThis.fetch = async (_, options) => {
        calls.push([options.headers['X-Graph-Revision'], JSON.parse(options.body).hidden]);
        if (calls.length === 1) await new Promise((resolve) => (finish = resolve));
        return { ok: true, json: async () => ({ updated_at: 'v' + calls.length }) };
    };
    state.add('hidden', 'one');
    const first = state.flush();
    state.add('hidden', 'two');
    const next = state.flush();
    assert.equal(calls.length, 1);
    finish();
    assert.ok(await first);
    assert.ok(await next);
    assert.deepEqual(calls, [
        ['new', ['one']],
        ['v1', ['one', 'two']],
    ]);
    assert.equal(state.dirty, false);
});

test('after a conflict nothing more is sent and nothing here is lost', async () => {
    const state = new SavedView('case');
    let calls = 0;
    globalThis.fetch = async () => {
        calls++;
        return { ok: false, status: 409 };
    };
    state.add('hidden', 'local');
    assert.equal(await state.flush(), false);
    state.add('hidden', 'next');
    assert.equal(await state.flush(), false);
    assert.equal(calls, 1);
    assert.deepEqual(state.data.hidden, ['local', 'next']);
    assert.ok(state.dirty);
});

test('failed save can be retried', async () => {
    const state = new SavedView('case');
    globalThis.fetch = async () => {
        throw new Error('offline');
    };
    state.add('expanded', 'one');
    assert.equal(await state.flush(), false);
    globalThis.fetch = async () => ({ ok: true, json: async () => ({ updated_at: 'ok' }) });
    assert.ok(await state.flush());
    assert.equal(state.revision, 'ok');
    assert.equal(state.dirty, false);
});

test('new nodes avoid existing boxes across negative and positive grid boundaries', () => {
    const cy = cyFactory({
        headless: true,
        elements: Array.from({ length: 51 }, (_, i) => ({ data: { id: String(i), kind: 'identifier' } })),
    });
    try {
        const settled = new Map(
            cy
                .nodes()
                .slice(0, 11)
                .map((node, i) => [node.id(), { node, at: { x: i ? 0 : -288, y: (i - 5) * 64 } }])
        );
        const fresh = cy.nodes().slice(11).toArray();
        const where = placeNew(fresh, new Map(fresh.map((n) => [n.id(), '0'])), settled);
        const boxes = [...settled.values()].map(({ node, at }) => box(node, at));
        for (const n of fresh) {
            const b = box(n, where.get(n.id()));
            assert.ok(!boxes.some((other) => overlaps(b, other)));
            boxes.push(b);
        }
    } finally {
        cy.destroy();
    }
});

test('earlier runs exclude equal timestamps and invalidate after deletion', () => {
    const source = readFileSync(new URL('../static/js/investigation_results.js', import.meta.url), 'utf8');
    const index = source.slice(source.indexOf('let runSource'), source.indexOf('function rerunBadge'));
    const ctx = {
        allResults: [
            { timestamp: '1' },
            { timestamp: '2' },
            { timestamp: '2' },
            { timestamp: '3' },
            { timestamp: '4', method_name: 'other' },
        ],
    };
    runInNewContext(index, ctx);
    const [first, second, tie, third, other] = ctx.allResults;
    assert.equal(ctx.previousRunOf(tie), first);
    assert.equal(ctx.previousRunOf(third), second);
    assert.equal(ctx.previousRunOf(other), undefined);
    ctx.allResults = [first, third];
    assert.equal(ctx.previousRunOf(third), first);
});

test("a record's fields become nodes of their type, masked ones too, in one undoable step", async () => {
    Object.assign(globalThis.window, { matchMedia: () => ({ matches: false, addEventListener() {} }) });
    // the app's own shape checks and type names (lib/ modules need a whole page to load)
    const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8').replaceAll('export ', '');
    const pivots = read('../static/js/lib/pivots.js');
    const history = read('../static/js/lib/history.js');
    const lib = {};
    runInNewContext(
        pivots.slice(pivots.indexOf('const PIVOT_SHAPES'), pivots.indexOf('function pivotText')) +
            pivots.slice(pivots.indexOf('function pivotKeyType'), pivots.indexOf('function pivotField')) +
            history.slice(
                history.indexOf('const ENTITY_LABELS'),
                history.indexOf('};', history.indexOf('const ENTITY_LABELS')) + 2
            ) +
            'Object.assign(lib, { pivotKeyType, pivotTypeFor, ENTITY_LABELS });',
        { lib }
    );
    Object.assign(window, lib);
    const { GraphView } = await import('../static/js/graph/view.js');
    const card = {
        id: 'c:account:site:x',
        kind: 'card',
        facts: [
            ['Phone', '+4**********74'],
            ['Email', 'j***@gmail.com'],
            ['Recovery email', 'jane@mail.test'],
            ['Email verified', 'yes'],
            ['City', 'York'],
            ['Created', '2019-03-04'],
            ['Password', 'hunter2'],
            ['Bio', 'x'.repeat(250)],
        ],
    };
    let step;
    const graph = Object.assign(Object.create(GraphView.prototype), {
        state: new SavedView('case'),
        cy: cyFactory({ headless: true, elements: [{ data: card }] }),
        nodeData: (d) => d,
        relayout() {},
        updateStats() {},
        history: { push: (entry) => (step = entry) },
    });
    graph.state.quiet = 1;
    const details = { exposed: [{ type: 'email', value: 'jane@mail.test' }] };
    const choices = graph.fieldChoices(card, details);
    const by = Object.fromEntries(choices.map((c) => [c.label, c]));
    assert.equal(by.Password, undefined);
    assert.deepEqual([by.Phone.type, by.Phone.masked], ['phone', true]);
    assert.deepEqual([by.Email.type, by.Email.masked], ['email', true]);
    assert.equal(by['Recovery email'].why, 'On the graph');
    assert.equal(by['Email verified'].type, 'note');
    assert.equal(by.City.type, 'location');
    assert.equal(by.Created.type, 'event');
    await graph.addFieldNodes(card.id, [by.Phone, by.Email, by.Bio]);
    const nodes = graph.state.data.manual_nodes;
    assert.deepEqual(
        nodes.map((n) => [n.type, n.label.length]),
        [
            ['phone', 14],
            ['email', 14],
            ['note', 200],
        ]
    );
    assert.equal(nodes[2].note, 'x'.repeat(250));
    assert.deepEqual(
        graph.state.data.manual_edges.map((e) => [e.source, e.label]),
        [
            [card.id, 'Phone'],
            [card.id, 'Email'],
            [card.id, 'Bio'],
        ]
    );
    assert.equal(graph.fieldChoices(card, details).find((c) => c.label === 'Phone').why, 'Already added');
    assert.equal(graph.canAddToCase(nodes[0].id), false);
    await step.undo();
    assert.equal(graph.cy.nodes().length, 1);
    assert.equal(graph.state.data.manual_nodes.length, 0);
    await step.redo();
    assert.equal(graph.cy.edges().length, 3);
    graph.cy.destroy();
});

test('a view of an older layout puts what was moved back in the tree, and keeps the places', () => {
    const state = new SavedView('case');
    const saved = {
        version: 5,
        positions: { 'e:email:a@b.test': [288, 64], 'c:account:x:y': [576, -64], 'e:name:N': [1, 1] },
        pinned: ['e:email:a@b.test', 'c:account:x:y'],
        hidden: ['c:other'],
        viewport: { zoom: 1, x: 0, y: 0 },
        updated_at: 'v1',
    };
    state.load(structuredClone(saved));
    assert.deepEqual(state.data.old_places, { version: 5, positions: saved.positions, pinned: saved.pinned });
    assert.deepEqual(state.data.positions, {});
    assert.deepEqual(state.data.pinned, []);
    assert.deepEqual(state.data.pulled, ['e:email:a@b.test']);
    assert.deepEqual(state.data.hidden, ['c:other']);
    assert.equal(state.data.viewport, undefined);
    assert.ok(state.outdated);
    // saved and loaded again: carried over once
    const again = new SavedView('case');
    again.load({ ...structuredClone(state.data), updated_at: 'v2' });
    assert.deepEqual(again.data.old_places, state.data.old_places);
    assert.ok(!again.outdated);
});

test('text is cut and wrapped to its room', () => {
    assert.equal(fitText('short', 10, 100), 'short');
    assert.ok(textWidth(fitText('x'.repeat(50), 10, 100), 10) <= 100);
    const rows = wrapText('one two three four five six seven', 10, 60, 2);
    assert.equal(rows.length, 2);
    assert.ok(rows.every((r) => textWidth(r, 10) <= 60) && rows[1].endsWith('…'));
    assert.deepEqual(wrapText('', 10, 60, 2), []);
    assert.ok(wrapText('漢'.repeat(9), 10, 5, 3).length <= 3); // room for less than a letter
    assert.equal(countOf(3, 'IP address'), '3 IP addresses');
    assert.equal(countOf(34, 'Accounts · social', true), '34 accounts · social');
});

test('a card is as tall as what it says, with its identifiers as chips inside it', () => {
    const chips = Array.from({ length: 9 }, (_, i) => ({
        id: `e:username:user${i}`,
        type: 'username',
        value: `user${i}`,
    }));
    const plain = tileOf({ kind: 'card', card: 'account', head: 'Account', title: 'GitHub' });
    const full = tileOf({
        kind: 'card',
        card: 'breach',
        head: 'Breach',
        title: 'GitHub',
        flags: ['password'],
        facts: [['Bio', 'a long line '.repeat(20)]],
        chips,
    });
    assert.ok(full.h > plain.h && full.w === TILE);
    assert.equal(full.chips.length, 6);
    assert.equal(full.chips[5].label, '4 more');
    for (const c of full.chips) assert.ok(c.x >= 0 && c.x + c.w <= full.w && c.y + c.h <= full.h);
    for (const p of full.parts.filter((x) => x.t === 'text')) assert.ok(p.x + textWidth(p.text, p.size) <= full.w);
    const d = { kind: 'identifier', hidden: 12, open: false, w: 150, h: 58 };
    assert.equal(badgeOf(d).text, '+12');
    assert.equal(badgeOf({ ...d, hidden: 0 }), null);
});

test('in the tree no card covers another and no link of the tree runs over one', () => {
    // a deterministic tree: cards of many heights, branches of many sizes
    let seed = 7;
    const random = (n) => (seed = (seed * 1103515245 + 12345) % 2147483648) % n;
    const nodes = [];
    const edges = [];
    const kinds = ['account', 'breach', 'person', 'network'];
    const grow = (parent, depth) => {
        const count = depth > 3 ? 0 : [0, 2, 3, 7, 14][random(5)] || (depth ? 0 : 6);
        for (let i = 0; i < count; i++) {
            const id = `n${nodes.length}`;
            const card = random(3) > 0;
            const size = { w: card ? TILE : 144 + random(120), h: 40 + random(200) };
            nodes.push({
                data: { id, kind: card ? 'card' : 'identifier', card: kinds[random(4)], home: parent, ...size },
            });
            if (parent) edges.push({ data: { id: `${parent}>${id}`, source: parent, target: id, kind: 'card' } });
            if (nodes.length < 260) grow(id, depth + 1);
        }
    };
    nodes.push({ data: { id: 'root', kind: 'identifier', root: true, w: 180, h: 58 } });
    for (let i = 0; i < 4; i++) grow('root', 0);
    // two more starting points: one found nothing, one has a step under it
    for (const id of ['second', 'third']) nodes.push({ data: { id, kind: 'identifier', root: true, w: 180, h: 58 } });
    nodes.push({ data: { id: 'step', kind: 'card', card: 'account', home: 'third', w: TILE, h: 90 } });
    edges.push({ data: { id: 'third>step', source: 'third', target: 'step', kind: 'card' } });
    const cy = cyFactory({ headless: true, styleEnabled: true, style: stylesheet(), elements: [...nodes, ...edges] });
    try {
        const { positions, parentOf, decor } = treeLayout(cy, null, { w: 200, h: 100 });
        assert.equal(positions.size, nodes.length);
        // the case's card left of the starting points, which are one column
        const starts = ['root', 'second', 'third'];
        assert.deepEqual(decor.case.roots, starts);
        const lefts = starts.map((id) => positions.get(id).x - cy.getElementById(id).data('w') / 2);
        assert.ok(lefts.every((x) => x === lefts[0] && x > decor.case.x2));
        assert.ok(positions.get('root').y < positions.get('second').y);
        assert.ok(positions.get('second').y < positions.get('third').y);
        // a step is to the right of what it came from, level with it when it is the only one
        assert.equal(positions.get('step').y, positions.get('third').y);
        assert.ok(positions.get('step').x > positions.get('third').x);
        const at = new Map();
        cy.nodes().forEach((n) => {
            const { x, y } = positions.get(n.id());
            const { w, h } = n.data();
            at.set(n.id(), { x1: x - w / 2, x2: x + w / 2, y1: y - h / 2, y2: y + h / 2 });
        });
        const all = [...at];
        all.forEach(([id, a], i) =>
            all.slice(i + 1).forEach(([other, b]) => assert.ok(!overlaps(a, b), `${id} covers ${other}`))
        );
        const mid = (b) => (b.y1 + b.y2) / 2;
        cy.edges().forEach((e) => {
            if (parentOf.get(e.target().id()) !== e.source().id()) return;
            const s = at.get(e.source().id());
            const t = at.get(e.target().id());
            for (let k = 1; k < 40; k++) {
                const x = s.x2 + ((t.x1 - s.x2) * k) / 40;
                const y = mid(s) + ((mid(t) - mid(s)) * k) / 40;
                const over = all.find(([, b]) => x > b.x1 && x < b.x2 && y > b.y1 && y < b.y2);
                assert.ok(!over, `${e.id()} runs over ${over?.[0]}`);
            }
        });
        // one starting point: it is the start itself
        cy.getElementById('second').remove();
        cy.getElementById('third').remove();
        cy.getElementById('step').remove();
        assert.equal(treeLayout(cy, null, { w: 200, h: 100 }).decor.case, null);
    } finally {
        cy.destroy();
    }
});

test('the trail is a straight line, and a drawn link makes a start the next step', () => {
    const card = (id, home) => ({ data: { id, kind: 'card', card: 'account', home, w: 272, h: 60 } });
    const link = (source, target, kind = 'card') => ({
        data: { id: `${source}>${target}`, source, target, kind },
    });
    const cy = cyFactory({
        headless: true,
        styleEnabled: true,
        style: stylesheet(),
        elements: [
            { data: { id: 'first', kind: 'identifier', root: true, w: 180, h: 58 } },
            card('a', 'first'),
            card('b', 'first'),
            card('c', 'first'),
            card('deeper', 'c'),
            { data: { id: 'later', kind: 'identifier', root: true, w: 180, h: 58 } },
            link('first', 'a'),
            link('first', 'b'),
            link('first', 'c'),
            link('c', 'deeper'),
            // a later record that mentions the start: never moves it
            link('b', 'first', 'exposes'),
        ],
    });
    try {
        let { positions, parentOf } = treeLayout(cy);
        assert.equal(positions.get('c').y, positions.get('first').y); // the branch followed
        assert.ok(!parentOf.has('first') && !parentOf.has('later'));
        assert.ok(cy.getElementById('b>first').hasClass('aside'));
        cy.add(link('a', 'later', 'manual'));
        ({ positions, parentOf } = treeLayout(cy));
        assert.equal(parentOf.get('later'), 'a');
        assert.ok(positions.get('later').x > positions.get('a').x);
        // drawn from its own branch back to the first: no loop, the first stays the start
        cy.add(link('deeper', 'first', 'manual'));
        ({ parentOf } = treeLayout(cy));
        assert.equal(parentOf.get('c'), 'first');
    } finally {
        cy.destroy();
    }
});

test('a click on a card lands on the chip or the badge under it', async () => {
    globalThis.window ??= {};
    const { GraphView } = await import('../static/js/graph/view.js');
    const data = { id: 'c:1', kind: 'card', card: 'account', head: 'Account', title: 'GitHub', hidden: 3 };
    data.tile = tileOf({ ...data, chips: [{ id: 'e:username:alt', type: 'username', value: 'alt' }] });
    Object.assign(data, { w: data.tile.w, h: data.tile.h });
    const cy = cyFactory({ headless: true, styleEnabled: true, style: stylesheet(), elements: [{ data }] });
    const view = Object.assign(Object.create(GraphView.prototype), { cy });
    const node = cy.getElementById('c:1');
    try {
        node.position({ x: 500, y: -300 });
        const [chip] = data.tile.chips;
        const at = { x: 500 - data.w / 2 + chip.x + 3, y: -300 - data.h / 2 + chip.y + 3 };
        assert.equal(view.chipAt(node, at).id, 'e:username:alt');
        assert.equal(view.chipAt(node, { x: 500, y: -300 - data.h / 2 + 2 }), null);
        const b = view.badgeBox(node);
        assert.ok(view.onBadge(node, { x: (b.x1 + b.x2) / 2, y: (b.y1 + b.y2) / 2 }));
        assert.ok(!view.onBadge(node, at));
        cy.zoom(0.2); // only its title is drawn: nothing to hit
        assert.equal(view.chipAt(node, at), null);
        assert.equal(view.badgeBox(node), null);
    } finally {
        cy.destroy();
    }
});

test('typed text is read as what it most likely is', async () => {
    globalThis.window ??= {};
    const { readings } = await import('../static/js/graph/add.js');
    const found = (...candidates) => ({
        candidates: candidates.map(([type, value]) => ({ type, value, key: `${type}:${value}` })),
    });
    const first = (text, answer) => readings(text, answer)[0];
    assert.equal(first('a@b.test', found(['email', 'a@b.test'])).type, 'email');
    assert.equal(first('John Smith', found(['name', 'John Smith'], ['text', 'John Smith'])).type, 'name');
    assert.equal(first('2024-05-01', found(['username', '2024-05-01'])).type, 'event');
    assert.equal(first('Lviv, Ukraine', found(['text', 'Lviv, Ukraine'])).type, 'location');
    assert.equal(first('met him at the bar on Friday', found(['text', 'x'])).type, 'note');
    // no country code: the numbers it could be are offered, with the country
    const phone = first('067 123 45 67', {
        candidates: [{ type: 'text', value: '067 123 45 67' }],
        suggestions: [{ type: 'phone', value: '+380671234567', display: '+380 67 123 4567', country: 'Ukraine' }],
    });
    assert.deepEqual([phone.type, phone.value, phone.country], ['phone', '+380671234567', 'Ukraine']);
    // every type of one's own can be picked, once each, also when the server didn't answer
    for (const all of [readings('jdoe', found(['username', 'jdoe'])), readings('jdoe', null)]) {
        const own = all.filter((r) => r.own).map((r) => r.type);
        assert.deepEqual([...own].sort(), ['event', 'location', 'note', 'organisation', 'person']);
    }
    assert.deepEqual(readings('  ', null), []);
});

// The T box with only what its code touches
async function addBox(cy, matches = []) {
    globalThis.window ??= {};
    Object.assign(window, {
        ENTITY_LABELS: { email: 'Email' },
        faIcon: (n) => n,
        escapeHtml: String,
        escapeAttr: String,
    });
    const { GraphView } = await import('../static/js/graph/view.js');
    const shown = new Set(['hidden']);
    const graph = Object.assign(Object.create(GraphView.prototype), {
        cy,
        state: new SavedView('case'),
        history: { push() {} },
        addBox: {
            classList: { contains: (c) => shown.has(c), add: (c) => shown.add(c), remove: (c) => shown.delete(c) },
        },
        addInput: { value: '' },
        addList: { querySelector: () => null },
        root: { focus() {} },
        api: async () => ({ matches }),
        snapToGrid: (at) => at,
        added: [],
        went: [],
    });
    graph.addManualNode = (node, at) => graph.added.push({ ...node, at });
    graph.revealNode = (id) => graph.went.push(id);
    graph.type = (text) => {
        shown.delete('hidden');
        Object.assign(graph, { addAt: { x: 100, y: 50 }, addPick: 0, addPicked: false });
        graph.addInput.value = text;
        graph.readTyped();
    };
    return graph;
}

test('Enter waits for what was typed to be recognised, and adds one node there', async (t) => {
    const cy = cyFactory({ headless: true });
    const answer = { candidates: [{ type: 'email', value: 'a@b.test', key: 'email:a@b.test' }] };
    t.mock.method(globalThis, 'fetch', async () => {
        await new Promise((done) => setTimeout(done, 30));
        return Response.json(answer);
    });
    const graph = await addBox(cy);
    graph.type('a@b.test');
    await graph.addTyped(); // at once, before the box has asked
    assert.equal(fetch.mock.callCount(), 1);
    assert.deepEqual(
        graph.added.map(({ type, label, at }) => ({ type, label, at })),
        [{ type: 'email', label: 'a@b.test', at: { x: 100, y: 50 } }]
    );
    assert.match(graph.added[0].id, /^m:[0-9a-f]{32}$/);
    assert.ok(graph.addBox.classList.contains('hidden'));
    // closed before the answer: nothing is added
    graph.type('a@b.test x');
    const adding = graph.addTyped();
    graph.closeAdd();
    await adding;
    assert.equal(graph.added.length, 1);
    // longer than a label holds: the whole of it is the note
    graph.type('word '.repeat(100));
    await graph.addTyped();
    assert.ok([...graph.added[1].label].length <= 200 && graph.added[1].note.length > 400);
    cy.destroy();
});

test('an identifier the case has already is gone to, not added again', async (t) => {
    const cy = cyFactory({ headless: true });
    t.mock.method(globalThis, 'fetch', async () =>
        Response.json({ candidates: [{ type: 'email', value: 'a@b.test', key: 'email:a@b.test' }] })
    );
    const graph = await addBox(cy, [{ id: 'e:email:a@b.test', in: 'c:1' }]);
    graph.type('a@b.test');
    await graph.addTyped();
    assert.deepEqual([graph.added, graph.went], [[], ['e:email:a@b.test']]);
    cy.destroy();
});

test('what is added never lands on a card, and several files land beside each other', async () => {
    const data = { id: 'c:1', kind: 'card', w: 272, h: 200 };
    const cy = cyFactory({ headless: true, elements: [{ data, position: { x: 0, y: 0 } }] });
    const graph = await addBox(cy);
    const size = { w: 288, h: 240 };
    const spots = [];
    for (let i = 0; i < 6; i++) spots.push(graph.freeSpot({ x: 10, y: 10 }, size, spots));
    const around = (p, { w, h }) => ({ x1: p.x - w / 2, x2: p.x + w / 2, y1: p.y - h / 2, y2: p.y + h / 2 });
    const boxes = [around({ x: 0, y: 0 }, data), ...spots.map((p) => around(p, size))];
    boxes.forEach((a, i) => boxes.slice(i + 1).forEach((b) => assert.ok(!overlaps(a, b))));
    assert.deepEqual(graph.freeSpot({ x: 2000, y: 0 }), { x: 2000, y: 0 });
    cy.destroy();
});
