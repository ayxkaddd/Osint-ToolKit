// The classic scripts in the order the pages load them: each runs, the renderers a table names
// are there by then, and a class split over files has every method it calls.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8');
const scriptsOf = (template) =>
    [...read(`templates/${template}`).matchAll(/<script defer src="\{\{ static_url\('([^']+)'\) \}\}"/g)].map((m) => m[1]);

// Anything asked of it is itself, so a page script can look its elements up and listen to them
function anything() {
    const it = new Proxy(function () {}, {
        get: (_, key) => (key === Symbol.toPrimitive ? () => '' : key === Symbol.iterator ? [][Symbol.iterator].bind([]) : it),
        apply: () => it,
        construct: () => it,
        set: () => true,
    });
    return it;
}

function page(template) {
    const actions = {};
    const context = vm.createContext({
        console, URL, setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, Intl, WeakMap,
        document: anything(), localStorage: anything(), location: anything(), history: anything(),
        fetch: () => new Promise(() => {}), MutationObserver: function () { return anything(); },
        IntersectionObserver: function () { return anything(); }, ResizeObserver: function () { return anything(); },
        matchMedia: () => anything(), addEventListener() {}, pageData: () => null, faIcon: () => '',
        registerActions: (named) => Object.assign(actions, named),
        createHistoryPanel: () => anything(), watchEarlierLookups: () => () => {}, escapeHtml: String,
        savedResult: anything(), escapeAttr: String,
    });
    context.window = context;
    const files = [...new Set([...scriptsOf('base.html'), ...(template ? scriptsOf(template) : [])])];
    for (const file of files) vm.runInContext(read(`static/${file}`), context, { filename: file });
    return { context, actions, files };
}

test('every saved result has its renderer once base.html has loaded', () => {
    const { context, actions } = page();
    const missing = vm.runInContext('Object.entries(RENDERERS).filter(([, f]) => typeof f !== "function").map(([k]) => k)', context);
    assert.equal(missing.length, 0);
    for (const [name, run] of Object.entries(actions)) assert.equal(typeof run, 'function', name);
});

for (const template of ['funstat.html', 'investigation_results.html', 'username.html'])
    test(`${template}: its scripts run in order`, () => {
        const { actions, files } = page(template);
        assert.ok(files.length > 15);
        for (const [name, run] of Object.entries(actions)) assert.equal(typeof run, 'function', name);
    });

test('username search has every method it calls', () => {
    const { context, files } = page('username.html');
    const source = files.filter((f) => f.includes('username')).map((f) => read(`static/${f}`)).join('\n');
    const called = new Set([...source.matchAll(/\bthis\.([a-zA-Z]+)\(/g)].map((m) => m[1]));
    const has = vm.runInContext('Object.getOwnPropertyNames(OSINTSearch.prototype)', context);
    assert.deepEqual([...called].filter((name) => !has.includes(name)), []);
});
