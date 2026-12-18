// Browser code without a browser: node --test tests/*.test.mjs (pytest doesn't run these)
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { createRequire } from 'node:module';
import { SavedView } from '../static/js/graph/state.js';
import { placeNew, box, overlaps } from '../static/js/graph/layout.js';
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
