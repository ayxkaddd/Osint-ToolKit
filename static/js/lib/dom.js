// HTML escaping, data-click actions, page data, dates, clipboard, notifications and the confirm window.

// ---------------------------------------------------------------------------
// HTML-escaping helpers. Use these before interpolating any externally-sourced
// value (OSINT results, user input, API data) into innerHTML / template
// literals to prevent stored/reflected XSS in the analyst's session.
// ---------------------------------------------------------------------------
export function escapeHtml(value) {
    if (value === null || value === undefined) return '';
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

// Escape for use inside a double-quoted HTML attribute.
export function escapeAttr(value) {
    return escapeHtml(value);
}

// Return url only if it uses a safe scheme (http/https/mailto/tel); else "".
// Prevents javascript:/data: URLs from external data landing in href.
export function safeUrl(url) {
    if (!url) return '';
    const s = String(url).trim();
    if (/^(https?:|mailto:|tel:)/i.test(s)) return s;
    if (/^\//.test(s)) return s; // site-relative
    if (/^[a-z][a-z0-9+.-]*:/i.test(s)) return ''; // some other scheme -> reject
    return 'https://' + s; // bare domain
}

// ---------------------------------------------------------------------------
// Event handlers in markup. The Content-Security-Policy (main.py) blocks inline
// on…="" handlers, so markup names a registered action instead:
//   data-click="name"      on click: name.call(element, ...args)
//   data-args="..."        the arguments as a JSON array: data-args="${clickArgs(a, b)}"
//   data-backdrop          only clicks on the element itself, not inside it (modal backdrops)
//   data-submit="name"     on form submit: name.call(form, event)
//   data-img-error="name"  when an image fails to load: name.call(img, img)
// Page scripts and plugin renderers add theirs with registerActions({ name: fn }).
// The innermost element with data-click handles a click, so a button inside a
// clickable card doesn't also open the card.
// ---------------------------------------------------------------------------
const ACTIONS = Object.create(null);

// What a site icon shows when no source has one: a globe in the theme's gray-500
export const SITE_ICON_PLACEHOLDER = `data:image/svg+xml,${encodeURIComponent(
    "<svg xmlns='http://www.w3.org/2000/svg' width='24' height='24' viewBox='0 0 24 24' fill='none' stroke='#6e7189' stroke-width='1.6' " +
        "stroke-linecap='round'><circle cx='12' cy='12' r='9'/><path d='M3 12h18M12 3c2.4 2.6 3.6 5.6 3.6 9s-1.2 6.4-3.6 9" +
        "c-2.4-2.6-3.6-5.6-3.6-9s1.2-6.4 3.6-9z'/></svg>"
)}`;

export function registerActions(actions) {
    Object.assign(ACTIONS, actions);
}

export function clickArgs(...values) {
    return escapeAttr(JSON.stringify(values));
}

function runAction(name, element, args) {
    const action = ACTIONS[name];
    if (typeof action !== 'function') {
        console.error(`No action named "${name}" (registerActions)`);
        return;
    }
    return action.apply(element, args);
}

// Site icons the toolkit is still downloading (it answers 404 meanwhile): site -> its <img>s.
// One request asks about all of them, so icons never hold the browser's few connections.
const ICONS_ASK_MS = 700;
const ICONS_ASK_MAX = 40; // then the icon counts as missing
const waitingIcons = new Map();
let iconsTimer = null;

function waitForIcon(site, img) {
    const waiting = waitingIcons.get(site) || { images: new Set(), asked: 0 };
    waiting.images.add(img);
    waitingIcons.set(site, waiting);
    iconsTimer ??= setTimeout(askForIcons, ICONS_ASK_MS);
}

async function askForIcons() {
    // images taken off the page meanwhile need no answer
    waitingIcons.forEach(({ images }, site) => {
        images.forEach((img) => img.isConnected || images.delete(img));
        if (!images.size) waitingIcons.delete(site);
    });
    const sites = [...waitingIcons.keys()].slice(0, 100);
    let states = {};
    if (sites.length) {
        try {
            const response = await fetch(`/api/oi/icons?domains=${encodeURIComponent(sites.join(','))}`);
            if (response.ok) states = await response.json();
        } catch {
            // asked again below
        }
    }
    sites.forEach((site) => {
        const waiting = waitingIcons.get(site);
        waiting.asked += 1;
        const state = states[site] || 'pending';
        if (state === 'pending' && waiting.asked < ICONS_ASK_MAX) {
            // to the end, so with more than 100 waiting each gets its turn
            waitingIcons.delete(site);
            waitingIcons.set(site, waiting);
            return;
        }
        waitingIcons.delete(site);
        waiting.images.forEach((img) => {
            if (state === 'ready') img.src = `/api/oi/icon/${encodeURIComponent(site)}?ready=1`;
            else nextSiteIcon(img);
        });
    });
    iconsTimer = waitingIcons.size ? setTimeout(askForIcons, ICONS_ASK_MS) : null;
}

// The next address to try for a site icon that has none in the toolkit's cache
function nextSiteIcon(img) {
    if (img.dataset.next) {
        img.src = img.dataset.next;
        img.removeAttribute('data-next');
        delete img.dataset.waited;
        return;
    }
    if (img.dataset.site) {
        img.referrerPolicy = 'no-referrer';
        img.src = img.dataset.google
            ? SITE_ICON_PLACEHOLDER
            : `https://www.google.com/s2/favicons?domain=${encodeURIComponent(img.dataset.site)}&sz=64`;
        img.dataset.google = '1';
        return;
    }
    img.style.display = 'none';
    if (img.nextElementSibling) img.nextElementSibling.style.display = 'flex';
}

registerActions({
    // clickable area that does nothing itself, so the card around it isn't opened
    none() {},
    removeParent() {
        this.parentElement.remove();
    },
    removeClosest(selector) {
        this.closest(selector)?.remove();
    },
    hideImage(img) {
        img.style.display = 'none';
    },
    removeImage(img) {
        img.remove();
    },
    // site icons: a site's icon from the toolkit's cache (/api/oi/icon/<domain>), waited for while
    // it downloads; then the next address to try (data-next), Google's favicon service, a globe;
    // anything else shows what is placed after the image
    siteIconFailed(img) {
        // what the page asked for, so a redraw keeps this image (keepLoadedImages) whatever it shows now
        img.dataset.origin = img.dataset.origin || img.getAttribute('src') || '';
        const cached = /\/api\/oi\/icon\/([^/?#]+)/.exec(img.getAttribute('src') || '');
        if (cached) {
            if (!img.dataset.next) img.dataset.site = img.dataset.site || decodeURIComponent(cached[1]);
            if (!img.dataset.waited) {
                // perhaps not downloaded yet: the globe until the toolkit says
                img.dataset.waited = '1';
                img.src = SITE_ICON_PLACEHOLDER;
                waitForIcon(decodeURIComponent(cached[1]), img);
                return;
            }
        }
        nextSiteIcon(img);
    },
});

document.addEventListener('click', (event) => {
    const element = event.target.closest?.('[data-click]');
    if (!element || (element.hasAttribute('data-backdrop') && event.target !== element)) return;
    let args = [];
    try {
        args = element.dataset.args ? JSON.parse(element.dataset.args) : [];
    } catch (e) {
        console.error('Bad data-args', element.dataset.args);
    }
    runAction(element.dataset.click, element, args);
});

document.addEventListener('submit', (event) => {
    const form = event.target.closest?.('[data-submit]');
    if (form) runAction(form.dataset.submit, form, [event]);
});

// Image errors don't bubble, so this listens in the capture phase. Once per address: a
// fallback may set another src, which can fail again.
function handleImageError(img) {
    const src = img.getAttribute('src') || '';
    if (img.dataset.imgErrorFor === src) return;
    img.dataset.imgErrorFor = src;
    runAction(img.dataset.imgError, img, [img]);
}

document.addEventListener(
    'error',
    (event) => {
        if (event.target instanceof HTMLImageElement && event.target.dataset.imgError) handleImageError(event.target);
    },
    true
);

// ...and images in the page itself may have failed before this script ran
document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('img[data-img-error]').forEach((img) => {
        if (img.complete && img.naturalWidth === 0 && img.getAttribute('src')) handleImageError(img);
    });
});

// Data a template hands to its script, as <script type="application/json" id="...">:
// it isn't run, so the Content-Security-Policy allows it
export function pageData(id) {
    const element = document.getElementById(id);
    return element ? JSON.parse(element.textContent) : null;
}

// Pictures already on screen are carried over when a part of the page is rebuilt: an
// <img> in `fresh` with the same src as one in `old` is swapped for the old element,
// which keeps its loaded (or loading) image instead of blinking while it loads again.
export function keepLoadedImages(old, fresh) {
    // src -> the old <img>s showing it (a card can show the same site icon twice)
    const shown = new Map();
    old.querySelectorAll('img[src]').forEach((img) => {
        const src = img.dataset.origin || img.getAttribute('src');
        const failed = img.complete && img.naturalWidth === 0;
        if (!failed) shown.set(src, [...(shown.get(src) || []), img]);
    });
    fresh.querySelectorAll('img[src]').forEach((img) => {
        const kept = (shown.get(img.getAttribute('src')) || []).shift();
        if (kept) img.replaceWith(kept);
    });
}

// container.innerHTML = html, without reloading the pictures it already shows
export function replaceKeepingImages(container, html) {
    const template = document.createElement('template');
    template.innerHTML = html;
    keepLoadedImages(container, template.content);
    container.replaceChildren(template.content);
}

// Dates look the same everywhere: "Nov 11, 2026, 11:47 AM" in the reader's own locale
// (month by name, so 11/12 can't be read two ways). `seconds` for message times.
export function fmtDateTime(value, seconds = false) {
    const date = value instanceof Date ? value : new Date(value);
    if (value === null || value === undefined || value === '' || isNaN(date)) return '';
    return date.toLocaleString([], { dateStyle: 'medium', timeStyle: seconds ? 'medium' : 'short' });
}

export function fmtDate(value) {
    const date = value instanceof Date ? value : new Date(value);
    if (value === null || value === undefined || value === '' || isNaN(date)) return '';
    return date.toLocaleDateString([], { dateStyle: 'medium' });
}

export function timeAgo(date) {
    const seconds = Math.floor((new Date() - new Date(date)) / 1000);
    const units = [
        [31536000, 'year'],
        [2592000, 'month'],
        [86400, 'day'],
        [3600, 'hour'],
        [60, 'minute'],
    ];
    for (const [size, name] of units) {
        const n = Math.floor(seconds / size);
        if (n >= 1) return `${n} ${name}${n > 1 ? 's' : ''} ago`;
    }
    return 'just now';
}

// ---------------------------------------------------------------------------
// Clipboard: renderers add data-copy="<escaped value>" to a clickable element
// instead of inlining the value into an onclick JS string.
// ---------------------------------------------------------------------------
export async function copyTextToClipboard(text) {
    try {
        if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(text);
            return true;
        }
    } catch (e) {
        /* fall through to legacy path */
    }
    try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
        return true;
    } catch (e) {
        return false;
    }
}

document.addEventListener('click', (event) => {
    const el = event.target.closest('[data-copy]');
    if (!el) return;
    event.preventDefault();
    copyTextToClipboard(el.getAttribute('data-copy') || '').then((ok) => {
        showTemporaryNotification(ok ? 'Copied to clipboard' : 'Copy failed', ok ? 'success' : 'error');
    });
});

// ---------------------------------------------------------------------------
// Notifications
// ---------------------------------------------------------------------------
export function showTemporaryNotification(message, type = 'success') {
    const notification = document.createElement('div');
    const bgColor = type === 'success' ? 'bg-green-600' : type === 'info' ? 'bg-gray-700' : 'bg-red-600';
    notification.className = `toast fixed bottom-4 right-4 ${bgColor} text-white px-5 py-3 rounded-lg shadow-lg z-[60] max-w-md`;
    notification.innerHTML = `
        <div class="flex items-center space-x-2 text-sm">
            <i class="fas ${type === 'success' ? 'fa-check-circle' : type === 'info' ? 'fa-info-circle' : 'fa-exclamation-circle'}"></i>
            <span>${escapeHtml(message)}</span>
        </div>
    `;
    document.body.appendChild(notification);
    requestAnimationFrame(() => notification.classList.add('toast-visible'));
    // Errors often carry instructions (e.g. "GHunt is not logged in") - keep them longer
    setTimeout(
        () => {
            notification.classList.remove('toast-visible');
            setTimeout(() => notification.remove(), 250);
        },
        type === 'error' || String(message).length > 80 ? 6000 : 2800
    );
}

// ---------------------------------------------------------------------------
// Confirmation window in the app's style, instead of the browser's confirm().
//   if (!(await appConfirm('Delete this result?', { danger: true, confirmLabel: 'Delete' }))) return;
// options: title, confirmLabel, cancelLabel, danger (red button; Cancel has the focus, so
// Enter can't delete by accident). Resolves true/false; Escape or a click outside is Cancel.
// ---------------------------------------------------------------------------
export function appConfirm(message, options = {}) {
    const { title = 'Are you sure?', confirmLabel = 'OK', cancelLabel = 'Cancel', danger = false } = options;
    document.getElementById('appConfirm')?.dispatchEvent(new Event('app-confirm-cancel'));
    const before = document.activeElement;
    const overlay = document.createElement('div');
    overlay.id = 'appConfirm';
    overlay.className = 'modal fixed inset-0 bg-black/70 flex items-center justify-center z-[90] p-4';
    overlay.setAttribute('role', 'alertdialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.innerHTML = `
        <div class="modal-panel bg-gray-900 rounded-lg p-6 max-w-md w-full border border-gray-800">
            <h2 id="appConfirmTitle" class="text-lg font-semibold text-white">${escapeHtml(title)}</h2>
            <p class="mt-2 text-sm text-gray-300 whitespace-pre-line break-words">${escapeHtml(message)}</p>
            <div class="flex justify-end gap-3 mt-6">
                <button type="button" data-confirm-answer="no" class="btn-secondary focus:outline-none focus:ring-2 focus:ring-gray-500">${escapeHtml(cancelLabel)}</button>
                <button type="button" data-confirm-answer="yes"
                    class="${danger ? 'btn-danger focus:ring-red-400' : 'btn-primary !py-2 !px-4 text-sm focus:ring-purple-400'} focus:outline-none focus:ring-2">${escapeHtml(confirmLabel)}</button>
            </div>
        </div>`;
    overlay.setAttribute('aria-labelledby', 'appConfirmTitle');
    document.body.appendChild(overlay);
    requestAnimationFrame(() => overlay.classList.add('modal-open'));
    const buttons = [...overlay.querySelectorAll('[data-confirm-answer]')];
    (danger ? buttons[0] : buttons[1]).focus();

    return new Promise((resolve) => {
        let answered = false;
        const finish = (answer) => {
            if (answered) return;
            answered = true;
            document.removeEventListener('keydown', onKey, true);
            overlay.classList.remove('modal-open');
            setTimeout(() => overlay.remove(), 150);
            if (before && typeof before.focus === 'function' && document.contains(before)) before.focus();
            resolve(answer);
        };
        // Escape and Tab stay in this window: other windows under it keep their own keys
        const onKey = (event) => {
            if (event.key === 'Escape') {
                event.preventDefault();
                event.stopImmediatePropagation();
                finish(false);
            } else if (event.key === 'Tab') {
                event.preventDefault();
                const next = buttons[(buttons.indexOf(document.activeElement) + 1) % buttons.length];
                next.focus();
            }
        };
        document.addEventListener('keydown', onKey, true);
        overlay.addEventListener('app-confirm-cancel', () => finish(false), { once: true });
        overlay.addEventListener('click', (event) => {
            const answer = event.target.closest('[data-confirm-answer]');
            if (answer) finish(answer.dataset.confirmAnswer === 'yes');
            else if (event.target === overlay) finish(false);
        });
    });
}

// ---------------------------------------------------------------------------
// The login ran out (24 hours without using the app): one bar says so, with a link to
// log in again in a new tab, instead of every request on the page failing on its own.
// The server renews the login while the app is used (main.py), so this is rare.
// ---------------------------------------------------------------------------
export function watchSession() {
    const nativeFetch = window.fetch.bind(window);
    let bar = null;
    window.fetch = async (...args) => {
        const response = await nativeFetch(...args);
        if (response.status === 401) {
            response
                .clone()
                .json()
                .then((data) => {
                    if (data && data.detail === 'Not authenticated') showSessionEnded();
                })
                .catch(() => {});
        } else if (bar && response.ok) {
            bar.remove(); // logged in again (in another tab): requests work again
            bar = null;
        }
        return response;
    };

    function showSessionEnded() {
        if (bar) return;
        bar = document.createElement('div');
        bar.setAttribute('role', 'alert');
        bar.className =
            'fixed top-0 inset-x-0 z-[95] bg-amber-950 border-b border-amber-800 text-amber-100 text-sm px-4 py-2 flex items-center justify-center gap-3';
        bar.innerHTML = `<i class="fas fa-lock" aria-hidden="true"></i><span>Your login ran out: nothing on this page is saved until you log in again.</span><a href="/" target="_blank" rel="noopener" class="underline font-medium">Log in in a new tab</a>`;
        document.body.appendChild(bar);
    }
}
