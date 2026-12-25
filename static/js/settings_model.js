// Settings are grouped for display only; their existing API keys and storage stay the same.
export const SECTIONS = [
    [
        'connections',
        'Connections',
        'API keys and shared services. Saved keys have not necessarily been tested.',
        'plug',
    ],
    ['modules', 'Modules', 'Choose how individual modules behave.', 'sliders'],
    ['proxies', 'Proxies', 'Manage the outbound proxy pool and its sessions.', 'network-wired'],
    ['sessions', 'Sessions', 'Manage account sessions and Telegram access.', 'user-lock'],
    ['advanced', 'Advanced', 'Tool locations and runtime configuration.', 'wrench'],
];

// Settings shared by several modules, or a service's session, are one card of their own.
// Everything else stays with its module, so a module's settings are never split across sections.
const SHARED = [
    ['SAMSUNG_', 'modules', 'Samsung', 'robot'],
    ['ANTICAPTCHA_API_KEY', 'modules', 'Samsung', 'robot'],
    ['AKAMAI_', 'advanced', 'Akamai runtime', 'shield-alt'],
    ['CLOUDFLARE_', 'advanced', 'Cloudflare runtime', 'cloudflare'],
    ['SNAPCHAT_BROWSER_', 'modules', 'Snapchat browser', 'snapchat'],
    ['DROPBOX_', 'sessions', 'Dropbox', 'dropbox'],
    ['TEAMS_', 'sessions', 'Microsoft Teams', 'microsoft'],
    ['NOTION_', 'sessions', 'Notion', 'book'],
    ['FITON_', 'sessions', 'FitOn', 'dumbbell'],
    ['MAPMY_', 'sessions', 'MapMyWalk', 'person-walking'],
    ['VOXER_', 'sessions', 'Voxer', 'microphone'],
    ['DUOLINGO_', 'sessions', 'Duolingo', 'language'],
    ['YANDEX_SESSION_', 'sessions', 'Yandex', 'yandex'],
    ['TG_API_', 'sessions', 'Telegram', 'telegram'],
];

// Modules that use a setting without declaring it in resources.json.
const ALSO_USED_BY = {
    ANTICAPTCHA_API_KEY: { name: 'Phone accounts (Samsung)', endpoint: '/phone-accounts' },
    SAMSUNG_SOLVER: { name: 'Phone accounts (Samsung)', endpoint: '/phone-accounts' },
    SAMSUNG_BROWSER_BIN: { name: 'Phone accounts (Samsung)', endpoint: '/phone-accounts' },
    SNAPCHAT_BROWSER_ENABLED: { name: 'Email accounts', endpoint: '/email-accounts' },
};

const isPath = (field) => /(?:_PATH|_BIN|_RUNTIME)$/.test(field.key);

// A module's own card: with an API key in Connections, only tool locations in Advanced, else Modules.
function moduleSection(fields) {
    if (fields.some((f) => f.type === 'password')) return 'connections';
    if (fields.every(isPath)) return 'advanced';
    return 'modules';
}

export function buildGroups(modules) {
    const groups = new Map();
    const seen = new Map();
    const use = (group, user) => {
        if (!group.usedBy.some((m) => m.endpoint === user.endpoint)) group.usedBy.push(user);
    };
    for (const module of modules)
        for (const field of module.fields) {
            const shared = SHARED.find(([prefix]) => field.key.startsWith(prefix));
            const id = shared ? `shared:${shared[2]}` : `module:${module.endpoint || module.module}`;
            if (!groups.has(id))
                groups.set(id, {
                    id,
                    section: shared?.[1],
                    title: shared ? shared[2] : module.module,
                    icon: shared ? shared[3] : module.icon || (module.plugin ? 'puzzle-piece' : 'gear'),
                    fields: [],
                    usedBy: [],
                });
            const group = seen.get(field.key) || groups.get(id);
            if (!seen.has(field.key)) {
                group.fields.push(field);
                seen.set(field.key, group);
            }
            use(group, { name: module.module, endpoint: module.endpoint });
            if (ALSO_USED_BY[field.key]) use(group, ALSO_USED_BY[field.key]);
        }
    const out = [...groups.values()].filter((g) => g.fields.length);
    for (const group of out) {
        group.section ||= moduleSection(group.fields);
        group.id = `${group.section}:${group.title}`;
    }
    return out;
}

export function changedValues(group, values) {
    const changes = {};
    const effective = { ...Object.fromEntries(group.fields.map((f) => [f.key, f.display || ''])), ...values };
    for (const f of group.fields) {
        if (!fieldVisible(f, effective)) continue;
        const value = String(values[f.key] ?? '').trim();
        if (f.type === 'password') {
            if (value) changes[f.key] = value;
        } else if (value && value !== String(f.display || '')) changes[f.key] = value;
    }
    return changes;
}

export function fieldVisible(field, values) {
    return Object.entries(field.show_if || {}).every(([key, allowed]) => allowed.includes(String(values[key] ?? '')));
}

export function optionHelp(field, value) {
    return field.option_help?.[value] || '';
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
