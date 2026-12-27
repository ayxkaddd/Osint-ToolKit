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
        console, URL, URLSearchParams: function () { return { get: () => null }; }, setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, Intl, WeakMap,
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

for (const template of ['funstat.html', 'investigation_results.html', 'lookup.html', 'username.html'])
    test(`${template}: its scripts run in order`, () => {
        const { actions, files } = page(template);
        assert.ok(files.length > 10);
        for (const [name, run] of Object.entries(actions)) assert.equal(typeof run, 'function', name);
    });

test('username search has every method it calls', () => {
    const { context, files } = page('username.html');
    const source = files.filter((f) => f.includes('username')).map((f) => read(`static/${f}`)).join('\n');
    const called = new Set([...source.matchAll(/\bthis\.([a-zA-Z]+)\(/g)].map((m) => m[1]));
    const has = vm.runInContext('Object.getOwnPropertyNames(OSINTSearch.prototype)', context);
    assert.deepEqual([...called].filter((name) => !has.includes(name)), []);
});

// What the server answered about a made-up case with markup in its names (tests/data/case_views.json)
const VIEWS = JSON.parse(read('tests/data/case_views.json'));
const escape = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const helpers = {
    escapeHtml: escape, escapeAttr: escape, clickArgs: (...args) => escape(JSON.stringify(args)),
    pivotChip: (type, value, label) => `<b class="chip">${escape(label ?? value)}</b>`,
    pivotLogin: escape, pivotInText: escape, timeAgo: () => 'today', proofButton: () => '<i class="proof"></i>',
    safeUrl: (url) => (/^(https?:|\/)/i.test(url || '') ? url : ''), ENTITY_LABELS: { email: 'Email', domain: 'Domain' },
    jobStatusHtml: (job) => job.status, jobResultLink: () => '/x',
};

function drawn(html) {
    assert.ok(!/undefined|\[object|NaN|>null</.test(html), html.match(/.{60}(undefined|\[object|NaN|>null<).{60}/s)?.[0]);
    assert.ok(!/<img src=x|href="javascript/.test(html), 'markup from a record is escaped');
    const opened = (tag) => (html.match(new RegExp(`<${tag}[ >]`, 'g')) || []).length - (html.match(new RegExp(`</${tag}>`, 'g')) || []).length;
    for (const tag of ['div', 'section', 'button', 'a', 'span', 'ul', 'li', 'table', 'tr', 'td', 'details', 'label'])
        assert.equal(opened(tag), 0, `every <${tag}> is closed`);
    return html;
}

test('the case page draws what the server sends', () => {
    const { context } = page('investigation_results.html');
    Object.assign(context, helpers, { VIEWS });
    const run = (code) => vm.runInContext(code, context);
    const overview = drawn(run('overviewHtml(VIEWS.overview)'));
    for (const said of ['New since last time', 'Who it is about', 'Look up next', 'Watched', 'Last lookups', 'with a password', '2 more in the result'])
        assert.ok(overview.includes(said), said);
    drawn(run('overviewHtml({ results: 0, watches: [] })'));
    const people = drawn(run('VIEWS.people.people.map(personHtml).join("")'));
    assert.ok(people.includes('Both give the website johndoe.dev') && people.includes('Same person'));
    assert.equal(drawn(run('VIEWS.table.rows.map(tableRow).join("")')).match(/<tr/g).length, VIEWS.table.rows.length);
    assert.ok(drawn(run('VIEWS.places.places.map(placeHtml).join("")')).includes('Approximate.'));
    // the map: Lyon is west and south of Kyiv, and all of it is on the drawing
    const at = (lat, lon) => [run(`mapX(${lon})`), run(`mapY(${lat})`)];
    const [lyon, kyiv] = [at(45.75, 4.85), at(50.45, 30.52)];
    assert.ok(lyon[0] < kyiv[0] && lyon[1] > kyiv[1] && lyon[1] < run('MAP_HEIGHT') && kyiv[1] > 0);
});

test('the case says whether its originals are unchanged', () => {
    const { context } = page('investigation_results.html');
    Object.assign(context, helpers, { fmtDateTime: String });
    const run = (code) => vm.runInContext(code, context);
    const at = '2026-12-27T00:00:00.000+00:00';
    assert.ok(drawn(run('custodyCheckHtml(null)')).includes('not checked yet'));
    context.check = { at, originals: 412, files: 1, lines: 900, problems_count: 0, problems: [] };
    assert.ok(drawn(run('custodyCheckHtml(check)')).includes('412 originals and 1 added file, all unchanged'));
    const what = ['changed', 'missing', 'unreadable', 'not_logged', 'no_original'];
    context.check = { ...context.check, problems_count: 30, problems: [
        ...what.map((w) => ({ what: w, file: 'originals/<img src=x>.json.gz', result_id: 'x', module: 'whois' })),
        ...['log_changed', 'log_missing', 'log_unreadable'].map((w) => ({ what: w, line: 3 }))] };
    const wrong = drawn(run('custodyCheckHtml(check)'));
    assert.ok(wrong.includes('30 problems found') && wrong.includes('and 22 more') && wrong.includes('Line 3 of the log'));
    context.lines = [
        { n: 1, at, action: 'log_started', toolkit: '1.0.0', note: 'Results sealed here' }, { n: 2, at, action: 'collected', module: 'whois', method: 'lookup' },
        { n: 3, at, action: 'assessed', module: 'whois', before: 'none', after: 'false_positive', note_changed: true },
        { n: 4, at, action: 'no_answer', module: 'whois', method: 'lookup', query: '<img src=x>', why: 'HTTP 502' },
        { n: 5, at, action: 'checked', originals_checked: 1, files_checked: 0, problems: 0 }, { n: 6, at, action: 'something_new' }];
    const log = drawn(run('custodyLinesHtml(lines)'));
    for (const said of ['not assessed → false positive', 'note changed', 'HTTP 502', '1 original unchanged', 'something new'])
        assert.ok(log.includes(said), said);
});

test('the lookup page draws a list and a recipe', () => {
    const { context } = page('lookup.html');
    Object.assign(context, helpers, { VIEWS });
    const boxes = {};
    const box = () => ({ innerHTML: '', querySelectorAll: () => [] });
    Object.assign(boxes, { found: box(), results: box() });
    context.boxes = boxes;
    const run = (code) => vm.runInContext(code, context);
    run('Object.assign(listEls, boxes); listState.found = VIEWS.list; renderList()');
    const list = drawn(boxes.found.innerHTML);
    assert.ok(list.includes('jdoe@example.com') && list.includes('not recognised') && list.includes('has no country code'));
    run(`listState.jobs = [{ module_id: 'whois', module_name: 'WHOIS', value: '<img src=x>', status: 'running' }]; renderListResults()`);
    assert.ok(drawn(boxes.results.innerHTML).includes('0 of 1 done'));
    const recipe = { id: 'r', name: 'Email, step by step', value: 'a@b.co', investigation_id: 'i', status: 'asking', error: null,
        steps: [{ name: 'Accounts', skipped: ['Hunter'], targets: ['a@b.co'], lookups: [{ name: 'Email accounts', value: 'a@b.co', status: 'completed', result_id: 'x', page: '/email-accounts' }] }],
        asking: [{ index: 0, name: 'OSINT Industries', value: 'a@b.co' }] };
    context.recipe = recipe;
    assert.ok(drawn(run('recipeRunHtml(recipe)')).includes('Run the ticked'));
});
