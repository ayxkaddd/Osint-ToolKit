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
    leftOut: [],
    breaches: null,
    breachesPending: false,
    running: false,
    following: false, // a lookup still running in the background (a job), followed through its saved result
    source: null,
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

function showEmailAccounts() {
    // a list opened by hand stays open while answers keep coming
    const open = new Set(
        [...emailAccountsEls.result.querySelectorAll('details[data-keep-open][open]')].map((d) => d.dataset.keepOpen)
    );
    const running = emailAccounts.running || emailAccounts.following;
    // the layout chosen on this page, kept while answers come in
    const shown = emailAccountsEls.result.querySelector('[data-accounts]')?.dataset || {};
    replaceKeepingImages(
        emailAccountsEls.result,
        renderEmailAccounts(emailAccountsData(), {
            retry: !emailAccounts.following,
            running,
            view: shown.view,
            category: shown.category,
            total: emailAccounts.total,
            breachesPending: running && emailAccounts.breachesPending,
        })
    );
    emailAccountsEls.result
        .querySelectorAll('details[data-keep-open]')
        .forEach((d) => open.has(d.dataset.keepOpen) && (d.open = true));
    masonryPackAll(emailAccountsEls.result);
}

let emailAccountsQueued = false;
function queueEmailAccounts() {
    if (emailAccountsQueued) return;
    emailAccountsQueued = true;
    requestAnimationFrame(() => {
        emailAccountsQueued = false;
        showEmailAccounts();
    });
}

// checks: only these again (a re-check), keeping the other answers on screen
function runEmailAccounts(checks = null) {
    const subject = checks ? emailAccounts.subject : emailAccountsEls.input.value.trim();
    if (!subject || emailAccounts.running) return;
    emailAccounts.source?.close();
    emailAccounts.following = false;
    if (!checks) {
        emailAccounts.subject = subject;
        emailAccounts.results = new Map();
        emailAccounts.leftOut = [];
        emailAccounts.breaches = null;
        emailAccounts.breachesPending = false;
        emailAccounts.stats = {};
    }
    const only = (checks || []).map((id) => `&checks=${encodeURIComponent(id)}`).join('');
    const source = new EventSource(
        `${accountsPage.api}/stream?${accountsPage.param}=${encodeURIComponent(subject)}${only}`
    );
    emailAccounts.source = source;
    emailAccounts.running = true;
    emailAccountsEls.submit.disabled = true;
    queueEmailAccounts();
    const finish = (problem) => {
        source.close();
        if (emailAccounts.source !== source) return;
        emailAccounts.source = null;
        emailAccounts.running = false;
        emailAccountsEls.submit.disabled = false;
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
        } else if (event.event_type === 'site_result') {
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
    emailAccounts.following = Boolean(record?.running);
    emailAccounts.total = data.stats?.sites || 0;
    emailAccounts.breachesPending = emailAccounts.following && accountsPage.param === 'email' && !data.breaches;
    emailAccounts.subject = data[accountsPage.param] || '';
    emailAccounts.stats = data.stats || {};
    emailAccounts.leftOut = data.left_out || [];
    emailAccounts.breaches = data.breaches || null;
    emailAccounts.results = new Map();
    (data.accounts || []).forEach((a) => emailAccounts.results.set(a.id, a));
    Object.entries(data.checks || {}).forEach(([status, entries]) =>
        (entries || []).forEach((entry) => emailAccounts.results.set(entry.id, { ...entry, status }))
    );
    emailAccountsEls.input.value = emailAccounts.subject;
    clearPhoneAccountSuggestions();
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
