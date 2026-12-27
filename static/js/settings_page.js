import { SECTIONS, buildGroups, changedValues, applySaved, proxyRows, fieldVisible, optionHelp } from './settings_model.js';

const container = document.getElementById('settingsModules');
const search = document.getElementById('settingsSearch');
const nav = document.getElementById('settingsNav');
let groups = [];
let section = 'connections';
let proxyBaseline = null;
let proxyBusy = false;
let proxyLoaded = false;
let pending = 0;
const NO_AUTOFILL = (type) =>
    `autocomplete="${type === 'password' ? 'new-password' : 'off'}" data-lpignore="true" data-1p-ignore data-bwignore data-form-type="other"`;

function valuesFor(form) {
    const values = Object.fromEntries(new FormData(form));
    form.querySelectorAll('input[type="checkbox"][name]').forEach((box) => (values[box.name] = String(box.checked)));
    return values;
}

function proxyValues() {
    return {
        proxies: document.getElementById('proxyList').value,
        enabled: document.getElementById('proxyEnabled').checked,
        fetch_public: document.getElementById('proxyFetchPublic').checked,
    };
}

function proxyDirty() {
    return proxyBaseline && JSON.stringify(proxyValues()) !== JSON.stringify(proxyBaseline);
}

function updateChanges() {
    pending = 0;
    container.querySelectorAll('form[data-settings-form]').forEach((form) => {
        const group = groups.find((g) => g.id === form.dataset.settingsForm);
        const dirty =
            form.dataset.busy === 'true' || (group && Object.keys(changedValues(group, valuesFor(form))).length > 0);
        if (dirty) pending++;
        form.querySelector('[data-save]').disabled = !dirty || form.dataset.busy === 'true';
        form.querySelector('[data-draft]').textContent = dirty ? 'Unsaved changes' : '';
    });
    if (proxyDirty()) pending++;
    const proxySave = document.getElementById('proxySave');
    if (proxySave) proxySave.disabled = !proxyDirty() || proxyBusy;
    const note = document.getElementById('settingsChanges');
    note.textContent = pending
        ? `${pending} section${pending === 1 ? '' : 's'} with unsaved changes. Save each section when ready.`
        : 'Changes are saved per section.';
    note.classList.toggle('text-amber-300', pending > 0);
}

function settingField(f) {
    const id = `setting_${f.key}`;
    const configured = f.configured ? (f.type === 'password' ? `Key saved ${f.display || ''}` : 'Saved') : 'Not set';
    const status = ['checkbox', 'select'].includes(f.type)
        ? ''
        : `<span class="text-xs ${f.configured ? 'text-emerald-300' : 'text-gray-500'}" data-field-status>${f.configured ? '<i class="fas fa-check mr-1" aria-hidden="true"></i>' : ''}${escapeHtml(configured)}</span>`;
    const help = `<details class="mt-1 text-xs text-gray-500"><summary class="cursor-pointer hover:text-gray-300 w-fit">Details</summary>
        <div class="mt-2 space-y-1"><code class="break-all">${escapeHtml(f.key)}</code>${f.help ? `<p class="leading-relaxed">${escapeHtml(f.help)}</p>` : ''}${f.type === 'password' ? '<p>Saved keys stay hidden. Leave blank to keep the current key.</p>' : ''}</div></details>`;
    const label = `<label for="${escapeAttr(id)}" class="text-sm text-gray-300">${escapeHtml(f.label)}</label>`;
    let input;
    if (f.type === 'checkbox') {
        input = `<div class="flex items-center gap-2"><input id="${escapeAttr(id)}" name="${escapeAttr(f.key)}" type="checkbox" class="accent-purple-500" ${f.display === 'true' ? 'checked' : ''}>${label}</div>`;
    } else if (f.type === 'select') {
        input = `<div class="mb-1">${label}</div><select id="${escapeAttr(id)}" name="${escapeAttr(f.key)}" class="field field-sm">${(f.options || []).map(([value, name]) => `<option value="${escapeAttr(value)}" ${value === f.display ? 'selected' : ''}>${escapeHtml(name)}</option>`).join('')}</select>`;
        if (f.option_help) input += `<p class="mt-2 text-sm text-gray-400 leading-relaxed" data-option-help="${escapeAttr(f.key)}" aria-live="polite">${escapeHtml(optionHelp(f, f.display))}</p>`;
    } else {
        input = `<div class="flex items-center justify-between gap-3 mb-1">${label}${status}</div>
            <input id="${escapeAttr(id)}" name="${escapeAttr(f.key)}" type="${f.type === 'password' ? 'password' : 'text'}" ${NO_AUTOFILL(f.type)}
                value="${f.type === 'password' ? '' : escapeAttr(f.display || '')}" placeholder="${f.configured ? 'Enter a replacement' : 'Not set'}" class="field field-sm">`;
    }
    const extra = f.check
        ? `<button type="button" class="text-xs text-purple-300 hover:text-white" data-check="${escapeAttr(f.key)}">Check the key</button>`
        : f.install === 'go'
          ? `<button type="button" class="text-xs text-purple-300 hover:text-white" data-install="${escapeAttr(f.key)}">Install it (a few minutes)</button>`
          : f.install === 'needs_go'
            ? '<span class="text-xs text-gray-500">Not found. With <a href="https://go.dev/dl" target="_blank" rel="noopener noreferrer" class="text-purple-300 hover:text-white">Go</a> on this computer it can be installed from here.</span>'
            : '';
    if (extra) input += `<div class="mt-1 flex flex-wrap items-baseline gap-3">${extra}<span class="text-xs text-gray-400" data-outcome role="status"></span></div>`;
    return `<div data-settings-field="${escapeAttr(f.key)}">${input}${help}</div>`;
}

function groupHtml(group) {
    const used = group.usedBy
        .map((m) => `<a href="${escapeAttr(m.endpoint)}" class="hover:text-purple-300">${escapeHtml(m.name)}</a>`)
        .join(', ');
    return `<form class="card" data-settings-form="${escapeAttr(group.id)}">
        <div class="mb-4"><h3 class="text-base font-semibold"><i class="${faIcon(group.icon)} w-4 mr-2 text-center text-purple-400" aria-hidden="true"></i>${escapeHtml(group.title)}</h3>${used ? `<p class="text-xs text-gray-500 mt-1">Used by ${used}</p>` : ''}</div>
        <div class="space-y-4">${group.fields.map(settingField).join('')}</div>
        <div class="flex items-center justify-between gap-3 mt-4"><span class="text-xs text-amber-300" data-draft role="status"></span><button type="submit" class="btn-primary !py-2 text-sm" data-save disabled>Save</button></div>
    </form>`;
}

function filter() {
    const query = search.value.trim().toLowerCase();
    let shown = 0;
    container.querySelectorAll('[data-settings-form]').forEach((form) => {
        const group = groups.find((g) => g.id === form.dataset.settingsForm);
        if (!group) return;
        const values = { ...Object.fromEntries(group.fields.map((f) => [f.key, f.display || ''])), ...valuesFor(form) };
        const groupMatch = `${group.title} ${group.usedBy.map((m) => m.name).join(' ')} ${group.section}`
            .toLowerCase()
            .includes(query);
        let fields = 0;
        group.fields.forEach((f) => {
            const match = fieldVisible(f, values) && (!query || groupMatch ||
                `${f.key} ${f.label} ${f.help || ''} ${Object.values(f.option_help || {}).join(' ')}`.toLowerCase().includes(query));
            form.querySelector(`[data-settings-field="${CSS.escape(f.key)}"]`).hidden = !match;
            if (f.option_help) {
                const explanation = form.querySelector(`[data-option-help="${CSS.escape(f.key)}"]`);
                if (explanation) explanation.textContent = optionHelp(f, values[f.key]);
            }
            if (match) fields++;
        });
        form.hidden = query ? !fields : group.section !== section;
        if (!form.hidden) shown++;
    });
    const proxyShown = query
        ? 'proxies proxy network residential sessions health latency'.includes(query)
        : section === 'proxies';
    const telegramShown = query ? 'telegram login account sessions'.includes(query) : section === 'sessions';
    document.getElementById('settingsProxies').hidden = !proxyShown;
    document.getElementById('settingsTelegram').hidden = !telegramShown;
    document.getElementById('settingsBalances').hidden = Boolean(query) || section !== 'connections';
    document.getElementById('settingsEmpty').hidden = Boolean(shown || proxyShown || telegramShown || !groups.length);
    const current = SECTIONS.find((s) => s[0] === section);
    document.getElementById('settingsSectionTitle').textContent = query ? 'Search results' : current[1];
    document.getElementById('settingsSectionHelp').textContent = query
        ? 'Matches across all settings sections.'
        : current[2];
    nav.querySelectorAll('button').forEach((button) => {
        const active = !query && button.dataset.section === section;
        button.classList.toggle('bg-gray-800', active);
        button.classList.toggle('text-white', active);
        if (active) button.setAttribute('aria-current', 'page');
        else button.removeAttribute('aria-current');
    });
}

function renderNav() {
    nav.innerHTML = SECTIONS.map(([id, title, , icon]) => {
        const count = groups.filter((g) => g.section === id).length;
        return `<button type="button" class="btn-ghost justify-between gap-3 whitespace-nowrap" data-section="${id}"><span><i class="fas fa-${icon} w-4 mr-2 text-center text-gray-500" aria-hidden="true"></i>${title}</span>${count ? `<span class="text-xs text-gray-500">${count}</span>` : ''}</button>`;
    }).join('');
}
renderNav();
nav.addEventListener('click', (event) => {
    const button = event.target.closest('button[data-section]');
    if (!button) return;
    section = button.dataset.section;
    search.value = '';
    filter();
});
search.addEventListener('input', filter);
const fieldChanged = () => { filter(); updateChanges(); };
container.addEventListener('input', fieldChanged);
container.addEventListener('change', fieldChanged);
window.addEventListener('beforeunload', (event) => {
    if (!pending) return;
    event.preventDefault();
    event.returnValue = '';
});

function focusHashField() {
    let key;
    try {
        key = decodeURIComponent(location.hash.slice(1));
    } catch {
        return;
    }
    const group = groups.find((g) => g.fields.some((f) => f.key === key));
    if (!group) return;
    section = group.section;
    search.value = '';
    filter();
    const input = document.getElementById(`setting_${key}`);
    input?.scrollIntoView({ block: 'center' });
    input?.focus({ preventScroll: true });
}
window.addEventListener('hashchange', focusHashField);

async function load() {
    try {
        const response = await fetch('/api/settings');
        const data = await response.json();
        if (!response.ok || !Array.isArray(data.modules)) throw new Error(data.detail || `HTTP ${response.status}`);
        groups = buildGroups(data.modules);
        renderNav();
        container.innerHTML = groups.map(groupHtml).join('');
        filter();
        focusHashField();
        updateChanges();
    } catch (error) {
        container.innerHTML = `<p class="text-red-400">Could not load settings: ${escapeHtml(error.message)}</p>`;
    }
}

// "Check the key" and "Install it", under their field
container.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-check], [data-install]');
    if (!button || button.disabled) return;
    const key = button.dataset.check || button.dataset.install;
    const input = document.getElementById(`setting_${key}`);
    const outcome = button.parentElement.querySelector('[data-outcome]');
    const say = (text, tone = 'text-gray-400') => {
        outcome.className = `text-xs ${tone}`;
        outcome.textContent = text;
    };
    button.disabled = true;
    say(button.dataset.check ? 'Checking…' : 'Installing…');
    try {
        const response = await fetch(`/api/settings/${button.dataset.check ? 'check' : 'install-tool'}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(button.dataset.check ? { key, value: input.value } : { key }),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        if (button.dataset.check) {
            say(
                data.valid ? `Works${data.credits ? ` (${data.credits} left)` : ''}` : data.message,
                data.valid ? 'text-emerald-300' : 'text-red-300'
            );
        } else if (data.success) {
            // the server saved where it is
            groups = groups.map((g) => applySaved(g, { [key]: data.path }, [key]));
            groups.forEach((g) => g.fields.forEach((f) => f.key === key && delete f.install));
            input.value = data.path;
            button.remove();
            say(data.message, 'text-emerald-300');
            updateChanges();
        } else say(data.message, 'text-red-300');
    } catch (error) {
        say(error.message, 'text-red-300');
    } finally {
        button.disabled = false;
    }
});

container.addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.target.closest('form[data-settings-form]');
    if (!form || form.dataset.busy === 'true') return;
    const group = groups.find((g) => g.id === form.dataset.settingsForm);
    const values = changedValues(group, valuesFor(form));
    if (!Object.keys(values).length) return;
    form.dataset.busy = 'true';
    form.querySelectorAll('input, select, button').forEach((input) => (input.disabled = true));
    form.querySelector('[data-save]').textContent = 'Saving…';
    try {
        const response = await fetch('/api/settings/update', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(values),
        });
        const data = await response.json();
        if (!response.ok || !Array.isArray(data.updated)) throw new Error(data.detail || 'Failed to save');
        const saved = applySaved(group, values, data.updated);
        groups = groups.map((g) => (g.id === group.id ? saved : g));
        // Replace only this form. Drafts, open details and focus in every other group survive.
        form.outerHTML = groupHtml(saved);
        filter();
        showTemporaryNotification(`Saved ${group.title}`, 'success');
    } catch (error) {
        showTemporaryNotification(error.message || 'Failed to save', 'error');
    } finally {
        if (form.isConnected) {
            form.dataset.busy = 'false';
            form.querySelectorAll('input, select, button').forEach((input) => (input.disabled = false));
            form.querySelector('[data-save]').textContent = 'Save';
        }
        updateChanges();
    }
});

async function telegram() {
    const box = document.getElementById('settingsTelegram');
    try {
        const response = await fetch('/auth/tg/status');
        if (!response.ok) throw new Error();
        const status = await response.json();
        const action =
            status.configured === false
                ? '<a href="#TG_API_ID" class="btn-secondary">Add credentials</a>'
                : status.authorized
                  ? '<span class="text-sm text-emerald-300">Logged in</span>'
                  : '<a href="/telegram_auth" class="btn-secondary">Log in</a>';
        box.innerHTML = `<div class="card flex items-center justify-between gap-3 flex-wrap"><div><h3 class="text-base font-semibold">Telegram account</h3><p class="text-xs text-gray-500 mt-1">VK history and Funstat media</p></div>${action}</div>`;
    } catch {
        box.innerHTML =
            '<p class="text-sm text-gray-500">Telegram status is unavailable. <a href="/telegram_auth" class="text-purple-300">Manage login</a></p>';
    }
}

async function balances() {
    const box = document.getElementById('settingsBalances');
    try {
        const response = await fetch('/api/modules/balances');
        if (!response.ok) return;
        const data = await response.json();
        const names = {
            oi: 'OSINT Industries credits',
            web_search: 'SerpAPI',
            funstat: 'Funstat (last seen)',
            hlr: 'seven.io (HLR)',
        };
        const entries = Object.entries(data.balances || {});
        if (!entries.length) return;
        box.innerHTML = `<div class="panel flex flex-wrap gap-x-5 gap-y-2 text-sm">${entries.map(([key, value]) => `<span><span class="text-gray-400">${escapeHtml(names[key] || key)}:</span> ${escapeHtml(value)}</span>`).join('')}</div>`;
    } catch {
        /* Optional, cached balance information. */
    }
}

function proxyTable(data) {
    const rows = proxyRows(data.proxies, data.entries);
    if (!rows.length)
        return '<p class="text-sm text-gray-500">No custom proxies. Use the bulk editor to add a list.</p>';
    return `<div class="overflow-x-auto"><table class="w-full text-sm text-left"><thead class="text-xs text-gray-500"><tr><th class="pb-2 pr-3 font-medium">Endpoint</th><th class="pb-2 pr-3 font-medium">Country</th><th class="pb-2 pr-3 font-medium">Session</th><th class="pb-2 pr-3 font-medium">Pool health</th><th class="pb-2 font-medium">Latency</th></tr></thead><tbody class="divide-y divide-gray-800">${rows.map((row) => `<tr><td class="py-2 pr-3 font-mono text-xs">${escapeHtml(row.endpoint)}</td><td class="py-2 pr-3">${escapeHtml(row.country)}</td><td class="py-2 pr-3 font-mono text-xs">${escapeHtml(row.session)}</td><td class="py-2 pr-3 ${row.healthy ? 'text-emerald-300' : 'text-gray-500'}">${row.healthy ? 'Healthy' : 'Not ready'}</td><td class="py-2 text-gray-400">${row.latency === null ? '—' : `${escapeHtml(row.latency)} ms`}</td></tr>`).join('')}</tbody></table></div>`;
}

async function proxies() {
    const box = document.getElementById('settingsProxies');
    try {
        const response = await fetch('/api/proxies');
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Could not load proxies');
        if (!proxyLoaded) {
            box.innerHTML = `<form class="card" id="proxyForm">
                <div class="flex items-center justify-between gap-3 flex-wrap mb-2"><h3 class="text-base font-semibold">Proxy pool</h3><button type="button" class="btn-secondary" id="proxyRefresh">Refresh health</button></div>
                <p id="proxyStatus" class="text-xs text-gray-500 mb-4" role="status"></p>
                <div class="flex flex-wrap gap-4 mb-4"><label class="flex items-center gap-2 text-sm text-gray-300"><input type="checkbox" id="proxyEnabled" class="accent-purple-500">Use proxies</label><label class="flex items-center gap-2 text-sm text-gray-300"><input type="checkbox" id="proxyFetchPublic" class="accent-purple-500">Fetch public proxies when needed</label></div>
                <div id="proxyTable"></div>
                <details class="mt-4"><summary class="text-sm text-gray-400 hover:text-white cursor-pointer">Bulk editor</summary><label for="proxyList" class="block text-xs text-gray-500 mt-3 mb-2">One proxy per line. This editor includes stored credentials.</label>
                <textarea id="proxyList" rows="6" spellcheck="false" ${NO_AUTOFILL('text')} class="field field-sm font-mono" placeholder="203.0.113.5:8080&#10;socks5://198.51.100.9:1080"></textarea></details>
                <details class="mt-3 text-xs text-gray-500"><summary class="cursor-pointer hover:text-gray-300">Routing details</summary><p class="mt-2 leading-relaxed">Scraping requests use healthy proxies from this pool. Failed connections can fall back to direct. Public proxies may be slower or blocked by sites. An empty custom list allows public proxies when enabled.</p></details>
                <div class="flex justify-end mt-4"><button type="submit" class="btn-primary !py-2 text-sm" id="proxySave" disabled>Save</button></div></form>`;
            proxyLoaded = true;
            document.getElementById('proxyForm').addEventListener('input', updateChanges);
            document.getElementById('proxyForm').addEventListener('change', updateChanges);
            document.getElementById('proxyForm').addEventListener('submit', saveProxies);
            document.getElementById('proxyRefresh').addEventListener('click', refreshProxies);
        }
        document.getElementById('proxyTable').innerHTML = proxyTable(data);
        const when = data.last_refresh ? fmtDateTime(data.last_refresh * 1000) : 'not yet checked';
        document.getElementById('proxyStatus').textContent =
            `${data.enabled ? 'Enabled' : 'Disabled'} · ${data.healthy} healthy · Last refreshed: ${when}`;
        // A health refresh must not overwrite edits made while validation was running.
        if (!proxyDirty() && !proxyBusy) {
            document.getElementById('proxyList').value = data.proxies || '';
            document.getElementById('proxyEnabled').checked = Boolean(data.enabled);
            document.getElementById('proxyFetchPublic').checked = Boolean(data.fetch_public);
            proxyBaseline = proxyValues();
        }
        updateChanges();
        filter();
    } catch (error) {
        if (!proxyLoaded) box.innerHTML = `<p class="text-sm text-red-400">${escapeHtml(error.message)}</p>`;
        else showTemporaryNotification('Could not refresh proxy status', 'error');
    }
}

async function saveProxies(event) {
    event.preventDefault();
    if (proxyBusy || !proxyDirty()) return;
    proxyBusy = true;
    const form = document.getElementById('proxyForm');
    const values = proxyValues();
    form.querySelectorAll('input, textarea, button').forEach((input) => (input.disabled = true));
    try {
        const response = await fetch('/api/proxies', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(values),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Failed to save proxies');
        proxyBaseline = values;
        showTemporaryNotification(`Saved ${data.saved} proxies; validating in the background`, 'success');
        setTimeout(proxies, 2000);
    } catch (error) {
        showTemporaryNotification(error.message || 'Failed to save proxies', 'error');
    } finally {
        proxyBusy = false;
        form.querySelectorAll('input, textarea, button').forEach((input) => (input.disabled = false));
        updateChanges();
    }
}

async function refreshProxies() {
    const button = document.getElementById('proxyRefresh');
    button.disabled = true;
    try {
        const response = await fetch('/api/proxies/refresh', { method: 'POST' });
        if (!response.ok) throw new Error();
        showTemporaryNotification('Checking proxy health in the background', 'info');
        setTimeout(proxies, 2000);
        setTimeout(proxies, 8000);
    } catch {
        showTemporaryNotification('Could not refresh proxy health', 'error');
    } finally {
        button.disabled = false;
    }
}

filter();
load();
telegram();
balances();
proxies();
