// The button that saves a page as proof: one click saves, the next ones open what is saved.
import assert from 'node:assert/strict';
import { test } from 'node:test';

const CASE = '0b8f8f7e-5a53-4a53-9d0e-0123456789ab';
const listeners = {};
const none = () => {};
const element = () => ({ className: '', dataset: {}, style: {}, classList: { add: none, remove: none, toggle: none },
    setAttribute: none, append: none, appendChild: none, addEventListener: none, remove: none, querySelector: () => element(), querySelectorAll: () => [] });
const icon = { className: '' };
const button = { dataset: { proof: 'github.com/jdoe' }, querySelector: () => icon, setAttribute: none, title: '', disabled: false };
globalThis.window = globalThis;
globalThis.localStorage = { getItem: () => null, setItem: none, removeItem: none };
globalThis.location = { hash: '', search: '', pathname: '/', href: 'http://localhost/', origin: 'http://localhost' };
globalThis.addEventListener = none;
globalThis.requestAnimationFrame = none;
globalThis.Element = class {};
globalThis.MutationObserver = class { observe() {} };
globalThis.document = { ...element(), body: element(), documentElement: element(), readyState: 'complete', visibilityState: 'visible',
    createElement: element, getElementById: () => null, dispatchEvent: none,
    addEventListener: (name, run) => (listeners[name] ||= []).push(run),
    querySelector: (s) => (s === '[data-proof]' ? button : null), querySelectorAll: (s) => (s === '[data-proof]' ? [button] : []) };
globalThis.pageInvestigationId = CASE;
const asked = [];
let answer = () => ({});
globalThis.fetch = async (url, options = {}) => {
    asked.push(`${options.method || 'GET'} ${url}`);
    return { ok: true, status: 200, json: async () => answer(url, options) };
};
const opened = [];
globalThis.open = (url) => opened.push(url);

const { pageKey, proofButton, savePageProof } = await import('../static/js/lib/proof.js');
const captures = () => asked.filter((a) => a.startsWith('POST') && a.endsWith('/capture')).length;
const settle = () => new Promise((done) => setTimeout(done, 10));

test('one page written two ways is one page', () => {
    assert.equal(pageKey('https://GitHub.com/jdoe/'), pageKey('http://github.com:80/jdoe'));
    assert.notEqual(pageKey('https://github.com/jdoe'), pageKey('https://github.com/jdoe?tab=stars'));
});

test('a second click never saves twice, and opens the saved page', async () => {
    answer = (url) => (url.endsWith('/captures') ? { pages: [] } : { result_id: 'r1', title: 'jdoe', status: 200, saved_at: '2026-12-24T15:15:39' });
    assert.match(proofButton('https://github.com/jdoe'), /fa-camera/);
    await settle();
    const first = savePageProof('https://github.com/jdoe');
    assert.ok(button.disabled && icon.className.includes('fa-spinner'));
    await savePageProof('https://github.com/jdoe/'); // while the first is being saved
    await first;
    assert.equal(captures(), 1);
    assert.ok(!button.disabled && icon.className.includes('fa-check'));
    assert.match(button.title, /^Page already saved .*click to open it, right-click to save it again$/);
    await savePageProof('https://github.com/jdoe');
    assert.equal(captures(), 1);
    assert.deepEqual(opened, [`/api/investigations/${CASE}/view#result-r1`]);
    assert.match(proofButton('https://github.com/jdoe'), /already saved/); // drawn again: still said
    answer = () => ({ result_id: 'r2', title: 'jdoe', status: 200, saved_at: '2026-12-25T15:15:39' });
    await savePageProof('https://github.com/jdoe', '', null, true); // "Save again" of its menu
    assert.equal(captures(), 2);
    await savePageProof('https://github.com/jdoe');
    assert.deepEqual(opened.slice(1), [`/api/investigations/${CASE}/view#result-r2`]); // the newest opens
});

test('once it is deleted from the case it can be saved again', async () => {
    answer = () => ({ pages: [] });
    listeners['case:removed'].forEach((run) => run());
    await settle();
    assert.ok(icon.className.includes('fa-camera') && button.title.startsWith('Save the page'));
});
