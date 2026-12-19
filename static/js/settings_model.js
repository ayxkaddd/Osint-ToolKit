// Settings are grouped for display only; their existing API keys and storage stay the same.
export const SECTIONS = [
    ['connections', 'Connections', 'API keys and shared services. Saved keys have not necessarily been tested.'],
    ['modules', 'Modules', 'Choose how individual modules behave.'],
    ['proxies', 'Proxies', 'Manage the outbound proxy pool and its sessions.'],
    ['sessions', 'Sessions', 'Manage account sessions and Telegram access.'],
    ['advanced', 'Advanced', 'Tool locations and runtime configuration.'],
];

function destination(field, module) {
    const key = field.key;
    if (key === 'ANTICAPTCHA_API_KEY') return ['connections', 'Anti-captcha'];
    if (key.startsWith('AKAMAI_')) return ['advanced', 'Akamai runtime'];
    if (key.startsWith('CLOUDFLARE_')) return ['advanced', 'Cloudflare runtime'];
    for (const [prefix, name] of [
        ['DROPBOX_', 'Dropbox'],
        ['TEAMS_', 'Microsoft Teams'],
        ['STRAVA_', 'Strava'],
        ['FITON_', 'FitOn'],
        ['MAPMY_', 'MapMyWalk'],
        ['YANDEX_SESSION_', 'Yandex'],
        ['TG_API_', 'Telegram'],
    ])
        if (key.startsWith(prefix)) return ['sessions', name];
    if (key === 'DUOLINGO_JWT') return ['sessions', 'Duolingo'];
    if (/(?:_PATH|_BIN|_RUNTIME)$/.test(key)) return ['advanced', module];
    return [field.type === 'password' ? 'connections' : 'modules', module];
}

export function buildGroups(modules) {
    const groups = new Map();
    const seen = new Map();
    for (const module of modules)
        for (const field of module.fields) {
            const [section, title] = destination(field, module.module);
            const id = `${section}:${title}`;
            if (!groups.has(id)) groups.set(id, { id, section, title, fields: [], usedBy: [] });
            const group = seen.get(field.key) || groups.get(id);
            if (!seen.has(field.key)) {
                group.fields.push(field);
                seen.set(field.key, group);
            }
            if (!group.usedBy.some((m) => m.endpoint === module.endpoint))
                group.usedBy.push({ name: module.module, endpoint: module.endpoint });
            if (field.key === 'ANTICAPTCHA_API_KEY' && !group.usedBy.some((m) => m.endpoint === '/phone-accounts'))
                group.usedBy.push({ name: 'Phone accounts (Samsung)', endpoint: '/phone-accounts' });
        }
    return [...groups.values()].filter((g) => g.fields.length);
}

export function changedValues(group, values) {
    const changes = {};
    for (const f of group.fields) {
        const value = String(values[f.key] ?? '').trim();
        if (f.type === 'password') {
            if (value) changes[f.key] = value;
        } else if (value && value !== String(f.display || '')) changes[f.key] = value;
    }
    return changes;
}

export function applySaved(group, values, updated) {
    const keys = new Set(updated);
    return {
        ...group,
        fields: group.fields.map((f) => {
            if (!keys.has(f.key)) return f;
            const value = values[f.key];
            const display = f.type === 'password' ? (value.length > 8 ? `••••${value.slice(-4)}` : '••••') : value;
            return { ...f, configured: Boolean(value), display };
        }),
    };
}

export function proxyRows(text, health = []) {
    return String(text || '')
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter((s) => s && !s.startsWith('#'))
        .map((line, i) => {
            let endpoint = 'Invalid entry',
                country = '—',
                session = '—';
            try {
                const url = new URL(line.includes('://') ? line : `http://${line}`);
                endpoint = `${url.protocol}//${url.hostname}${url.port ? ':' + url.port : ''}`;
                const user = decodeURIComponent(url.username);
                country = user.match(/-country-([a-z]{2})(?:-|$)/i)?.[1]?.toUpperCase() || '—';
                session = user.match(/-session-([a-z0-9]+)(?:-|$)/i)?.[1] || '—';
            } catch {
                /* Do not reflect malformed credentials into the summary. */
            }
            const status = health[i] || {};
            return { endpoint, country, session, healthy: status.healthy === true, latency: status.latency_ms ?? null };
        });
}
