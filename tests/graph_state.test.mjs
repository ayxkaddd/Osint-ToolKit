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
