// OathNet (/oathnet): breach records, stolen logins and infected computers (GET /api/oathnet/search).
// The view is result_renderers.js renderOathNet, as in the investigation; "Load more" asks for the
// next page of a section (GET /api/oathnet/more), saved under the search it continues.
window.currentService = 'oathnet';

const oathnetEls = {
    form: document.getElementById('oathnetForm'),
    input: document.getElementById('oathnetInput'),
    kind: document.getElementById('oathnetKind'),
    kinds: document.querySelectorAll('.oathnet-kind'),
    submit: document.getElementById('oathnetSubmit'),
    extras: document.getElementById('oathnetExtras'),
    extrasLine: document.getElementById('oathnetExtrasLine'),
    extrasText: document.getElementById('oathnetExtrasText'),
    loading: document.getElementById('oathnetLoading'),
    result: document.getElementById('oathnetResult'),
    left: document.getElementById('oathnetLeft'),
};

// the search shown: its answer (pages added as they come) and its saved id
const oathnetState = { data: null, resultId: null, loading: false };

// What OathNet's other lookups do for each kind (services/oathnet_service.py extras_for)
const OATHNET_EXTRAS = {
    email: 'check which sites the email is registered on (Holehe), and the Google account of a Gmail address',
    username: 'look the username up on Roblox, Minecraft, Xbox and Steam',
    ip: "get the IP address's network and place",
    domain: 'list its subdomains seen in stealer logs',
    discord_id: 'get the Discord profile and its earlier names',
    steam_id: 'get the Steam profile',
};

// The same reading as the server's detect_kind
function oathnetDetect(value) {
    const text = value.trim();
    if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(text)) return 'email';
    if (/^7656119\d{10}$/.test(text)) return 'steam_id';
    if (/^\d{14,19}$/.test(text)) return 'discord_id';
    if (/^(\d{1,3}\.){3}\d{1,3}$|^[0-9a-f:]*:[0-9a-f:]+$/i.test(text)) return 'ip';
    if (/^\+[\d\s().-]{7,20}$/.test(text)) return 'phone';
    if (/^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/i.test(text)) return 'domain';
    if (/\s/.test(text)) return 'name';
    return text ? 'username' : null;
}

function oathnetKind() {
    const chosen = oathnetEls.kind.value;
    return chosen === 'auto' ? oathnetDetect(oathnetEls.input.value) : chosen;
}

function showOathnetExtras() {
    const text = OATHNET_EXTRAS[oathnetKind()];
    oathnetEls.extrasLine.classList.toggle('hidden', !text);
    oathnetEls.extrasText.textContent = text || '';
}

function setOathnetKind(kind) {
    oathnetEls.kind.value = kind;
    oathnetEls.kinds.forEach((b) => b.classList.toggle('active', b.dataset.type === kind));
    showOathnetExtras();
}

function showOathnetLeft(data) {
    const lookups = (data && data.lookups) || {};
    if (lookups.is_unlimited) oathnetEls.left.textContent = 'Unlimited lookups.';
    else if (lookups.left_today !== undefined)
        oathnetEls.left.textContent = `${Number(lookups.left_today).toLocaleString()} lookups left today.`;
}

function showOathnet() {
    oathnetEls.result.innerHTML = oathnetState.data ? renderOathNet(oathnetState.data) : '';
}

async function searchOathnet() {
    const query = oathnetEls.input.value.trim();
    const kind = oathnetKind();
    if (!query || !kind || oathnetState.loading) return;
    oathnetState.loading = true;
    oathnetEls.loading.classList.remove('hidden');
    oathnetEls.result.innerHTML = '';
    oathnetEls.submit.disabled = true;
    try {
        const params = new URLSearchParams({ query, kind, extras: oathnetEls.extras.checked ? 'true' : 'false' });
        const response = await fetch(`/api/oathnet/search?${params}`);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        oathnetState.data = data;
        oathnetState.resultId = response.headers.get('X-Investigation-Result-ID');
        showOathnet();
        showOathnetLeft(data);
        recheckEarlierOathnet();
    } catch (error) {
        oathnetState.data = null;
        oathnetEls.result.innerHTML = `<p class="text-red-400">${escapeHtml(error.message)}</p>`;
    } finally {
        oathnetState.loading = false;
        oathnetEls.loading.classList.add('hidden');
        oathnetEls.submit.disabled = false;
    }
}

// A next page added to the section it continues
function mergeOathnetPage(data, page) {
    ['breaches', 'credentials', 'victims'].forEach((section) => {
        const part = page && page[section];
        if (!part) return;
        const shown = data[section] || { items: [] };
        data[section] = {
            ...shown,
            items: [...(shown.items || []), ...(part.items || [])],
            databases: { ...(shown.databases || {}), ...(part.databases || {}) },
            next_cursor: part.next_cursor || null,
        };
    });
    if (page && page.lookups) data.lookups = page.lookups;
}

async function oathnetMore(section) {
    const data = oathnetState.data;
    const cursor = data && data[section] && data[section].next_cursor;
    if (!cursor) return;
    this.disabled = true;
    this.innerHTML = '<i class="fas fa-spinner fa-spin mr-1.5"></i>Loading';
    try {
        const params = new URLSearchParams({ section, query: data.query, cursor, kind: data.type || '' });
        if (data.search_id) params.set('search_id', data.search_id);
        const headers = oathnetState.resultId ? { 'X-Parent-Result-ID': oathnetState.resultId } : {};
        const response = await fetch(`/api/oathnet/more?${params}`, { headers });
        const page = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(page.detail || `HTTP ${response.status}`);
        mergeOathnetPage(data, page);
        showOathnet();
        showOathnetLeft(data);
    } catch (error) {
        this.disabled = false;
        this.textContent = 'Load more';
        showTemporaryNotification(error.message, 'error');
    }
}
window.oathnetMore = oathnetMore;
registerActions({ oathnetMore });

// A saved search, with the pages loaded after it
window.loadResultIntoView = (result, record) => {
    if (!result || typeof result !== 'object') return;
    const data = JSON.parse(JSON.stringify(result));
    (record && record.children ? record.children : [])
        .filter((c) => c.service_name === 'oathnet' && c.method_name === 'more' && c.result)
        .forEach((c) => mergeOathnetPage(data, c.result));
    oathnetState.data = data;
    oathnetState.resultId = (record && record.result_id) || null;
    if (data.query) oathnetEls.input.value = data.query;
    setOathnetKind(OATHNET_EXTRAS[data.type] || ['phone', 'name'].includes(data.type) ? data.type : 'auto');
    showOathnet();
};

oathnetEls.kinds.forEach((button) => button.addEventListener('click', () => setOathnetKind(button.dataset.type)));
oathnetEls.input.addEventListener('input', showOathnetExtras);
oathnetEls.form.addEventListener('submit', (e) => {
    e.preventDefault();
    searchOathnet();
});
setOathnetKind('auto');

// Already looked up in this investigation (each search takes one of the day's lookups)
const recheckEarlierOathnet = watchEarlierLookups({
    input: oathnetEls.input,
    note: document.getElementById('earlierLookup'),
    type: () => {
        const kind = oathnetKind();
        return ['email', 'username', 'phone', 'ip', 'domain', 'name'].includes(kind) ? kind : null;
    },
    counts: (lookup) => lookup.service === 'oathnet',
    page: '/oathnet',
});
oathnetEls.kinds.forEach((button) => button.addEventListener('click', () => recheckEarlierOathnet()));
