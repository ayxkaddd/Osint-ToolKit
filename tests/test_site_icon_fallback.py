"""A site icon that doesn't load (static/js/lib/dom.js siteIconFailed): the toolkit's cache
(waited for while it downloads), then Google's favicon service, then a globe; never text. Run in node with a stand-in document."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

DOM = Path(__file__).resolve().parent.parent / "static" / "js" / "lib" / "dom.js"

SCRIPT = """
const listeners = {};
globalThis.document = { addEventListener: (type, fn) => (listeners[type] ??= []).push(fn), querySelectorAll: () => [] };
globalThis.HTMLImageElement = class {
    constructor(src, dataset) { this.attrs = { src }; this.dataset = dataset; this.style = {}; this.isConnected = true; }
    getAttribute(name) { return this.attrs[name]; }
    removeAttribute(name) { delete this.dataset[name.replace(/^data-/, '')]; }
    get src() { return this.attrs.src; }
    set src(value) { this.attrs.src = value; }
};
const asked = [];
const answers = [{ 'example.com': 'pending', 'new.test': 'pending' }, { 'example.com': 'missing', 'new.test': 'ready' }];
globalThis.fetch = async (url) => (asked.push(url), { ok: true, json: async () => answers[asked.length - 1] });
const realTimeout = setTimeout;
globalThis.setTimeout = (fn) => realTimeout(fn, 1);
const dom = await import(process.argv[1]);
const fail = (img) => listeners.error.forEach((fn) => fn({ target: img }));
const icon = new HTMLImageElement('/api/oi/icon/example.com', { imgError: 'siteIconFailed' });
const fresh = new HTMLImageElement('/api/oi/icon/new.test', { imgError: 'siteIconFailed' });
const gone = new HTMLImageElement('/api/oi/icon/gone.test', { imgError: 'siteIconFailed' });
[icon, fresh, gone].forEach(fail);
gone.isConnected = false;
const seen = [icon.src];
await new Promise((done) => realTimeout(done, 100));
seen.push(icon.src);
for (let i = 0; i < 2; i++) { fail(icon); seen.push(icon.src); }
// a profile picture that isn't a site icon still shows what is placed after it
const sibling = { style: {} };
const picture = new HTMLImageElement('https://cdn.test/a.jpg', { imgError: 'siteIconFailed' });
picture.nextElementSibling = sibling;
fail(picture);
console.log(JSON.stringify({ seen, asked, ready: fresh.src, origin: icon.dataset.origin, placeholder: dom.SITE_ICON_PLACEHOLDER,
                             picture: [picture.style.display, sibling.style.display] }));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_site_icon_falls_back_to_google_then_a_globe():
    run = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, str(DOM)], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=30)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    google = "https://www.google.com/s2/favicons?domain=example.com&sz=64"
    assert out["seen"] == [out["placeholder"], google, out["placeholder"], out["placeholder"]]
    # one request for all of them, none for an image no longer on the page, and none once answered
    assert out["asked"] == ["/api/oi/icons?domains=example.com%2Cnew.test"] * 2
    assert out["ready"] == "/api/oi/icon/new.test?ready=1"
    assert out["placeholder"].startswith("data:image/svg+xml,")
    assert out["origin"] == "/api/oi/icon/example.com"         # a redraw keeps the image by what was asked
    assert out["picture"] == ["none", "flex"]
