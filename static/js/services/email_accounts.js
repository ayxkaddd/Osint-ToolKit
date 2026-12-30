// Email accounts (/email-accounts): the sites an email address is registered on, as each site
// answers (GET /api/email-accounts/stream, SSE). The view is result_renderers.js
// renderEmailAccounts, as in the investigation. Phone accounts (/phone-accounts) is the same page
// for a phone number: its template gives the settings below in #accountsPage.
const accountsPage = {
    service: 'email_accounts',
    api: '/api/email-accounts',
    param: 'email',
    page: '/email-accounts',
    type: (value) => (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value) ? 'email' : null),
    invalid: "Couldn't check: give an email address, such as jdoe@example.com",
};
const accountsPageData = pageData('accountsPage');
if (accountsPageData) {
    Object.assign(accountsPage, accountsPageData);
    // a number written with its country code
    if (accountsPage.param === 'phone')
        accountsPage.type = (value) => (/^(\+|00)[\d\s().-]{6,}$/.test(value) ? 'phone' : null);
}
window.currentService = accountsPage.service;

const emailAccountsEls = {
    form: document.getElementById('emailAccountsForm'),
    input: document.getElementById('emailAccountsInput'),
    submit: document.getElementById('emailAccountsSubmit'),
    result: document.getElementById('emailAccountsResult'),
    checks: document.getElementById('emailAccountsChecks'),
    checkList: document.getElementById('emailAccountsCheckList'),
    selfTest: document.getElementById('emailAccountsSelfTest'),
};

// The check on screen: every answer so far by site (a re-check replaces one), and the stream
const emailAccounts = {
    subject: '', // the address (or number) asked
    results: new Map(),
    slow: new Map(), // the sites taking long: id -> {name, site, since, timeout}
    leftOut: [],
    breaches: null,
    breachesPending: false,
    running: false,
    hintsFor: null, // the saved result whose phone hints are being waited for
    following: false, // a lookup still running in the background (a job), followed through its saved result
    source: null,
    saved: null, // the saved result on screen (savedResult), which a retry adds to
    stats: {},
    total: 0,
};

// The live answers in the saved result's shape, so one view shows both
function emailAccountsData() {
    const data = { [accountsPage.param]: emailAccounts.subject, accounts: [], checks: {}, stats: emailAccounts.stats };
    if (emailAccounts.leftOut.length) data.left_out = emailAccounts.leftOut;
    if (emailAccounts.breaches) data.breaches = emailAccounts.breaches;
    emailAccounts.results.forEach((result) => {
        if (result.status === 'registered') data.accounts.push(result);
        else (data.checks[result.status] = data.checks[result.status] || []).push(result);
    });
    return data;
}

// Apple's masked phones are fetched after the search is saved (services/apple_phones_auto.py):
// until then its detail is this, which the card leaves out and the corner box says
const APPLE_PENDING = 'Fetching phone hints';
const HINTS_POLL_MS = 3000;
const HINTS_MISSES = 5; // the result may not be written yet

const applePending = () => emailAccounts.results.get('apple')?.details?.['Phone (masked)'] === APPLE_PENDING;

function followPhoneHints() {
    const saved = emailAccounts.saved;
    if (!applePending() || !saved?.result_id || emailAccounts.hintsFor === saved.result_id) return;
    emailAccounts.hintsFor = saved.result_id;
    let misses = 0;
    const ask = async () => {
        if (emailAccounts.hintsFor !== saved.result_id) return; // another search by now
        let answer = null;
        try {
            const response = await fetch(
                `/api/email-accounts/phone-hints?investigation_id=${encodeURIComponent(saved.investigation_id)}&result_id=${encodeURIComponent(saved.result_id)}`
            );
            if (response.ok) answer = await response.json();
        } catch (error) {
            // asked again below
        }
        if (emailAccounts.hintsFor !== saved.result_id) return;
        misses = answer?.running ? 0 : misses + 1;
        const apple = emailAccounts.results.get('apple');
        if (answer?.phones) {
            emailAccounts.results.set('apple', {
                ...apple,
                details: { ...apple.details, 'Phone (masked)': answer.phones },
            });
        }
        if (answer?.phones || misses >= HINTS_MISSES) {
            emailAccounts.hintsFor = null;
            queueEmailAccounts();
            return;
        }
        setTimeout(ask, HINTS_POLL_MS);
    };
    setTimeout(ask, HINTS_POLL_MS);
}

// Being used right now: text selected in it, or the mouse held down (a selection starting)
let accountsPointerDown = false;
function accountsPartInUse(element) {
    if (accountsPointerDown) return true;
    const selection = window.getSelection();
    return Boolean(
        selection && !selection.isCollapsed && selection.rangeCount && selection.getRangeAt(0).intersectsNode(element)
    );
}

// The new look of the page, put in piece by piece: a part that says the same is left alone, one in
// use waits (accountsHeldBack), and cards already on screen stay where they are, so reading,
// scrolling and copying go on while sites answer.
let accountsHeldBack = false;
function updateAccountParts(container, html) {
    const template = document.createElement('template');
    template.innerHTML = html;
    const fresh = template.content.firstElementChild;
    const current = container.firstElementChild;
    const parts = [...fresh.querySelectorAll(':scope > [data-part]')];
    parts.forEach((part) => (part.drawnFrom = part.innerHTML));
    accountsHeldBack = false;
    if (!current?.querySelector(':scope > [data-part]')) {
        container.replaceChildren(fresh);
        masonryPackAll(container);
        return;
    }
    const shown = new Map([...current.querySelectorAll(':scope > [data-part]')].map((p) => [p.dataset.part, p]));
    let before = null; // the part this one goes after
    parts.forEach((part) => {
        const old = shown.get(part.dataset.part);
        shown.delete(part.dataset.part);
        if (!old) {
            if (before) before.after(part);
            else current.prepend(part);
            masonryPackAll(part);
            before = part;
            return;
        }
        before = old;
        if (old.drawnFrom === part.drawnFrom) return;
        const cards = [old, part].map((p) => p.querySelector('[data-accounts]'));
        if (cards[0] && cards[1]) {
            // its buttons were in use: the cards are in, the part is looked at again later
            if (!updateAccountCards(...cards)) return;
        } else if (accountsPartInUse(old)) {
            accountsHeldBack = true;
            return;
        } else {
            // a list opened by hand stays open
            const open = [...old.querySelectorAll('details[data-keep-open][open]')].map((d) => d.dataset.keepOpen);
            replaceKeepingImages(old, part.innerHTML);
            old.querySelectorAll('details[data-keep-open]').forEach(
                (d) => (d.open = open.includes(d.dataset.keepOpen))
            );
            masonryPackAll(old);
        }
        old.drawnFrom = part.drawnFrom;
    });
    shown.forEach((old) => {
        if (accountsPartInUse(old)) accountsHeldBack = true;
        else old.remove();
    });
}

// New accounts are added after the others; the ones on screen are redrawn only when they say
// something else. False when the buttons over them, or one of them, couldn't be redrawn yet
function updateAccountCards(root, fresh) {
    const controls = root.querySelector('[data-accounts-controls]');
    const inUse = accountsPartInUse(controls);
    if (inUse) accountsHeldBack = true;
    else controls.replaceChildren(...fresh.querySelector('[data-accounts-controls]').childNodes);
    const shown = new Map([...root.querySelectorAll('[data-account-id]')].map((el) => [el.dataset.accountId, el]));
    const said = (el) => el.textContent.replace(/\s+/g, '');
    let waiting = false;
    let redrawn = false;
    fresh.querySelectorAll('[data-account-id]').forEach((card) => {
        const old = shown.get(card.dataset.accountId);
        if (old) {
            old.dataset.accountIndex = card.dataset.accountIndex;
            if (said(old) === said(card)) return;
            if (accountsPartInUse(old)) {
                accountsHeldBack = waiting = true;
                return;
            }
            replaceKeepingImages(old, card.innerHTML);
            redrawn = true;
            return;
        }
        if (root.dataset.view !== 'grouped') return masonryAppend(root.querySelector('.username-masonry'), card);
        const key = card.dataset.accountCategory;
        const sections = [...root.querySelectorAll('[data-account-section]')];
        let section = sections.find((s) => s.dataset.accountSection === key);
        const made = [...fresh.querySelectorAll('[data-account-section]')];
        const position = made.findIndex((s) => s.dataset.accountSection === key);
        if (!section) {
            // a category's first account: its section goes where the full page has it
            section = made[position].cloneNode(true);
            section.querySelector('.username-category-results').replaceChildren();
            const later = made.slice(position + 1).map((s) => s.dataset.accountSection);
            const next = sections.find((s) => later.includes(s.dataset.accountSection));
            root.querySelector('.username-grouped').insertBefore(section, next || null);
        }
        masonryAppend(section.querySelector('.username-category-results'), card);
        section.querySelector('.username-category-heading span').textContent =
            section.querySelectorAll('[data-account-id]').length;
    });
    if (redrawn) masonryPackAll(root);
    return !inUse && !waiting;
}

// Without the placeholder: the corner box says it
function withoutPending(data) {
    const strip = (a) => {
        if (a.id !== 'apple' || a.details?.['Phone (masked)'] !== APPLE_PENDING) return a;
        const { 'Phone (masked)': pending, ...details } = a.details;
        return { ...a, details };
    };
    return { ...data, accounts: (data.accounts || []).map(strip) };
}

function showEmailAccounts() {
    const running = emailAccounts.running || emailAccounts.following;
    // the layout chosen on this page, kept while answers come in
    const shown = emailAccountsEls.result.querySelector('[data-accounts]')?.dataset || {};
    updateAccountParts(
        emailAccountsEls.result,
        renderEmailAccounts(withoutPending(emailAccountsData()), {
            retry: !emailAccounts.following,
            running,
            view: shown.view,
            category: shown.category,
            total: emailAccounts.total,
            breachesPending: running && emailAccounts.breachesPending,
        })
    );
    showSlowSites();
}

const ACCOUNTS_REDRAW_MS = 250; // sites answer many times a second
let emailAccountsQueued = false;
function queueEmailAccounts() {
    if (emailAccountsQueued) return;
    emailAccountsQueued = true;
    setTimeout(() => {
        emailAccountsQueued = false;
        showEmailAccounts();
    }, ACCOUNTS_REDRAW_MS);
}

// What waited for the selection to end is drawn then
emailAccountsEls.result.addEventListener('pointerdown', () => (accountsPointerDown = true));
['pointerup', 'pointercancel', 'dragend', 'blur'].forEach((name) =>
    window.addEventListener(name, () => {
        accountsPointerDown = false;
        if (accountsHeldBack) queueEmailAccounts();
    })
);
document.addEventListener('selectionchange', () => accountsHeldBack && queueEmailAccounts());

// The sites that keep the lookup waiting (30 seconds and more: a browser, a solver), in one small
// box in the corner: each one's icon in grey with a spinner around it, gone when it answers.
const SLOW_SITES_SHOWN = 10;
const SLOW_SITE_AFTER_MS = 32000; // as the server (SLOW_AFTER), for a lookup joined halfway
let slowSitesTimer = null;

function slowSitesText() {
    const longest = [...emailAccounts.slow.values()].sort((a, b) => a.since - b.since)[0];
    if (!longest) return '';
    const seconds = Math.round((Date.now() - longest.since) / 1000);
    const limit = longest.timeout ? `, gives up at ${longest.timeout} s` : '';
    return `${longest.name || longest.id}: ${seconds} s${limit}`;
}

function showSlowSites() {
    let box = document.getElementById('slowSites');
    const running = emailAccounts.running || emailAccounts.following;
    const sites = running ? [...emailAccounts.slow.values()] : [];
    const hints = applePending() && (running || Boolean(emailAccounts.hintsFor));
    if (!sites.length && !hints) {
        box?.remove();
        clearInterval(slowSitesTimer);
        slowSitesTimer = null;
        return;
    }
    if (!box) {
        box = document.createElement('div');
        box.id = 'slowSites';
        box.className = 'fixed bottom-4 right-4 z-40 w-72 menu p-3 text-sm slide-in';
        box.innerHTML = `<div class="flex items-center justify-between gap-2">
                <span data-slow-title class="text-gray-200" role="status"></span>
                <button type="button" data-click="slowSitesFold" class="text-gray-500 hover:text-white w-6 h-6 shrink-0" title="Fold" aria-label="Fold or unfold the slow sites" aria-expanded="true"><i class="fas fa-chevron-down text-xs"></i></button>
            </div>
            <div data-slow-body class="mt-2 space-y-2">
                <div data-slow-icons class="flex flex-wrap gap-2"></div>
                <p data-slow-longest class="text-xs text-gray-400"></p>
                <p data-slow-hints class="text-xs text-gray-400">Fetching phone hints</p>
                <p data-slow-note class="text-xs text-gray-500">You can already work with what was found.</p>
            </div>`;
        document.body.appendChild(box);
        slowSitesTimer = setInterval(() => {
            box.querySelector('[data-slow-longest]').textContent = slowSitesText();
        }, 1000);
    }
    box.querySelector('[data-slow-title]').textContent = sites.length
        ? `Still waiting for ${sites.length} slow site${sites.length === 1 ? '' : 's'}`
        : 'Fetching phone hints';
    box.querySelector('[data-slow-hints]').classList.toggle('hidden', !(hints && sites.length));
    box.querySelector('[data-slow-longest]').classList.toggle('hidden', !sites.length);
    box.querySelector('[data-slow-note]').classList.toggle('hidden', !sites.length);
    box.querySelector('[data-slow-longest]').textContent = slowSitesText();
    const icons = box.querySelector('[data-slow-icons]');
    // the ones already there keep spinning
    const drawn = new Map([...icons.children].map((el) => [el.dataset.slow, el]));
    // Apple first, so it is never among the ones only counted
    const spinning = hints ? [{ id: 'apple-hints', name: 'Apple', site: 'apple.com' }, ...sites] : sites;
    spinning.slice(0, SLOW_SITES_SHOWN).forEach((site) => {
        if (drawn.delete(site.id)) return;
        icons.insertAdjacentHTML(
            'beforeend',
            `<span data-slow="${escapeAttr(site.id)}" class="relative w-9 h-9 flex items-center justify-center" title="${escapeAttr(site.name || site.id)}">
                <span class="absolute inset-0 rounded-full border-2 border-gray-700 border-t-purple-400 animate-spin"></span>
                <span class="flex grayscale opacity-60">${mailboxIcon(site.name, `x@${site.site}`, 'w-4 h-4')}</span>
            </span>`
        );
    });
    drawn.forEach((el) => el.remove());
    icons.querySelector('[data-slow=""]')?.remove();
    const more = spinning.length - SLOW_SITES_SHOWN;
    if (more > 0)
        icons.insertAdjacentHTML(
            'beforeend',
            `<span data-slow="" class="self-center text-xs text-gray-400">+${more}</span>`
        );
}

function slowSitesFold() {
    const folded = document.querySelector('#slowSites [data-slow-body]').classList.toggle('hidden');
    this.setAttribute('aria-expanded', String(!folded));
    this.title = folded ? 'Unfold' : 'Fold';
    this.firstElementChild.className = `fas ${folded ? 'fa-chevron-up' : 'fa-chevron-down'} text-xs`;
}

registerActions({ slowSitesFold });

// checks: only these again (a re-check), keeping the other answers on screen
function runEmailAccounts(checks = null) {
    const subject = checks ? emailAccounts.subject : emailAccountsEls.input.value.trim();
    if (!subject || emailAccounts.running) return;
    emailAccounts.source?.close();
    emailAccounts.following = false;
    emailAccounts.slow = new Map();
    if (!checks) {
        emailAccountsEls.result.replaceChildren();
        emailAccounts.subject = subject;
        emailAccounts.results = new Map();
        emailAccounts.leftOut = [];
        emailAccounts.breaches = null;
        emailAccounts.breachesPending = false;
        emailAccounts.stats = {};
        emailAccounts.saved = null;
        emailAccounts.hintsFor = null;
    }
    const only = (checks || []).map((id) => `&checks=${encodeURIComponent(id)}`).join('');
    const source = new EventSource(
        `${accountsPage.api}/stream?${accountsPage.param}=${encodeURIComponent(subject)}${only}${savedResult.retryQuery(emailAccounts.saved)}`
    );
    emailAccounts.source = source;
    savedResult.listen(source, (saved) => {
        if (emailAccounts.source === source) emailAccounts.saved = saved;
    });
    emailAccounts.running = true;
    emailAccountsEls.submit.disabled = true;
    queueEmailAccounts();
    const finish = (problem) => {
        source.close();
        if (emailAccounts.source !== source) return;
        emailAccounts.source = null;
        emailAccounts.running = false;
        emailAccountsEls.submit.disabled = false;
        followPhoneHints();
        queueEmailAccounts();
        recheckEarlierEmailAccounts();
        if (problem) showTemporaryNotification(problem, 'error');
        else if (checks) {
            const still = [...emailAccounts.results.values()].filter((r) => r.status === 'error').length;
            showTemporaryNotification(
                still
                    ? `Retried - ${still} site${still === 1 ? '' : 's'} still couldn't tell`
                    : 'Retried - every site answered this time',
                still ? 'info' : 'success'
            );
        }
    };
    source.onmessage = (message) => {
        let event;
        try {
            event = JSON.parse(message.data);
        } catch (error) {
            return;
        }
        if (emailAccounts.source !== source) return source.close();
        const data = event.data || {};
        if (event.event_type === 'started') {
            if (!checks) {
                emailAccounts.leftOut = data.left_out || [];
                emailAccounts.total = (data.checks || []).length;
                emailAccounts.breachesPending = Boolean(data.breaches);
            }
        } else if (event.event_type === 'site_slow') {
            emailAccounts.slow.set(data.id, { ...data, since: Date.now() - (data.after || 0) * 1000 });
            showSlowSites();
        } else if (event.event_type === 'site_result') {
            emailAccounts.slow.delete(data.id);
            emailAccounts.results.set(data.id, data);
            queueEmailAccounts();
        } else if (event.event_type === 'breaches') {
            emailAccounts.breaches = data;
            queueEmailAccounts();
        } else if (event.event_type === 'completed') {
            if (!checks) emailAccounts.stats = { duration: data.duration };
            finish();
        } else if (event.event_type === 'error') finish(data.message || 'The check failed');
    };
    // a bad address is answered with 422 before the stream starts
    source.onerror = () => finish(accountsPage.invalid);
}

function emailAccountsRetry() {
    const failed = [...emailAccounts.results.values()].filter((r) => r.status === 'error');
    if (failed.length) runEmailAccounts(failed.map((r) => r.id));
}

registerActions({ emailAccountsRetry });

// The sites and their self-test
const EMAIL_CHECK_HEALTH = {
    ok: ['text-emerald-300', 'works'],
    says_yes: ['text-red-300', 'says yes to anything: left out'],
    misses: ['text-amber-300', 'missed a registered address'],
    blocked: ['text-amber-300', 'blocked or not answering'],
    skipped: ['text-gray-500', 'not tested'],
};

function showEmailChecks(checks) {
    emailAccountsEls.checkList.innerHTML = `<div class="grid md:grid-cols-2 gap-x-6 gap-y-1">${checks
        .map((c) => {
            const [cls, label] = EMAIL_CHECK_HEALTH[c.health] || [
                'text-gray-500',
                c.id === 'google' ? 'not tested (your Google session)' : 'not tested yet',
            ];
            const when = c.tested_at ? ` · ${timeAgo(new Date(c.tested_at * 1000).toISOString())}` : '';
            return `<div class="flex items-center gap-2 min-w-0" title="${escapeAttr(c.health_detail || c.note || '')}">
                ${mailboxIcon(c.name, `x@${c.site}`, 'w-5 h-5')}
                <span class="text-gray-200 truncate">${escapeHtml(c.name)}</span>
                <span class="text-xs ${cls} truncate">${escapeHtml(label)}${escapeHtml(when)}</span>
            </div>`;
        })
        .join('')}</div>`;
}

async function loadEmailChecks() {
    try {
        const response = await fetch(`${accountsPage.api}/checks`);
        if (response.ok) showEmailChecks((await response.json()).checks || []);
    } catch (error) {
        // the list is extra: the page works without it
    }
}

emailAccountsEls.selfTest.addEventListener('click', async () => {
    const button = emailAccountsEls.selfTest;
    button.disabled = true;
    button.innerHTML = '<i class="fas fa-spinner fa-spin mr-1.5"></i>Testing';
    try {
        const response = await fetch(`${accountsPage.api}/selftest`, { method: 'POST' });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        showEmailChecks((await response.json()).checks || []);
    } catch (error) {
        showTemporaryNotification(`The self-test failed: ${error.message}`, 'error');
    } finally {
        button.disabled = false;
        button.innerHTML = '<i class="fas fa-vial mr-1.5"></i>Test the checks now';
    }
});
emailAccountsEls.checks.addEventListener('toggle', () => emailAccountsEls.checks.open && loadEmailChecks());

// record.running: a lookup still going in the background; the page loads it again as it goes
window.loadResultIntoView = (data, record) => {
    if (!data || typeof data !== 'object') return;
    emailAccounts.source?.close();
    emailAccounts.source = null;
    emailAccounts.running = false;
    // the same lookup, followed while it runs, is updated in place; another one is drawn anew
    if (!emailAccounts.following || emailAccounts.subject !== (data[accountsPage.param] || ''))
        emailAccountsEls.result.replaceChildren();
    emailAccounts.following = Boolean(record?.running);
    const waited = emailAccounts.slow;
    emailAccounts.slow = new Map(
        (data.checks?.waiting || []).map((site) => [
            site.id,
            waited.get(site.id) || { ...site, since: Date.now() - SLOW_SITE_AFTER_MS },
        ])
    );
    emailAccounts.total = data.stats?.sites || 0;
    emailAccounts.breachesPending = emailAccounts.following && accountsPage.param === 'email' && !data.breaches;
    emailAccounts.subject = data[accountsPage.param] || '';
    emailAccounts.stats = data.stats || {};
    emailAccounts.saved = savedResult.fromRecord(record);
    emailAccounts.leftOut = data.left_out || [];
    emailAccounts.breaches = data.breaches || null;
    emailAccounts.results = new Map();
    (data.accounts || []).forEach((a) => emailAccounts.results.set(a.id, a));
    Object.entries(data.checks || {}).forEach(([status, entries]) => {
        if (status === 'waiting') return; // no answer yet
        (entries || []).forEach((entry) => emailAccounts.results.set(entry.id, { ...entry, status }));
    });
    emailAccountsEls.input.value = emailAccounts.subject;
    clearPhoneAccountSuggestions();
    if (emailAccounts.hintsFor !== emailAccounts.saved?.result_id) emailAccounts.hintsFor = null;
    if (!emailAccounts.following) followPhoneHints();
    showEmailAccounts();
};

const phoneAccountsSuggestions = document.getElementById('phoneAccountsSuggestions');
let phoneAccountsSuggestionRequest;

function clearPhoneAccountSuggestions() {
    phoneAccountsSuggestionRequest?.abort();
    if (phoneAccountsSuggestions) phoneAccountsSuggestions.replaceChildren();
}

if (phoneAccountsSuggestions) {
    emailAccountsEls.input.addEventListener('input', clearPhoneAccountSuggestions);
    phoneAccountsSuggestions.addEventListener('click', (event) => {
        const choice = event.target.closest('[data-lookup-suggest]');
        if (!choice) return;
        emailAccountsEls.input.value = choice.dataset.lookupSuggest;
        emailAccountsEls.input.dispatchEvent(new Event('input', { bubbles: true }));
        emailAccountsEls.input.focus();
    });
}

async function suggestPhoneAccountNumbers(number) {
    const request = new AbortController();
    phoneAccountsSuggestionRequest = request;
    let suggestions = [];
    try {
        const response = await fetch(`/api/lookup/detect?q=${encodeURIComponent(number)}`, { signal: request.signal });
        if (response.ok) suggestions = (await response.json()).suggestions || [];
    } catch (error) {
        // The country-code hint is still available if suggestions could not be loaded.
    } finally {
        if (phoneAccountsSuggestionRequest === request) phoneAccountsSuggestionRequest = null;
    }
    if (request.signal.aborted || emailAccountsEls.input.value.trim() !== number) return;
    if (suggestions.length) phoneAccountsSuggestions.innerHTML = phoneSuggestionsHtml(suggestions);
    else showTemporaryNotification(accountsPage.invalid, 'error');
}

emailAccountsEls.form.addEventListener('submit', (event) => {
    event.preventDefault();
    const subject = emailAccountsEls.input.value.trim();
    if (!subject || emailAccounts.running) return;
    clearPhoneAccountSuggestions();
    if (phoneAccountsSuggestions && !/^(\+|00)/.test(subject)) {
        suggestPhoneAccountNumbers(subject);
        return;
    }
    runEmailAccounts();
});

// Already looked up in this investigation
const recheckEarlierEmailAccounts = watchEarlierLookups({
    input: emailAccountsEls.input,
    note: document.getElementById('earlierLookup'),
    type: accountsPage.type,
    counts: (lookup) => lookup.service === accountsPage.service,
    page: accountsPage.page,
});
