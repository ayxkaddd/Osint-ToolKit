// Whose record it is, on the graph: frames, suggestions and the panel's question.
import assert from 'node:assert/strict';
import test from 'node:test';

const html = (v) => String(v).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
globalThis.window = Object.assign(globalThis.window || {}, { matchMedia: () => ({ matches: false, addEventListener() {} }), escapeHtml: html, escapeAttr: html });
globalThis.document ??= { addEventListener() {}, dispatchEvent() {} };
globalThis.localStorage ??= { getItem: () => null, setItem() {} };
await import('../static/js/graph/view.js'); // (first, as the page does)
const { peopling } = await import('../static/js/graph/people.js');

const card = (id, title) => ({ id, title, kind: 'card' });
const data = () => ({
    people: [
        {
            id: 'c:a', name: '<b>John</b>', said: ['c:a', 'c:b'], cards: [card('c:a', 'A'), card('c:b', 'B')],
            why: [{ key: 'email:j@x.test', searched: true }],
            could_be: [
                { level: 'likely', score: 5, cards: [card('c:x', 'X')], for: [{ text: 'The same <i>name</i>' }], against: [] },
                { level: 'unlikely', score: 0.5, cards: [card('c:y', 'Y')], for: [], against: [] },
            ],
        },
    ],
    alone: [],
    apart: [{ card: card('c:z', 'Z'), from: card('c:a', 'A') }],
});
const kit = { section: (t, inner) => (inner ? `${t}:${inner}` : ''), nodeRow: (x) => x.id };
const node = (id, x, y) => ({ length: 1, is: () => false, position: () => ({ x, y }), data: () => 100, outgoers: () => ({ not: () => [] }) });

function view() {
    const nodes = { 'e:email:j@x.test': node('', 0, 0), 'c:a': node('', 300, 0), 'c:x': node('', 300, 900) };
    const v = Object.assign(Object.create(peopling), {
        peopleOn: true, scheduleLanes() {}, cy: { getElementById: (id) => nodes[id] || { length: 0 } },
    });
    v.setPeople(data());
    return v;
}

test('a suggestion is asked about with its reasons, all escaped', () => {
    const out = view().personBlock('c:x', kit);
    assert.match(out, /data-person-verdict="same"/);
    assert.match(out, /data-person-verdict="apart"/);
    assert.ok(!out.includes('<i>') && !out.includes('<b>John'));
});

test('members, what was searched, and what was said apart', () => {
    const v = view();
    assert.match(v.personBlock('c:b', kit), /Undo/);
    assert.match(v.personBlock('e:email:j@x.test', kit), /Could be theirs too:c:x$/);
    assert.match(v.personBlock('c:z', kit), /You said it is not the same person as A/);
    assert.equal(v.personBlock('c:y', kit), '');
});

test('the frames and the line to a likely record are drawn', () => {
    const said = [];
    const ctx = new Proxy({}, {
        get: (_, k) => (k === 'measureText' ? () => ({ width: 50 }) : (...a) => said.push([k, ...a])),
        set: () => true,
    });
    view().drawPeople(ctx, { zoom: 1, pan: { x: 0, y: 0 }, view: { x1: -500, x2: 2000, y1: -500, y2: 2000 } });
    assert.equal(said.filter(([k]) => k === 'roundRect').length, 2);
    const words = said.filter(([k]) => k === 'fillText').map(([, t]) => t);
    assert.deepEqual(words, ['<b>John</b>', 'Likely the same person']);
});
