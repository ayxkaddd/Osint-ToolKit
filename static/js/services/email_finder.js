// Email finder (/email-finder): the email addresses a username has at the providers, as each
// one answers (GET /api/email-finder/stream, SSE), and the Yandex profile when there is one.
// The view is result_renderers.js renderEmailFinder, as in the investigation.
window.currentService = 'email_finder';

const emailFinderEls = {
    form: document.getElementById('emailFinderForm'),
    input: document.getElementById('emailFinderInput'),
    submit: document.getElementById('emailFinderSubmit'),
    session: document.getElementById('emailFinderYandexSession'),
    settings: document.getElementById('emailFinderYandexSettings'),
    result: document.getElementById('emailFinderResult'),
};

// The lookup on screen: every answer so far by address (a re-check replaces one), the
// Yandex profile, the stream still open, and the saved result (savedResult) a retry adds to
const emailFinder = {
    username: '',
    results: new Map(),
    yandex: null,
    running: false,
    source: null,
    saved: null,
    stats: {},
};
let emailFinderStatus = null;

async function loadEmailFinderStatus() {
    try {
        const response = await fetch('/api/email-finder/status');
        if (response.ok) emailFinderStatus = await response.json();
    } catch (error) {
        // the page works without it: the Yandex box just stays as it is
    }
    const configured = Boolean(emailFinderStatus && emailFinderStatus.yandex_session);
    emailFinderEls.session.disabled = !configured;
    emailFinderEls.settings.classList.toggle('hidden', configured);
    try {
        emailFinderEls.session.checked = configured && localStorage.getItem('emailFinder.yandexSession') === '1';
    } catch (error) {
        // no storage: unticked
    }
}

// The live answers in the saved result's shape, so one view shows both
function emailFinderData() {
    const data = { username: emailFinder.username, mailboxes: [], mailbox_checks: {}, stats: emailFinder.stats };
    emailFinder.results.forEach((result) => {
        if (result.status === 'found') data.mailboxes.push(result);
        else
            (data.mailbox_checks[result.status] = data.mailbox_checks[result.status] || []).push({
                provider: result.provider,
                domain: String(result.email || '').split('@')[1] || '',
                reason: result.reason,
                needs_permission: Boolean(result.details && result.details.needs_permission),
            });
    });
    if (emailFinder.yandex) data.yandex = emailFinder.yandex;
    return data;
}

function showEmailFinder() {
    const data = emailFinderData();
    const gmailWaiting = (data.mailbox_checks.skipped || []).some((entry) => entry.needs_permission);
    const gmail =
        gmailWaiting && !emailFinder.running
            ? `<div class="mb-4 flex items-center justify-between gap-3 flex-wrap bg-yellow-900/20 border border-yellow-700/50 rounded-lg px-4 py-2 text-sm text-yellow-100">
            <span>Gmail wasn't checked: it needs your permission to use your Google session.</span>
            <button type="button" data-click="emailFinderAllowGmail" class="px-3 py-1.5 rounded-lg bg-yellow-700/60 hover:bg-yellow-600/70 text-white shrink-0">Allow…</button>
        </div>`
            : '';
    const running = emailFinder.running
        ? '<div class="loading-line mt-0 mb-4"><i class="fas fa-spinner fa-spin mr-2"></i>Asking the email providers…</div>'
        : '';
    replaceKeepingImages(
        emailFinderEls.result,
        running + gmail + renderEmailFinder(data, { retry: true, running: emailFinder.running })
    );
}

let emailFinderQueued = false;
function queueEmailFinder() {
    if (emailFinderQueued) return;
    emailFinderQueued = true;
    requestAnimationFrame(() => {
        emailFinderQueued = false;
        showEmailFinder();
    });
}

// providers: only these again (a re-check), keeping the other answers on screen
function runEmailFinder(providers = null) {
    const username = providers ? emailFinder.username : emailFinderEls.input.value.trim().replace(/^@/, '');
    if (!username || emailFinder.running) return;
    emailFinder.source?.close();
    if (!providers) {
        emailFinder.username = username.toLowerCase();
        emailFinder.results = new Map();
        emailFinder.yandex = null;
        emailFinder.stats = {};
        emailFinder.saved = null;
    }
    const session = emailFinderEls.session.checked && !emailFinderEls.session.disabled;
    const only = (providers || []).map((name) => `&providers=${encodeURIComponent(name)}`).join('');
    const source = new EventSource(
        `/api/email-finder/stream?username=${encodeURIComponent(username)}${session ? '&yandex_session=true' : ''}${only}${savedResult.retryQuery(emailFinder.saved)}`
    );
    emailFinder.source = source;
    savedResult.listen(source, (saved) => {
        if (emailFinder.source === source) emailFinder.saved = saved;
    });
    emailFinder.running = true;
    emailFinderEls.submit.disabled = true;
    queueEmailFinder();

    const finish = (problem) => {
        source.close();
        if (emailFinder.source !== source) return;
        emailFinder.source = null;
        emailFinder.running = false;
        emailFinderEls.submit.disabled = false;
        queueEmailFinder();
        if (problem) showTemporaryNotification(problem, 'error');
        else if (providers) {
            const still = [...emailFinder.results.values()].filter((r) => r.status === 'error').length;
            showTemporaryNotification(
                still
                    ? `Retried - ${still} address${still === 1 ? '' : 'es'} still couldn't be checked`
                    : 'Retried - every address was checked this time',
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
        if (emailFinder.source !== source) return source.close();
        const data = event.data || {};
        if (event.event_type === 'mailbox_result') {
            // a provider with several domains is asked about all of them again: an answer stands
            const before = emailFinder.results.get(data.email)?.status;
            if (data.status !== 'error' || !before || before === 'error') emailFinder.results.set(data.email, data);
            queueEmailFinder();
        } else if (event.event_type === 'yandex_profile') {
            emailFinder.yandex = data;
            queueEmailFinder();
        } else if (event.event_type === 'completed') {
            if (!providers) emailFinder.stats = { duration: data.duration };
            finish();
        } else if (event.event_type === 'error') finish(data.message || 'The check failed');
    };
    source.onerror = () => finish("Couldn't reach the email providers");
}

function emailFinderRetry() {
    const failed = [...emailFinder.results.values()].filter((r) => r.status === 'error');
    const providers = [...new Set(failed.map((r) => r.provider))];
    if (providers.length) runEmailFinder(providers);
}

async function emailFinderAllowGmail() {
    const allowed = await appConfirm(
        'To see whether the address is a Google account, the toolkit asks Google the way GHunt does: signed in with the Google session GHunt saved on this computer.\n\n' +
            'Google sees these lookups on your account; many in a short time can get the session limited or signed out. ' +
            'Your cookies go only to Google, directly, never through proxies. Only "does this account exist" is asked: nothing is sent to the address.' +
            (emailFinderStatus && emailFinderStatus.ghunt_session === false
                ? '\n\nNo GHunt session was found on this computer yet: log in with "ghunt login", otherwise Gmail stays unchecked.'
                : ''),
        { title: 'Check Gmail with your Google session?', confirmLabel: 'Allow', cancelLabel: 'Not now' }
    );
    if (!allowed) return;
    try {
        const response = await fetch('/api/username/mailboxes/google-permission', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ allow: true }),
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
    } catch (error) {
        showTemporaryNotification("Couldn't save the Gmail setting", 'error');
        return;
    }
    runEmailFinder(['gmail']);
}

registerActions({ emailFinderRetry, emailFinderAllowGmail });

window.loadResultIntoView = (data, record) => {
    if (!data || typeof data !== 'object') return;
    emailFinder.source?.close();
    emailFinder.source = null;
    emailFinder.running = false;
    emailFinder.username = data.username || '';
    emailFinder.yandex = data.yandex || null;
    emailFinder.stats = data.stats || {};
    emailFinder.saved = savedResult.fromRecord(record);
    emailFinder.results = new Map();
    // A saved lookup keeps the other answers by provider and domain only
    (data.mailboxes || []).forEach((box) => emailFinder.results.set(box.email, box));
    Object.entries(data.mailbox_checks || {}).forEach(([status, entries]) =>
        (entries || []).forEach((entry) => {
            const email = `${emailFinder.username}@${entry.domain}`;
            emailFinder.results.set(email, { provider: entry.provider, email, status, reason: entry.reason });
        })
    );
    emailFinderEls.input.value = emailFinder.username;
    showEmailFinder();
};

emailFinderEls.session.addEventListener('change', () => {
    try {
        localStorage.setItem('emailFinder.yandexSession', emailFinderEls.session.checked ? '1' : '0');
    } catch (error) {
        // not remembered; still used for this lookup
    }
});

emailFinderEls.form.addEventListener('submit', (event) => {
    event.preventDefault();
    runEmailFinder();
});

loadEmailFinderStatus();
