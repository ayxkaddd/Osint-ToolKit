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

// Every setting by what it is, not by the module that declares it, one card per service:
// [section, title, icon, its keys]. A key that isn't listed (a new module's, a plugin's) goes
// under its module's name, in the section its type says.
const CARDS = [
    ['connections', 'GitHub', 'github', ['GITHUB_TOKEN']],
    ['connections', 'GitLab', 'gitlab', ['GITLAB_TOKEN']],
    ['connections', 'OSINT Industries', 'code', ['OSINT_INDUSTRIES_API_KEY']],
    ['connections', 'OathNet', 'database', ['OATHNET_API_KEY']],
    ['connections', 'Funstat', 'message', ['FUNSTAT_API_KEY']],
    ['connections', 'seven.io', 'phone', ['SEVEN_API_KEY']],
    ['connections', 'SerpAPI', 'search', ['SERPAPI_KEY']],
    ['connections', 'WhoisXML', 'globe', ['WHOIS_XML_API_KEY']],
    ['connections', 'SecurityTrails', 'clock-rotate-left', ['SECURITYTRAILS_API_KEY']],
    ['connections', 'VirusTotal', 'shield-virus', ['VIRUSTOTAL_API_KEY']],
    ['connections', 'HackerTarget', 'server', ['HACKER_TARGET_API_KEY']],
    ['connections', 'ipinfo', 'location-dot', ['IPINFO_API_TOKEN']],
    ['connections', 'AbuseIPDB', 'flag', ['ABUSEIPDB_API_KEY']],
    ['connections', 'Shodan', 'satellite-dish', ['SHODAN_API_KEY']],
    ['sessions', 'Telegram', 'telegram', ['TG_API_ID', 'TG_API_HASH']],
    ['sessions', 'Yandex', 'yandex', ['YANDEX_SESSION_COOKIES']],
    ['sessions', 'Microsoft Teams', 'microsoft', ['TEAMS_TOKEN', 'TEAMS_SKYPE_TOKEN', 'TEAMS_REGION']],
    ['sessions', 'Dropbox', 'dropbox', ['DROPBOX_COOKIES', 'DROPBOX_USER_AGENT']],
    ['sessions', 'Notion', 'book', ['NOTION_TOKEN']],
    ['sessions', 'Trello', 'trello', ['TRELLO_SESSION']],
    ['sessions', 'Duolingo', 'language', ['DUOLINGO_JWT', 'DUOLINGO_AUTOCREATE']],
    ['sessions', 'FitOn', 'dumbbell', ['FITON_TOKEN']],
    ['sessions', 'MapMyWalk', 'person-walking', ['MAPMY_TOKEN', 'MAPMY_API_KEY']],
    ['sessions', 'Voxer', 'microphone', ['VOXER_SESSION_KEY', 'VOXER_COOKIES', 'VOXER_ROUTER']],
    ['modules', 'Snow', 'snowflake', ['SNOW']],
    ['modules', 'Data breaches', 'database', ['EMAIL_BREACHES']],
    ['modules', 'Share links', 'share-nodes', ['SHARE_LINKS_AUTO']],
    ['modules', 'Apple phone numbers', 'apple', ['APPLE_PHONES']],
    ['modules', 'Zenoti sites', 'spa', ['ZENOTI_ALL_STORES']],
    ['modules', 'WHOIS', 'globe', ['WHOIS_SOURCE', 'WHOIS_PROXY']],
    ['modules', 'Private networks', 'lock', ['SCAN_PRIVATE_NETWORKS']],
    ['advanced', 'Debug log', 'bug', ['DEBUG_LOG']],
    ['advanced', 'Samsung', 'robot', ['SAMSUNG_SOLVER', 'ANTICAPTCHA_API_KEY', 'SAMSUNG_BROWSER_BIN']],
    ['advanced', 'Snapchat browser', 'snapchat', ['SNAPCHAT_BROWSER_ENABLED', 'SNAPCHAT_BROWSER_BIN']],
    ['advanced', 'GHunt', 'google', ['GHUNT_VENV_PATH', 'GHUNT_SCRIPT_PATH']],
    ['advanced', 'GitFive', 'github', ['GITFIVE_VENV_PATH', 'GITFIVE_SCRIPT_PATH']],
    ['advanced', 'httpx', 'satellite-dish', ['HTTPX_PATH']],
    ['advanced', 'Subfinder', 'sitemap', ['SUBFINDER_PATH']],
    ['advanced', 'Nmap', 'network-wired', ['NMAP_PATH']],
    ['advanced', 'Akamai runtime', 'shield', ['AKAMAI_SOLVER_BIN', 'AKAMAI_RUNTIME', 'AKAMAI_SOLVER_PROXY']],
    ['advanced', 'Cloudflare runtime', 'cloudflare', ['CLOUDFLARE_SOLVER_BIN']],
];

// Modules that use a setting without declaring it in resources.json.
const phones = { name: 'Phone accounts', endpoint: '/phone-accounts' };
const emails = { name: 'Email accounts', endpoint: '/email-accounts' };
const ALSO_USED_BY = {
    GITHUB_TOKEN: [
        emails,
        { name: 'Share link', endpoint: '/share-link' },
        { name: 'GitHub user', endpoint: '/plugins/github_user' },
    ],
    ANTICAPTCHA_API_KEY: [phones],
    SAMSUNG_SOLVER: [phones],
    SAMSUNG_BROWSER_BIN: [phones],
    SNAPCHAT_BROWSER_ENABLED: [emails],
    ZENOTI_ALL_STORES: [phones],
    FITON_TOKEN: [phones],
    DUOLINGO_JWT: [phones],
    TEAMS_TOKEN: [phones],
    VOXER_SESSION_KEY: [phones],
};

const isPath = (field) => /(?:_PATH|_BIN|_RUNTIME)$/.test(field.key);

const sectionOf = (field) => (field.type === 'password' ? 'connections' : isPath(field) ? 'advanced' : 'modules');

export function buildGroups(modules) {
    const groups = new Map();
    const seen = new Map();
    const use = (group, user) => {
        if (!group.usedBy.some((m) => m.endpoint === user.endpoint)) group.usedBy.push(user);
    };
    for (const module of modules)
        for (const field of module.fields) {
            const at = CARDS.findIndex((card) => card[3].includes(field.key));
            const [section, title, icon] =
                at >= 0
                    ? CARDS[at]
                    : [sectionOf(field), module.module, module.icon || (module.plugin ? 'puzzle-piece' : 'gear')];
            const id = `${section}:${title}`;
            if (!groups.has(id))
                groups.set(id, {
                    id,
                    section,
                    title,
                    icon,
                    order: at >= 0 ? at : CARDS.length,
                    fields: [],
                    usedBy: [],
                });
            const group = seen.get(field.key) || groups.get(id);
            if (!seen.has(field.key)) {
                group.fields.push(field);
                seen.set(field.key, group);
            }
            // the toolkit's own settings have no page to link to
            if (module.endpoint) use(group, { name: module.module, endpoint: module.endpoint });
            (ALSO_USED_BY[field.key] || []).forEach((user) => use(group, user));
        }
    const out = [...groups.values()].filter((g) => g.fields.length).sort((a, b) => a.order - b.order);
    // a card's fields in its own order, however the modules declare them
    for (const group of out) {
        const keys = CARDS[group.order]?.[3];
        if (keys) group.fields.sort((a, b) => keys.indexOf(a.key) - keys.indexOf(b.key));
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
