// Renders a saved result's payload the way the investigation page shows it.
// Shared by the investigation page and the notes editor (result snapshots in notes).

const MODULES = {
    ns: { name: 'Shared NS Domains', icon: 'network-wired', page: '/ns' },
    whois: { name: 'WHOIS', icon: 'circle-info', page: '/whois' },
    dns_recon: { name: 'DNS Reconnaissance', icon: 'globe', page: '/dnsrecon' },
    username: { name: 'Username Search', icon: 'user-check', page: '/username' },
    hlr: { name: 'HLR Phone Lookup', icon: 'phone', page: '/phone' },
    gitfive: { name: 'GitHub Recon (GitFive)', icon: 'github', page: '/gitfive' },
    vk_profile: { name: 'VK Profile History', icon: 'user', page: '/vk' },
    oi: { name: 'OSINT Industries', icon: 'shield', page: '/oi' },
    cavalier: { name: 'Hudson Rock Cavalier', icon: 'shield', page: '/cavalier' },
    ghunt: { name: 'GHunt Google Recon', icon: 'envelope', page: '/ghunt' },
    web_search: { name: 'Web Dorking', icon: 'magnifying-glass', page: '/websearch' },
    data_search: { name: 'Local Data Search', icon: 'file-lines' }, // removed module; old results stay readable
    face_search: { name: 'Face Search', icon: 'face-smile', page: '/face-search' },
    sharetrace: { name: 'ShareTrace', icon: 'share-nodes', page: null }, // before Share link; old results stay readable
    share_link: { name: 'Share link', icon: 'share-nodes', page: '/share-link' },
    funstat: { name: 'Telegram Funstat', icon: 'message', page: '/funstat' },
    ip: { name: 'IP Lookup', icon: 'location-dot', page: '/ip' },
    website: { name: 'Website contacts', icon: 'address-book', page: '/website' },
    payment_link: { name: 'Payment link', icon: 'credit-card', page: '/payment' },
    oathnet: { name: 'OathNet', icon: 'database', page: '/oathnet' },
    email_finder: { name: 'Email finder', icon: 'envelope-open-text', page: '/email-finder' },
    email_accounts: { name: 'Email accounts', icon: 'at', page: '/email-accounts' },
    phone_accounts: { name: 'Phone accounts', icon: 'mobile-screen-button', page: '/phone-accounts' },
    phone: { name: 'Phone analysis', icon: 'phone', page: '/phone' },
    manual: { name: 'Added manually', icon: 'upload', page: null },
};

const METHOD_LABELS = {
    tme_profile: 't.me profile',
    lookup_ns: 'Shared domains',
    whois_analysis: 'WHOIS analysis',
    lookup_whois: 'WHOIS lookup',
    lookup_whois_history: 'WHOIS history',
    fingerprint: 'Website fingerprints',
    lookup_dns_recon: 'Recon',
    lookup_username: 'Username search',
    hlr_lookup: 'HLR lookup',
    lookup_gitfive: 'Profile',
    lookup_vk_profile: 'Profile history',
    lookup_oi: 'Report',
    search_infostealers: 'Infostealer lookup',
    lookup_ghunt_email: 'Email',
    lookup_ghunt_gaia: 'Gaia ID',
    lookup_ghunt_drive: 'Drive',
    lookup_ghunt_geolocate: 'BSSID geolocation',
    lookup_ghunt_spiderdal: 'Digital Asset Links',
    search_osint: 'Auto dorks',
    search_custom_dorks: 'Custom dorks',
    search_data: 'Search',
    search_data_get: 'Search',
    search_faces: 'Face match',
    lookup_user: 'User',
    lookup_group: 'Group',
    stats_min: 'Stats',
    stats: 'Full stats',
    groups: 'Groups',
    messages: 'Messages (page)',
    all_messages: 'All messages',
    names_history: 'Names history',
    names_and_usernames_history: 'Name & username history',
    usernames_history: 'Usernames history',
    common_groups_stat: 'People in the same groups',
    common_groups: 'Shared groups',
    stickers: 'Sticker packs made',
    reputation: 'Reputation',
    group_members: 'Members',
    search_text: 'Text search',
    username_usage: 'Username usage',
    ip_lookup: 'IP info',
    lookup_website: 'Contacts',
    lookup_payment_link: 'Merchant',
    search: 'Search',
    more: 'More results',
    find_emails: 'Email addresses',
    check_email: 'Sites registered',
    phone_info: 'Offline analysis',
    enrich_links: 'Link enrichment',
    lookup_links: 'Links',
    auto: 'Share links found',
    run: 'Lookup', // plugins
    upload: 'Outside source',
};

const moduleInfo = (service) =>
    MODULES[service] || {
        name: (service || 'unknown').replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase()),
        icon: 'terminal',
        page: null,
    };
const methodLabel = (method) => METHOD_LABELS[method] || (method || '').replace(/_/g, ' ');

function renderParameters(params) {
    const kwargs = (params && (params.kwargs || params)) || {};
    const entries = Object.entries(kwargs).filter(([, v]) => v !== null && v !== undefined && v !== '' && v !== false);
    if (!entries.length) return '<div></div>';
    return `<div class="flex flex-wrap gap-1.5">${entries
        .map(([k, v]) => {
            let text = typeof v === 'object' ? JSON.stringify(v) : String(v);
            if (text.length > 120) text = text.slice(0, 120) + '…';
            return `<span class="px-2 py-1 bg-gray-900 rounded-md text-xs border border-gray-800 font-mono"><span class="text-purple-400">${escapeHtml(k)}:</span> <span class="text-gray-200">${escapeHtml(text)}</span></span>`;
        })
        .join('')}</div>`;
}

// ----------------- RENDERERS -----------------

function safeRender(service, method, data, record) {
    try {
        if (typeof isPluginResult === 'function' && isPluginResult(data)) return renderPluginResult(data, record);
        const renderer = RENDERERS[`${service}.${method}`] || RENDERERS[service];
        if (renderer) return renderer(data, record) || renderValue(data);
    } catch (e) {
        console.error(`Renderer for ${service}.${method} failed:`, e);
    }
    return renderValue(data);
}

const RENDERERS = {
    'ns.lookup_ns': (data) => renderDomainList(Array.isArray(data) ? data : []),
    'ns.whois_analysis': (data) => renderWhoisAnalysis((data && data.domains) || {}),
    'ns.fingerprint': renderFingerprints,
    'whois.lookup_whois_history': renderWhoisHistory,
    'whois.lookup_whois': renderWhoisRecord,
    dns_recon: renderDnsRecon,
    username: renderUsernameSearch,
    hlr: renderHlr,
    gitfive: renderGitFive,
    vk_profile: renderVkProfile,
    oi: renderOi,
    cavalier: renderCavalier,
    ghunt: (data) => ghuntResultHtml(data), // static/js/ghunt_cards.js
    web_search: renderWebSearch,
    face_search: renderFaceSearch,
    'funstat.lookup_user': renderFunstatUsers,
    'funstat.groups': renderFunstatGroups,
    'funstat.tme_profile': renderTmeProfile,
    'funstat.messages': (data) => renderFunstatMessages(data && data.messages),
    'funstat.all_messages': (data) => renderFunstatMessages(data && data.messages),
    'funstat.group_members': (data) =>
        renderTable(Array.isArray(data) ? data : [], [
            'first_name',
            'last_name',
            'username',
            'id',
            'is_admin',
            'today_msg',
        ]),
    'funstat.search_text': renderFunstatTextSearch,
    'funstat.common_groups_stat': (data) =>
        renderTable(Array.isArray(data) ? data : [], [
            'first_name',
            'last_name',
            'username',
            'user_id',
            'common_groups',
            'is_user_active',
        ]),
    'funstat.common_groups': (data) =>
        renderTable(Array.isArray(data) ? data : [], ['title', 'username', 'id', 'is_channel']),
    'funstat.stickers': renderFunstatStickers,
    'funstat.username_usage': renderFunstatUsernameUsage,
    'funstat.reputation': (data) => renderValue(data && typeof data === 'object' && 'data' in data ? data.data : data),
    'phone.phone_info': renderPhoneInfo,
    ip: renderIpInfo,
    website: renderWebsiteContacts,
    email_finder: renderEmailFinder,
    email_accounts: renderEmailAccounts,
    phone_accounts: renderEmailAccounts,
    payment_link: renderPaymentLink,
    share_link: renderShareLink,
    sharetrace: renderShareLink,
    oathnet: renderOathNet,
    manual: renderManual,
};

function stat(label, value, color = 'text-white') {
    return `
        <div class="bg-gray-900 p-3 rounded-lg border border-gray-800 text-center min-w-0">
            <div class="text-lg font-bold ${color} truncate">${escapeHtml(value ?? '—')}</div>
            <div class="text-xs text-gray-400">${escapeHtml(label)}</div>
        </div>`;
}

function link(url, text) {
    const href = safeUrl(url);
    if (!href) return escapeHtml(text || url || '');
    return `<a href="${escapeAttr(href)}" target="_blank" rel="noopener noreferrer" class="text-blue-400 hover:underline break-all">${escapeHtml(text || url)}</a>`;
}

// type: the identifier type of the values (e.g. 'domain'); emails are recognised anyway
function chips(values, limit = 200, cls = 'font-mono', type = null) {
    const chip = (v) => {
        const t = pivotTypeFor(type, v) || pivotTypeFor('email', v);
        return t
            ? pivotChip(t, String(v).trim().replace(/^@/, ''), v)
            : `<span class="bg-gray-900 px-2 py-1 rounded-md text-xs ${cls} text-gray-200 border border-gray-800 break-all">${escapeHtml(v)}</span>`;
    };
    const shown = values.slice(0, limit).map(chip).join('');
    const more =
        values.length > limit
            ? `<span class="text-xs text-gray-500 px-2 py-1">+${values.length - limit} more (see Raw JSON)</span>`
            : '';
    return `<div class="flex flex-wrap gap-1.5">${shown}${more}</div>`;
}

// Generic, readable rendering for any JSON value.
// key: the field name the value came from (decides whether it is an identifier)
function renderValue(value, depth = 0, key = null) {
    if (value === null || value === undefined || value === '') return '<span class="text-gray-500">—</span>';
    if (typeof value !== 'object') {
        const text = String(value);
        if (/^https?:\/\//i.test(text)) return link(text);
        if (text.length > 300)
            return `<div class="whitespace-pre-wrap break-words text-sm text-gray-200 max-h-64 overflow-y-auto">${pivotInText(text)}</div>`;
        return `<span class="text-gray-200 break-words">${pivotField(key, text)}</span>`;
    }
    if (depth >= 3) {
        return `<pre class="text-xs text-gray-400 whitespace-pre-wrap break-all max-h-48 overflow-y-auto">${escapeHtml(JSON.stringify(value, null, 2))}</pre>`;
    }
    if (Array.isArray(value)) {
        if (!value.length) return '<span class="text-gray-500">none</span>';
        if (value.every((v) => v === null || typeof v !== 'object'))
            return chips(value.map(String), 200, 'font-mono', pivotKeyType(key));
        if (value.every((v) => v && typeof v === 'object' && !Array.isArray(v))) return renderTable(value);
        return `<div class="space-y-2">${value
            .slice(0, 50)
            .map((v) => `<div class="bg-gray-900/60 rounded-lg p-2">${renderValue(v, depth + 1)}</div>`)
            .join('')}</div>`;
    }
    const entries = Object.entries(value);
    if (!entries.length) return '<span class="text-gray-500">empty</span>';
    return `
        <dl class="grid grid-cols-1 md:grid-cols-[minmax(8rem,auto)_1fr] gap-x-4 gap-y-1.5 text-sm">
            ${entries
                .map(
                    ([k, v]) => `
                <dt class="text-gray-500 text-xs pt-0.5 break-all">${escapeHtml(k.replace(/_/g, ' '))}</dt>
                <dd class="min-w-0">${renderValue(v, depth + 1, k)}</dd>
            `
                )
                .join('')}
        </dl>`;
}

function renderTable(rows, columns = null, limit = 200) {
    if (!rows.length) return '<p class="text-gray-400 text-sm">No entries.</p>';
    if (!columns) {
        const counts = {};
        rows.slice(0, 50).forEach((r) =>
            Object.entries(r).forEach(([k, v]) => {
                if (v !== null && v !== '' && typeof v !== 'object') counts[k] = (counts[k] || 0) + 1;
            })
        );
        columns = Object.keys(counts)
            .sort((a, b) => counts[b] - counts[a])
            .slice(0, 8);
    }
    const cell = (v, column) => {
        if (v === null || v === undefined || v === '') return '<span class="text-gray-600">—</span>';
        if (typeof v === 'object')
            return `<span class="text-gray-400 font-mono text-[11px]">${escapeHtml(JSON.stringify(v).slice(0, 80))}</span>`;
        const text = String(v);
        return /^https?:\/\//i.test(text)
            ? link(text, text.length > 60 ? text.slice(0, 60) + '…' : text)
            : pivotField(column, text);
    };
    return `
        <div class="overflow-x-auto border border-gray-800 rounded-lg max-h-[32rem] overflow-y-auto">
            <table class="w-full text-xs">
                <thead class="bg-gray-900 sticky top-0"><tr>${columns.map((c) => `<th class="text-left px-3 py-2 text-gray-400 font-semibold whitespace-nowrap">${escapeHtml(c.replace(/_/g, ' '))}</th>`).join('')}</tr></thead>
                <tbody>${rows
                    .slice(0, limit)
                    .map(
                        (r) =>
                            `<tr class="border-t border-gray-800/80 hover:bg-gray-900/60">${columns.map((c) => `<td class="px-3 py-1.5 text-gray-200 align-top break-words max-w-xs">${cell(r[c], c)}</td>`).join('')}</tr>`
                    )
                    .join('')}</tbody>
            </table>
        </div>
        ${rows.length > limit ? `<p class="text-xs text-gray-500 mt-2">Showing ${limit} of ${rows.length} (see Raw JSON for all)</p>` : ''}`;
}

function renderDomainList(domains) {
    return `
        <div class="space-y-2">
            <span class="text-sm font-semibold text-gray-300">${domains.length} shared domain${domains.length === 1 ? '' : 's'}</span>
            <div class="max-h-80 overflow-y-auto">${chips(domains, 500)}</div>
        </div>`;
}

registerActions({ accountsShow, imageLoadFailed, oathnetFiles, oathnetFile, oathnetDownload, oathnetImageFailed });
