// The graph's time bar: dates of any exactness in years or months, and what a period holds.
import assert from 'node:assert/strict';
import test from 'node:test';

globalThis.window = Object.assign(globalThis.window || {}, {
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    escapeHtml: (v) => String(v).replace(/</g, '&lt;'),
    escapeAttr: String,
});
globalThis.document ??= { addEventListener() {} };
await import('../static/js/graph/view.js'); // (first, as the page does)
const { binsOf, timing, within } = await import('../static/js/graph/times.js');
const event = (date, kind = 'account', more = {}) => ({ id: `c:${date}:${kind}`, date, kind, title: date, home: 'e:x', ...more });

test('a long span goes by year, a short one by month', () => {
    const long = binsOf([event('2010'), event('2019-04-02'), event('2019-11')]);
    assert.equal(long.unit, 'year');
    assert.equal(long.bins.length, 10);
    assert.equal(long.bins.at(-1).events.length, 2);
    const short = binsOf([event('2019-04-02'), event('2020'), event('2020-12')]);
    assert.equal(short.unit, 'month');
    assert.equal(short.bins.length, 24);
    assert.equal(short.bins[3].events.length, 1);
    assert.equal(short.loose.get('2020').length, 1); // no month: not put in January
    assert.deepEqual(binsOf([]).bins, []);
});

test('a period holds what may be from it', () => {
    const range = { from: '2019-03-01', to: '2019-05-31' };
    assert.deepEqual(
        ['2019', '2019-04', '2019-05-31', '2019-06', '2018'].map((d) => within(event(d), range)),
        [true, true, true, false, false]
    );
});

test('what is from the period and the way to it stay, folded ones by their list', () => {
    const make = (id, data = {}) => ({
        id: () => id, length: 1, dim: false, is: () => false, data: (k) => data[k],
        hasClass() { return this.dim; },
        toggleClass(_, on) { this.dim = on; },
    });
    const nodes = {
        'e:x': make('e:x'), 'c:2019-04:account': make('a'), old: make('old'),
        g: make('g', { owner: 'e:x', card: 'breach' }), h: make('h', { owner: 'e:x', card: 'place' }),
    };
    nodes['c:2019-04:account'].id = () => 'c:2019-04:account';
    const v = Object.assign(Object.create(timing), {
        timesData: { events: [event('2019-04'), event('2019-05', 'breach'), event('2010')] },
        timeRange: { from: '2019-01-01', to: '2019-12-31' },
        fullTree: () => ({ parentOf: new Map([['c:2019-04:account', 'e:x'], ['old', 'e:x']]) }),
        cy: {
            batch: (f) => f(), edges: () => [], getElementById: (id) => nodes[id] || { length: 0 },
            nodes: (s) => (s ? [nodes.g, nodes.h] : Object.values(nodes)),
        },
    });
    v.applyTimes();
    assert.deepEqual(Object.keys(nodes).filter((id) => nodes[id].dim), ['old', 'h']);
    assert.equal(v.timeFolded, 1);
});
