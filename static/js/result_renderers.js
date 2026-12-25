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

// Something added by hand: text, identifiers, a link and files (screenshots, exports, pages)
const INLINE_FILE_EXTS = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'pdf', 'txt', 'csv', 'tsv', 'log', 'md', 'json'];
const IMAGE_FILE_EXTS = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp'];

function fileSize(bytes) {
    if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
    if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
    return `${bytes} B`;
}

// A date as precise as it was given: "2019", "Mar 2019", "5 Mar 2019" or a local time (UTC stored)
function eventDateText(date, precision) {
    if (!date) return '';
    const [y, m, d] = String(date).slice(0, 10).split('-').map(Number);
    if (precision === 'year') return String(y);
    if (precision === 'month')
        return new Date(y, m - 1, 1).toLocaleDateString(undefined, { year: 'numeric', month: 'short' });
    if (precision === 'time')
        return new Date(`${date}Z`).toLocaleString(undefined, {
            year: 'numeric',
            month: 'short',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
        });
    return new Date(y, m - 1, d).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

// Phone numbers in something added by hand that were written without a country code: the
// full numbers each could be. Picking one adds it (investigation page, investigation_results.js).
function noCountryCodeHtml(numbers, record) {
    if (!numbers || !numbers.length || !window.manualPhonePicking) return '';
    return `<div class="bg-amber-900/20 border border-amber-700/40 rounded-lg p-3 space-y-3 text-sm" data-manual-child="${escapeAttr((record && record.child_id) || '')}">
        <div class="text-amber-200"><i class="fas fa-phone mr-1.5" aria-hidden="true"></i>${numbers.length === 1 ? 'This number has' : 'These numbers have'} no country code, so ${numbers.length === 1 ? "it isn't saved as a phone number" : "they aren't saved as phone numbers"}. Pick the right one:</div>
        ${numbers
            .map(
                (n) => `<div class="flex flex-wrap items-center gap-1.5">
            <span class="font-mono text-white mr-1">${escapeHtml(n.typed)}</span>
            ${
                (n.suggestions || []).length
                    ? n.suggestions
                          .map(
                              (s) => `<button type="button" data-manual-phone="${escapeAttr(s.value)}"
                class="inline-flex items-center gap-2 px-2.5 py-1.5 rounded bg-gray-800 hover:bg-purple-700/50 border border-gray-700 text-xs">
                <span class="font-mono text-purple-200">${escapeHtml(s.display)}</span><span class="text-gray-400">${escapeHtml(s.country)}</span></button>`
                          )
                          .join('')
                    : '<span class="text-xs text-gray-500">not a valid number in any of the likely countries</span>'
            }</div>`
            )
            .join('')}
    </div>`;
}

function renderManual(d, record) {
    if (!d || d.kind !== 'manual') return renderValue(d);
    const investigation =
        (record && record.investigation_id) || window.pageInvestigationId || window.notesForInvestigation;
    const fileUrl = (f, download = false) =>
        `/api/investigations/${encodeURIComponent(investigation)}/files/${encodeURIComponent(f.stored)}` +
        (download ? `?download=1&filename=${encodeURIComponent(f.name)}` : '');
    const files = d.files || [];
    const images = files.filter((f) => IMAGE_FILE_EXTS.includes(f.stored.split('.').pop()));
    const others = files.filter((f) => !images.includes(f));
    // what the server found in it (names, numbers written without "+"...), shown where it is written
    const found = d.found || [];
    const entities = Object.entries(d.entities || {})
        .flatMap(([type, values]) => (values || []).map((value) => ({ type, value })))
        // identifier lines that weren't one identifier each ("Тел: +380...", two on a line)
        .concat(found.filter((f) => String(f.path || '').startsWith('identifier_lines')));
    const meta = [
        d.source ? `<span><i class="fas fa-tag mr-1 text-gray-500"></i>${pivotInText(d.source)}</span>` : '',
        d.date
            ? `<span><i class="fas fa-calendar mr-1 text-gray-500"></i>${escapeHtml(eventDateText(d.date, d.date_precision))}</span>`
            : '',
        d.url ? `<span><i class="fas fa-link mr-1 text-gray-500"></i>${link(d.url)}</span>` : '',
    ].filter(Boolean);
    const hash = (f) =>
        `<span class="font-mono text-[10px] text-gray-500 truncate" title="SHA-256 ${escapeAttr(f.sha256)}">sha256 ${escapeHtml((f.sha256 || '').slice(0, 16))}…</span>`;
    const contents = (f) => {
        if (f.content === undefined || f.content === null) return '';
        const body =
            typeof f.content === 'string'
                ? `<pre class="text-xs text-gray-300 whitespace-pre-wrap break-words max-h-96 overflow-y-auto">${pivotInText(f.content.slice(0, 50000), found)}${f.content.length > 50000 ? '\n…' : ''}</pre>`
                : renderValue(f.content);
        return `<details class="mt-2"><summary class="text-xs text-gray-500 hover:text-gray-300 cursor-pointer select-none">Show contents</summary><div class="mt-2">${body}</div></details>`;
    };
    return `
        <div class="space-y-4">
            ${meta.length ? `<div class="flex flex-wrap gap-x-5 gap-y-1 text-sm text-gray-300">${meta.join('')}</div>` : ''}
            ${d.text ? `<div class="whitespace-pre-wrap break-words text-sm text-gray-200 bg-gray-900/60 border border-gray-800 rounded-lg p-3 max-h-96 overflow-y-auto">${pivotInText(d.text, found)}</div>` : ''}
            ${noCountryCodeHtml(d.no_country_code, record)}
            ${d.data !== null && d.data !== undefined ? renderValue(d.data) : ''}
            ${entities.length ? identifierGroupsHtml(entities) : ''}
            ${
                images.length
                    ? `<div class="grid grid-cols-2 md:grid-cols-4 gap-3">${images
                          .map(
                              (f) => `
                <figure class="bg-gray-900 border border-gray-800 rounded-lg overflow-hidden">
                    <img src="${escapeAttr(fileUrl(f))}" alt="" loading="lazy" data-image-view="" data-image-title="${escapeAttr(f.name)}"
                        data-image-note="${escapeAttr(`${fileSize(f.size)} · SHA-256 ${f.sha256}`)}" class="w-full h-36 object-cover cursor-zoom-in">
                    <figcaption class="px-2 py-1.5 flex items-center justify-between gap-2 text-xs">
                        <span class="truncate text-gray-300" title="${escapeAttr(f.name)}">${escapeHtml(f.name)}</span>
                        <a href="${escapeAttr(fileUrl(f, true))}" class="text-gray-400 hover:text-white shrink-0" title="Download the original"><i class="fas fa-download"></i></a>
                    </figcaption>
                </figure>`
                          )
                          .join('')}</div>`
                    : ''
            }
            ${others
                .map((f) => {
                    const ext = f.stored.split('.').pop();
                    return `
                <div class="bg-gray-900 border border-gray-800 rounded-lg px-3 py-2">
                    <div class="flex items-center gap-3">
                        <i class="fas ${ext === 'pdf' ? 'fa-file-pdf' : 'fa-file'} text-purple-300"></i>
                        <div class="min-w-0 flex-1">
                            <div class="text-sm text-gray-200 truncate" title="${escapeAttr(f.name)}">${escapeHtml(f.name)}</div>
                            <div class="flex items-center gap-2"><span class="text-[11px] text-gray-500">${escapeHtml(fileSize(f.size))}</span>${hash(f)}</div>
                        </div>
                        ${INLINE_FILE_EXTS.includes(ext) ? `<a href="${escapeAttr(fileUrl(f))}" target="_blank" rel="noopener" class="px-2 py-1 rounded bg-gray-800 hover:bg-gray-700 text-xs">Open</a>` : ''}
                        <a href="${escapeAttr(fileUrl(f, true))}" class="px-2 py-1 rounded bg-gray-800 hover:bg-gray-700 text-xs">Download</a>
                    </div>
                    ${contents(f)}
                </div>`;
                })
                .join('')}
        </div>`;
}

function renderPhoneInfo(d) {
    if (!d || !d.e164) return renderValue(d);
    return `
        <div class="space-y-3">
            <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
                ${stat('Number', d.international)}
                ${stat('Country', d.location || d.region)}
                ${stat('Original carrier', d.carrier || 'unknown')}
                ${stat('Line type', d.line_type)}
            </div>
            <div class="text-xs text-gray-500">${d.valid ? 'Valid number' : 'Not a valid number'} · ${escapeHtml((d.timezones || []).join(', '))}</div>
            <div class="flex flex-wrap gap-2 text-xs">
                ${link(d.links && d.links.whatsapp, 'WhatsApp')} ${link(d.links && d.links.telegram, 'Telegram')} ${link(d.links && d.links.google, 'Google (all formats)')}
            </div>
        </div>`;
}

function renderIpInfo(d) {
    if (!d || !d.ip) return renderValue(d);
    const b = d.basic_info || {};
    const a = d.abuse_info || null;
    const sh = d.shodan_info || null;
    return `
        <div class="space-y-3">
            <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
                ${stat('IP', d.ip)}
                ${stat('Location', [b.city, b.country].filter(Boolean).join(', ') || '—')}
                ${stat('Network', b.org || '—')}
                ${stat('Reverse DNS', d.reverse_dns || '—')}
            </div>
            ${a && !a.error ? `<div class="text-sm">AbuseIPDB: <b class="${a.abuseConfidenceScore > 50 ? 'text-red-300' : 'text-emerald-300'}">${escapeHtml(a.abuseConfidenceScore)}%</b> confidence, ${escapeHtml(a.totalReports)} reports${a.isTor ? ' · <span class="text-yellow-300">Tor exit</span>' : ''}</div>` : ''}
            ${sh && !sh.error && sh.ports ? `<div class="text-sm">Shodan open ports: ${escapeHtml(sh.ports.join(', ') || 'none')}${(sh.vulns || []).length ? ` · <span class="text-red-300">${escapeHtml(sh.vulns.length)} CVEs</span>` : ''}</div>` : ''}
            ${(d.warnings || []).map((w) => `<div class="text-xs text-yellow-300">${escapeHtml(w)}</div>`).join('')}
        </div>`;
}

// ----------------- Website contacts and payment links -----------------
// (also the module pages' own view: static/js/services/website.js, payment.js)

function webRow(label, html) {
    return html
        ? `<div class="grid grid-cols-[8rem_minmax(0,1fr)] gap-3 py-1 text-sm"><div class="text-gray-500">${escapeHtml(label)}</div><div class="text-gray-100 break-words min-w-0">${html}</div></div>`
        : '';
}

function webSection(icon, title, inner, note = '') {
    return inner
        ? `<section class="bg-gray-900 rounded-lg p-5 border border-gray-800 min-w-0">
            <h3 class="flex items-center justify-between gap-2 font-bold mb-3"><span><i class="fas ${icon} text-purple-300 mr-2"></i>${escapeHtml(title)}</span><span class="text-xs font-normal text-gray-500">${escapeHtml(note)}</span></h3>${inner}</section>`
        : '';
}

function webLink(url, label = url) {
    const safe = url && safeUrl(url);
    return safe
        ? `<a href="${escapeAttr(safe)}" target="_blank" rel="noopener noreferrer" class="text-purple-300 hover:text-white break-all">${escapeHtml(label)}</a>`
        : escapeHtml(label || '');
}

const webChips = (type, values) => (values || []).map((v) => pivotChip(type, v)).join(' ');

// Who a payment link pays (payment_links.lookup), as a card
function renderPaymentLink(m) {
    if (!m || !m.provider) return renderValue(m);
    const withCurrency = (value) =>
        value ? [value, /[A-Z]{3}$/.test(value) ? '' : m.currency].filter(Boolean).join(' ') : '';
    // a jar or a pot shows what it collected, a link what it asks for
    const collected = m.link_type === 'jar' || m.provider === 'Lydia';
    const who = m.kind === 'person' ? 'person' : m.account_type === 'charity' ? 'charity' : 'merchant';
    // every contact found, not only the headline one (Shop Pay reads a store's whole contact set)
    const emails = (m.entities && m.entities.email) || (m.email ? [m.email] : []);
    const phones = (m.entities && m.entities.phone) || (m.phone ? [m.phone] : []);
    // Shop lists the store's contact channels; show the web/social ones here (email and phone
    // have their own rows above)
    const links = (m.contacts || [])
        .filter((c) => c && c.target && /^https?:\/\//.test(c.target))
        .map((c) => webLink(c.target, c.method || 'link'))
        .join(' · ');
    // a Revolut account's bank details, as the page gives them to a payer who chooses a transfer
    const banks = (m.bank_accounts || [])
        .map(
            (
                b
            ) => `<div class="mb-1"><span class="text-xs text-gray-500">${escapeHtml(b.type === 'local' ? 'Local' : 'International')}${b.currency ? ` · ${escapeHtml(b.currency)}` : ''}</span>
                ${(b.fields || []).map(([title, value]) => `<div><span class="text-gray-400">${escapeHtml(title)}:</span> <span class="font-mono">${escapeHtml(value)}</span></div>`).join('')}</div>`
        )
        .join('');
    const pages = [
        ['Support', m.support_url],
        ['Privacy policy', m.privacy_url],
        ['Terms', m.terms_url],
    ]
        .filter(([, url]) => url)
        .map(([label, url]) => webLink(url, label))
        .join(' · ');
    return `
        <section class="bg-gray-900 rounded-lg p-5 border border-gray-800 min-w-0">
            <div class="flex items-start gap-3 mb-3">
                ${m.logo ? `<img src="${escapeAttr(safeUrl(m.logo))}" alt="" referrerpolicy="no-referrer" data-img-error="hideImage" class="w-12 h-12 rounded-lg object-cover border border-gray-700">` : `<div class="w-12 h-12 rounded-lg bg-gray-800 flex items-center justify-center"><i class="fas ${m.kind === 'person' ? 'fa-user' : 'fa-store'} text-gray-400"></i></div>`}
                <div class="min-w-0">
                    <div class="text-xs uppercase tracking-wider text-gray-500">${escapeHtml(m.provider)} · ${who}${m.link_type ? ` · ${escapeHtml(m.link_type)}` : ''}</div>
                    <div class="text-lg font-bold text-white break-words">${m.name ? (m.kind === 'person' ? pivotText('name', m.name) : escapeHtml(m.name)) : 'No name given'}</div>
                </div>
            </div>
            ${webRow('Email', emails.map((e) => pivotChip('email', e)).join(' '))}
            ${webRow('Phone', phones.map((p) => pivotText('phone', p)).join(' '))}
            ${webRow('Website', m.website ? `${webLink(m.website)}` : '')}
            ${webRow('Shop page', m.shop_url ? webLink(m.shop_url) : '')}
            ${webRow('Shopify store', m.myshopify_domain ? pivotChip('domain', m.myshopify_domain) : '')}
            ${webRow('Links', links)}
            ${webRow('Address', escapeHtml(m.address || ''))}
            ${webRow('Country', escapeHtml(m.country || ''))}
            ${webRow('Statement descriptor', escapeHtml(m.statement_descriptor || ''))}
            ${webRow(m.link_type === 'jar' ? 'Jar' : 'Product', escapeHtml(m.product || ''))}
            ${webRow(collected ? 'Collected' : 'Amount', escapeHtml(withCurrency(m.amount)))}
            ${webRow('Goal', escapeHtml(withCurrency(m.goal)))}
            ${webRow('Paid back', escapeHtml(m.paid || ''))}
            ${webRow('Account holder', m.account_holder ? pivotText('name', m.account_holder) : '')}
            ${webRow('IBAN', m.iban && !banks ? `<span class="font-mono">${escapeHtml(m.iban)}</span>` : '')}
            ${webRow('BIC', m.bic && !banks ? escapeHtml(m.bic) : '')}
            ${webRow('Bank details', banks)}
            ${webRow('Revtag', m.username ? pivotChip('username', m.username) : '')}
            ${webRow('Account', m.account_type !== 'charity' ? escapeHtml(m.account_type || '') : '')}
            ${webRow('Plan', escapeHtml(m.plan ? m.plan.toLowerCase() : ''))}
            ${webRow('Payment methods', escapeHtml(m.payment_methods || ''))}
            ${webRow('Description', escapeHtml(m.description || ''))}
            ${webRow('Merchant code', escapeHtml(m.merchant_code || ''))}
            ${webRow('Stripe account', m.account_id ? pivotChip('site_id', m.account_id) : '')}
            ${webRow('Pages', pages)}
            ${webRow('Status', escapeHtml(m.closed ? 'closed' : m.status || ''))}
            ${webRow('Link', m.link ? webLink(m.link, m.link.length > 70 ? `${m.link.slice(0, 69)}…` : m.link) : '')}
            ${m.note ? `<p class="mt-3 text-xs text-yellow-200/90 bg-yellow-900/20 border border-yellow-800/50 rounded-lg px-3 py-2">${escapeHtml(m.note)}</p>` : ''}
        </section>`;
}

// Who shared a link or owns what it points to (share_links.lookup): one reading, or a list
// of them ({results}); ShareTrace's saved results ({platform, data}) read the same way
const SHARE_LINK_ICONS = {
    TikTok: 'fab fa-tiktok',
    Instagram: 'fab fa-instagram',
    Pinterest: 'fab fa-pinterest',
    Substack: 'fas fa-newspaper',
    Suno: 'fas fa-music',
    Reddit: 'fab fa-reddit',
    Discord: 'fab fa-discord',
    Telegram: 'fab fa-telegram',
    ChatGPT: 'fas fa-robot',
    Claude: 'fas fa-robot',
    Perplexity: 'fas fa-magnifying-glass',
    OneDrive: 'fab fa-microsoft',
    Google: 'fab fa-google',
    Notion: 'fas fa-file-lines',
    GitHub: 'fab fa-github',
    GitLab: 'fab fa-gitlab',
    'Hugging Face': 'fas fa-face-smile',
    YouTube: 'fab fa-youtube',
    LinkedIn: 'fab fa-linkedin',
    'Google Calendar': 'fas fa-calendar-days',
    'Microsoft Teams': 'fab fa-microsoft',
    'Microsoft Forms': 'fas fa-clipboard-list',
    'Microsoft Bookings': 'fas fa-calendar-check',
    iCloud: 'fab fa-apple',
    Steam: 'fab fa-steam',
    Bluesky: 'fas fa-cloud',
    Xiaohongshu: 'fas fa-book-open',
    Loom: 'fas fa-video',
    Box: 'fas fa-box',
};

function shareTraceRow(row) {
    if (!row || row.site || !('platform' in row || 'data' in row)) return row;
    const d = row.data || {};
    const platform = String(row.platform || 'link');
    const known = ['username', 'user_id', 'name', 'nickname', 'display_name', 'email', 'avatar_url', 'photo_url'];
    return {
        link: row.url || row.link,
        site: platform.charAt(0).toUpperCase() + platform.slice(1),
        relation: 'shared the link',
        username: d.username || d.handle,
        user_id: d.user_id,
        name: d.name || d.nickname || d.display_name || d.fullname,
        email: d.email,
        avatar_url: d.avatar_url || d.photo_url,
        profile_url: d.profile || d.profile_url,
        bio: d.signature || d.bio,
        details: Object.fromEntries(
            Object.entries(d).filter(([k, v]) => !known.includes(k) && v !== null && typeof v !== 'object')
        ),
        error: row.error,
    };
}

function shareLinkValue(value) {
    if (Array.isArray(value)) return value.map((v) => shareLinkValue(v)).join(', ');
    if (typeof value === 'boolean') return value ? 'yes' : 'no';
    const text = String(value ?? '');
    return /^https?:\/\//.test(text) ? webLink(text) : escapeHtml(text);
}

function shareLinkCard(raw) {
    const r = shareTraceRow(raw) || {};
    const icon = SHARE_LINK_ICONS[r.site] || 'fas fa-link';
    const linkRow = r.link ? webLink(r.link, r.link.length > 70 ? `${r.link.slice(0, 69)}…` : r.link) : '';
    if (r.error)
        return `
        <section class="bg-gray-900 rounded-lg p-4 border border-gray-800 min-w-0">
            <div class="text-xs uppercase tracking-wider text-gray-500 mb-1"><i class="${escapeAttr(icon)} mr-1"></i>${escapeHtml(r.site || 'Link')}</div>
            <div class="text-sm break-all">${linkRow}</div>
            <p class="text-sm text-gray-400 mt-1">${escapeHtml(r.error)}</p>
        </section>`;
    const telegram = r.site === 'Telegram';
    const title =
        r.name || (r.username ? `@${r.username}` : '') || r.email || r.user_id || r.details?.Workspace || r.site;
    const profile = r.profile_url
        ? ` <a href="${escapeAttr(safeUrl(r.profile_url))}" target="_blank" rel="noopener noreferrer" class="text-gray-500 hover:text-white" title="Open the profile"><i class="fas fa-up-right-from-square text-xs"></i></a>`
        : '';
    const userId = r.user_id
        ? telegram
            ? pivotChip('telegram_id', r.user_id)
            : r.site === 'Google'
              ? pivotText('gaia_id', r.user_id)
              : `<span class="font-mono">${escapeHtml(r.user_id)}</span>`
        : '';
    const others = (r.others || [])
        .map(
            (o) =>
                `<div>${o.name ? pivotText('name', o.name) : ''} ${o.email ? pivotChip('email', o.email) : ''}${o.role ? ` <span class="text-xs text-gray-500">${escapeHtml(o.role)}</span>` : ''}</div>`
        )
        .join('');
    const details = Object.entries(r.details || {})
        .map(([label, value]) => webRow(label, shareLinkValue(value)))
        .join('');
    return `
        <section class="bg-gray-900 rounded-lg p-4 border border-gray-800 min-w-0">
            <div class="flex items-start gap-3 mb-3">
                ${r.avatar_url ? `<img src="${escapeAttr(safeUrl(r.avatar_url))}" alt="" referrerpolicy="no-referrer" data-image-view="" data-img-error="hideImage" class="w-12 h-12 rounded-full object-cover border border-gray-700">` : `<div class="w-12 h-12 rounded-full bg-gray-800 flex items-center justify-center"><i class="${escapeAttr(icon)} text-gray-400"></i></div>`}
                <div class="min-w-0">
                    <div class="text-xs uppercase tracking-wider text-gray-500"><i class="${escapeAttr(icon)} mr-1"></i>${escapeHtml(r.site || 'Link')}${r.relation ? ` · ${escapeHtml(r.relation)}` : ''}</div>
                    <div class="text-lg font-bold text-white break-words">${escapeHtml(title || '')}</div>
                </div>
            </div>
            ${webRow('Username', r.username ? `${pivotChip(telegram ? 'telegram_username' : 'username', r.username)}${profile}` : '')}
            ${webRow('Name', r.name ? pivotText('name', r.name) : '')}
            ${webRow('Email', r.email ? pivotChip('email', r.email) : '')}
            ${webRow('User ID', userId)}
            ${webRow('Profile', r.profile_url && !r.username ? webLink(r.profile_url) : '')}
            ${webRow('Country', escapeHtml(r.country || ''))}
            ${webRow('Bio', r.bio ? pivotInText(r.bio) : '')}
            ${webRow('Date', escapeHtml(r.date || ''))}
            ${details}
            ${webRow(r.site === 'Notion' ? 'Other editors' : r.site === 'Google' ? 'Shared with' : 'Other addresses', others)}
            ${webRow('Opened', r.opened ? webLink(r.opened) : '')}
            ${webRow('Link', linkRow)}
            ${r.note ? `<p class="mt-3 text-xs text-gray-400 border-l-2 border-gray-700 pl-3">${escapeHtml(r.note)}</p>` : ''}
        </section>`;
}

function renderShareLink(d) {
    if (!d || typeof d !== 'object') return renderValue(d);
    const rows = Array.isArray(d.results) ? d.results : [d];
    if (!rows.length) return '<p class="text-gray-500">No links.</p>';
    const skipped = (d.not_read || []).length
        ? `<p class="text-sm text-gray-500 mt-3">Not links this can read: ${d.not_read.map((l) => escapeHtml(l)).join(', ')}</p>`
        : '';
    return `<div class="grid grid-cols-1 ${rows.length > 1 ? 'xl:grid-cols-2' : ''} gap-4">${rows.map(shareLinkCard).join('')}</div>${skipped}`;
}

// A linked account's profile fields (site_contacts.read_account) by what they are
const WEB_PROFILE_NAME = ['fullname', 'full_name', 'name', 'display_name', 'displayName', 'first_name', 'real_name'];
const WEB_PROFILE_ABOUT = ['description', 'bio', 'biography', 'about', 'about_me', 'summary', 'headline', 'tagline'];
const WEB_PROFILE_COUNTS =
    /^(followers|following|posts|friends|subscribers|likes|public_repos|repos|videos|reviews)(_count)?$/i;
const WEB_PROFILE_PICTURE = /(image|avatar|photo|picture|pic|banner|cover|icon|logo|thumbnail)/i;
const WEB_PROFILE_SHOWN = 6;

// The account's picture; else, or when it doesn't load, the site's icon (siteIconFailed: then
// Google's, then a globe)
function webAccountMark(a) {
    let host = '';
    try {
        host = new URL(a.url).hostname.replace(/^www\./, '');
    } catch {
        host = '';
    }
    const src = host ? `/api/oi/icon/${encodeURIComponent(host)}` : SITE_ICON_PLACEHOLDER;
    const icon = `<div class="${a.picture ? 'hidden' : 'flex'} w-12 h-12 rounded-full bg-gray-100 border border-gray-700 items-center justify-center" title="No profile picture">
        <img src="${escapeAttr(src)}" alt="" loading="lazy" class="w-6 h-6 object-contain" data-img-error="siteIconFailed"></div>`;
    const picture = a.picture
        ? `<img src="${escapeAttr(safeUrl(a.picture))}" alt="" referrerpolicy="no-referrer" data-image-view="" data-image-title="Profile picture" data-img-error="siteIconFailed" class="w-12 h-12 rounded-full object-cover border border-gray-700 cursor-zoom-in">`
        : '';
    return `<div class="shrink-0">${picture}${icon}</div>`;
}

const WEB_PROFILE_URL = /https?:\/\/[^\s"',[\]]+/g;

// The addresses in a field that holds only links (one, a list, or a list written out as
// text, the last one cut off by the profile's length limit); null for any other field
function webProfileLinks(value) {
    const text = String(value);
    const urls = text.match(WEB_PROFILE_URL);
    if (!urls || text.replace(WEB_PROFILE_URL, '').replace(/[\s"',[\]…]/g, '')) return null;
    return [...new Set(urls.filter((u) => !u.endsWith('…')))];
}

// A link as its site's icon (opens it) beside the address as a pivot chip
function webProfileLink(url) {
    let host = '';
    let label = url;
    try {
        const u = new URL(url);
        host = u.hostname.replace(/^www\./, '');
        label = `${host}${u.pathname}${u.search}`.replace(/\/$/, '');
    } catch {
        host = '';
    }
    if (label.length > 48) label = `${label.slice(0, 47)}…`;
    const fallback = `<i class="fas fa-link text-[10px] text-gray-500${host ? ' hidden' : ''}"></i>`;
    return `<span class="inline-flex items-center gap-1.5 min-w-0 max-w-full">
        <a href="${escapeAttr(safeUrl(url))}" target="_blank" rel="noopener noreferrer" title="Open ${escapeAttr(url)}" class="w-4 h-4 shrink-0 flex items-center justify-center">${host ? `<img src="/api/oi/icon/${encodeURIComponent(host)}" alt="" loading="lazy" class="w-3.5 h-3.5 rounded-sm" data-img-error="siteIconFailed">` : ''}${fallback}</a>${pivotChip('url', url, label)}</span>`;
}

function webProfileValue(key, value) {
    const text = String(value);
    const links = webProfileLinks(text);
    if (links?.length === 1) return webProfileLink(links[0]);
    return text.length > 160 ? pivotInText(text) : pivotField(key, text);
}

const webProfileLabel = (key) =>
    key
        .replace(/_/g, ' ')
        .replace(/([a-z])([A-Z])/g, '$1 $2')
        .toLowerCase();

// A site the website links to, as username search shows a found profile
function webAccountCard(a) {
    const p = a.profile || {};
    const pick = (keys) => keys.find((k) => p[k]);
    const nameKey = pick(
        WEB_PROFILE_NAME.filter(
            (k) =>
                String(p[k] || '')
                    .replace(/^@/, '')
                    .toLowerCase() !== String(a.name).toLowerCase()
        )
    );
    const aboutKey = pick(WEB_PROFILE_ABOUT);
    const name = nameKey ? String(p[nameKey]) : '';
    const counts = Object.keys(p).filter((k) => WEB_PROFILE_COUNTS.test(k) && Number.isFinite(Number(p[k])));
    const compact = new Intl.NumberFormat('en', { notation: 'compact' });
    const stats = counts
        .map(
            (k) =>
                `<span class="tag" title="${escapeAttr(`${Number(p[k]).toLocaleString()} ${k}`)}">${escapeHtml(compact.format(Number(p[k])))} ${escapeHtml(k.replace(/_count$/i, '').replace(/_/g, ' '))}</span>`
        )
        .join('');
    // what the card doesn't show already: the handle, the picture, the address of the profile
    let rest = Object.entries(p).filter(
        ([k, v]) =>
            k !== nameKey &&
            k !== aboutKey &&
            !counts.includes(k) &&
            !WEB_PROFILE_PICTURE.test(k) &&
            String(v).replace(/^@/, '').toLowerCase() !== String(a.name).toLowerCase() &&
            String(v).replace(/\/$/, '') !== String(a.url).replace(/\/$/, '')
    );
    const field = ([k, v]) =>
        `<div class="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2 text-xs"><div class="text-gray-500 truncate" title="${escapeAttr(k)}">${escapeHtml(webProfileLabel(k))}</div><div class="text-gray-200 break-words min-w-0">${webProfileValue(k, v)}</div></div>`;
    // fields with several links get a block of their own, after the others
    const linkLists = rest
        .map(([k, v]) => [k, webProfileLinks(v)])
        .filter(([, links]) => links?.length > 1)
        .map(([k, links]) => {
            const list = (shown) =>
                `<div class="flex flex-wrap gap-x-3 gap-y-1">${shown.map(webProfileLink).join('')}</div>`;
            return `<div class="text-xs space-y-1">
                <div class="text-gray-500">${escapeHtml(webProfileLabel(k))} <span class="text-gray-600">${links.length}</span></div>
                ${list(links.slice(0, WEB_PROFILE_SHOWN))}
                ${links.length > WEB_PROFILE_SHOWN ? `<details><summary class="cursor-pointer text-gray-500 hover:text-gray-300">${links.length - WEB_PROFILE_SHOWN} more</summary><div class="mt-1">${list(links.slice(WEB_PROFILE_SHOWN))}</div></details>` : ''}
            </div>`;
        })
        .join('');
    rest = rest.filter(([, v]) => !(webProfileLinks(v)?.length > 1));
    const fields = rest.length
        ? `<div class="space-y-1">${rest.slice(0, WEB_PROFILE_SHOWN).map(field).join('')}</div>${
              rest.length > WEB_PROFILE_SHOWN
                  ? `<details class="text-xs"><summary class="cursor-pointer text-gray-500 hover:text-gray-300">${rest.length - WEB_PROFILE_SHOWN} more field${rest.length - WEB_PROFILE_SHOWN === 1 ? '' : 's'}</summary><div class="space-y-1 mt-1">${rest.slice(WEB_PROFILE_SHOWN).map(field).join('')}</div></details>`
                  : ''
          }`
        : '';
    // identifiers read from the page that none of its fields shows
    const said = Object.values(p).join('\n').toLowerCase();
    const found = Object.entries(a.entities || {})
        .flatMap(([type, values]) => values.map((v) => [type, v]))
        .filter(([, v]) => !said.includes(String(v).toLowerCase()));
    const handle = a.type ? pivotChip(a.type, a.name, `@${a.name}`) : escapeHtml(a.name);
    return `
        <div class="bg-gray-950/60 border border-gray-800 rounded-lg p-3 min-w-0 space-y-2">
            <div class="flex items-start gap-3">
                ${webAccountMark(a)}
                <div class="min-w-0 flex-1">
                    <div class="flex items-center gap-2 text-xs text-gray-500">
                        <span class="uppercase tracking-wider truncate">${escapeHtml(a.site)}</span>
                        <a href="${escapeAttr(safeUrl(a.url))}" target="_blank" rel="noopener noreferrer" class="ml-auto text-gray-500 hover:text-purple-300" title="Open the profile"><i class="fas fa-up-right-from-square"></i></a>
                    </div>
                    ${name ? `<div class="font-semibold text-white break-words">${pivotText('name', name)}</div>` : ''}
                    <div class="mt-0.5">${handle}</div>
                </div>
            </div>
            ${(a.runs_site || []).length ? `<div class="text-xs ${a.sure ? 'text-emerald-300' : 'text-yellow-300/80'}">${a.sure ? 'Runs this site' : 'May run this site'}: ${a.runs_site.map((h) => escapeHtml(h)).join('; ')}${a.repo ? ` · ${webLink(`https://github.com/${a.repo}`, a.repo)}` : ''}</div>` : ''}
            ${aboutKey ? `<div class="text-sm text-gray-300 line-clamp-3 break-words">${pivotInText(String(p[aboutKey]))}</div>` : ''}
            ${stats ? `<div class="flex flex-wrap gap-1.5">${stats}</div>` : ''}
            ${fields}
            ${linkLists}
            ${found.length ? `<div class="flex flex-wrap items-center gap-1.5 text-xs"><span class="text-gray-500">Also on the page</span>${found.map(([type, v]) => pivotChip(type, v)).join('')}</div>` : ''}
            ${!a.profile ? '<div class="text-xs text-gray-600">The profile page said nothing more</div>' : ''}
        </div>`;
}

// What a site says about who runs it (site_contacts.lookup)
function renderWebsiteContacts(d) {
    if (!d || !d.site) {
        return (d?.problems || []).length
            ? `<p class="text-sm text-red-300">The site did not open: ${escapeHtml(d.problems.join('; '))}</p>`
            : renderValue(d);
    }
    const s = d.site;
    const page = (p) => (p ? `<span class="text-xs text-gray-500 ml-1">${escapeHtml(p)}</span>` : '');
    const emails = (s.emails || [])
        .map((e) => `<div class="py-0.5">${pivotChip('email', e.email)}${page(e.page)}</div>`)
        .join('');
    const phones = (s.phones || [])
        .map(
            (p) =>
                `<div class="py-0.5">${pivotText('phone', p.phone)}${p.whatsapp ? ' <span class="text-xs text-emerald-300">WhatsApp</span>' : ''}${page(p.page)}</div>`
        )
        .join('');
    const company = [
        webRow('Name', escapeHtml((s.company || []).join(', '))),
        ...Object.entries(s.company_ids || {}).map(([label, values]) => webRow(label, escapeHtml(values.join(', ')))),
        webRow('Address', (s.addresses || []).map((a) => escapeHtml(a)).join('<br>')),
    ].join('');
    const accounts = (d.accounts || []).map(webAccountCard).join('');
    const stripe = (d.stripe_accounts || [])
        .map(
            (a) => `
            <div class="bg-gray-950/60 border border-gray-800 rounded-lg p-3">
                <div class="font-semibold text-white">${escapeHtml(a.name || 'Stripe account')} <span class="text-xs font-normal text-gray-500">Stripe</span></div>
                ${webRow('Country', escapeHtml(a.country || ''))}${webRow('Currency', escapeHtml(a.currency || ''))}${webRow('Kind of business', escapeHtml(a.category || ''))}
                ${webRow('Account', pivotChip('site_id', a.account_id))}
                <p class="text-xs text-gray-500 mt-1">From the site's Stripe key. The support email and phone need a checkout link (Payment link).</p>
            </div>`
        )
        .join('');
    const payments = [
        stripe,
        (d.merchants || []).map(renderPaymentLink).join(''),
        webRow('Payment links', webChips('payment_link', s.payment_links)),
        webRow('PayPal', (s.paypal || []).map((u) => pivotChip('url', u)).join(' ')),
        webRow('Bitcoin', webChips('crypto_btc', s.crypto_btc)),
        webRow('Ethereum', webChips('crypto_eth', s.crypto_eth)),
    ].join('');
    const ids = (s.site_ids || []).filter((i) => !i.startsWith('acct_'));
    // On GitHub Pages: what its repo's files and DNS say (the owner is among the accounts)
    const gp = d.github_pages;
    const pages = gp
        ? [
              (gp.owners || []).length
                  ? ''
                  : '<p class="text-sm text-gray-400">No GitHub account found in its DNS, GitHub\'s repo search or the files it serves.</p>',
              ...(gp.clues || []).map((c) =>
                  webRow(c.label, `${c.type ? pivotText(c.type, c.value) : escapeHtml(c.value)}${page(c.file)}`)
              ),
              (gp.files || []).length
                  ? `<p class="text-xs text-gray-500 mt-2">Files of its repo it serves: ${escapeHtml(gp.files.join(', '))}</p>`
                  : '',
          ].join('')
        : '';
    return `
        <div class="space-y-4">
            <section class="bg-gray-900 rounded-lg p-5 border border-gray-800 flex gap-4 items-start min-w-0">
                ${s.image ? `<img src="${escapeAttr(safeUrl(s.image))}" alt="" referrerpolicy="no-referrer" data-img-error="hideImage" class="w-28 h-16 rounded-lg object-cover border border-gray-700 shrink-0">` : ''}
                <div class="min-w-0 space-y-1">
                    <div class="text-lg font-bold text-white break-words">${escapeHtml(s.name || d.host)}</div>
                    <div class="text-sm">${pivotText('domain', d.host)}${d.host !== d.domain ? ` <span class="text-xs text-gray-500">(asked for ${escapeHtml(d.domain)})</span>` : ''}</div>
                    ${s.title && s.title !== s.name ? `<div class="text-sm text-gray-300">${escapeHtml(s.title)}</div>` : ''}
                    ${s.description ? `<div class="text-xs text-gray-400">${escapeHtml(s.description)}</div>` : ''}
                    ${(s.platforms || []).length ? `<div class="flex flex-wrap gap-1.5 pt-1">${s.platforms.map((p) => `<span class="px-2 py-0.5 rounded bg-gray-800 text-xs text-gray-300">${escapeHtml(p)}</span>`).join('')}</div>` : ''}
                </div>
            </section>
            <div class="grid md:grid-cols-2 gap-4">
                ${webSection('fa-address-book', 'Contacts', emails + phones, 'the page each is on')}
                ${webSection('fa-building', 'Company', company)}
            </div>
            ${webSection('fa-code-branch', 'GitHub Pages', pages, (gp?.owners || []).length ? 'owner in Accounts' : '')}
            ${webSection('fa-users', (gp?.owners || []).length ? 'Accounts' : 'Accounts it links to', accounts ? `<div class="grid md:grid-cols-2 gap-3">${accounts}</div>` : '', `${(d.accounts || []).length}`)}
            ${webSection('fa-credit-card', 'Payments', payments)}
            ${webSection('fa-fingerprint', 'Owner IDs', ids.length ? `<div class="flex flex-wrap gap-1.5">${webChips('site_id', ids)}</div><p class="text-xs text-gray-500 mt-2">Other sites with the same ID are very likely the same owner's.</p>` : '')}
            <p class="text-xs text-gray-500">Read ${escapeHtml((d.pages || []).length)} pages: ${escapeHtml((d.pages || []).join(', '))}</p>
            ${(d.problems || []).length ? `<details class="text-xs text-yellow-300/80"><summary class="cursor-pointer">${escapeHtml(d.problems.length)} could not be read</summary>${d.problems.map((p) => `<div>${escapeHtml(p)}</div>`).join('')}</details>` : ''}
        </div>`;
}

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

function renderWhoisAnalysis(domains) {
    const rows = Object.entries(domains).map(([domain, w]) => ({
        domain,
        registrant: w && w.registrant,
        email: w && w.email,
        registrar: w && w.registrar,
        created: w && w.creation_date ? String(w.creation_date).slice(0, 10) : null,
        error: w && w.error,
    }));
    const groupsBy = (key) => {
        const map = {};
        rows.forEach((r) => {
            if (r[key]) (map[r[key]] = map[r[key]] || []).push(r.domain);
        });
        return Object.entries(map)
            .filter(([, list]) => list.length > 1)
            .sort((a, b) => b[1].length - a[1].length);
    };
    const groupHtml = [
        ['registrant', 'Same registrant'],
        ['email', 'Same email'],
        ['registrar', 'Same registrar'],
    ]
        .map(([key, label]) => {
            const groups = groupsBy(key);
            if (!groups.length) return '';
            return `
            <div>
                <h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">${label}</h5>
                <div class="space-y-1.5">${groups
                    .slice(0, 20)
                    .map(
                        ([value, list]) => `
                    <details class="bg-gray-900 rounded-lg px-3 py-2 border border-gray-800">
                        <summary class="text-sm cursor-pointer"><span class="text-gray-200">${escapeHtml(value)}</span> <span class="text-xs text-gray-500">· ${list.length} domains</span></summary>
                        <div class="mt-2">${chips(list)}</div>
                    </details>`
                    )
                    .join('')}</div>
            </div>`;
        })
        .join('');
    return `
        <div class="space-y-5">
            <div class="grid grid-cols-2 md:grid-cols-3 gap-3">
                ${stat('Domains analyzed', rows.length)}
                ${stat('With WHOIS data', rows.filter((r) => !r.error).length, 'text-emerald-400')}
                ${stat('Errors', rows.filter((r) => r.error).length, 'text-yellow-400')}
            </div>
            ${groupHtml ? `<div class="grid grid-cols-1 lg:grid-cols-3 gap-4">${groupHtml}</div>` : '<p class="text-sm text-gray-400">No shared registrant, email or registrar between these domains.</p>'}
            ${renderTable(rows, ['domain', 'registrant', 'email', 'registrar', 'created', 'error'], 500)}
        </div>`;
}

function renderFingerprints(data) {
    const sites = Object.values((data && data.domains) || {}).filter(Boolean);
    if (!sites.length) return '<p class="text-sm text-gray-400">No website answered.</p>';
    const ids = (f) =>
        Object.values(f.trackers || {})
            .flat()
            .join(', ');
    const tags = [
        ...new Set(sites.flatMap((f) => Object.values(f.trackers || {}).flat()).filter((id) => builtwithTagUrl(id))),
    ];
    return `<div class="space-y-2">
        <span class="text-sm font-semibold text-gray-300">${sites.length} website${sites.length === 1 ? '' : 's'} answered${(data.no_response || []).length ? ` · ${data.no_response.length} didn't` : ''}</span>
        ${renderTable(
            sites.map((f) => ({
                domain: f.domain,
                status: f.status,
                title: f.title,
                ips: (f.ips || []).join(', '),
                tech: (f.tech || []).join(', '),
                ids: ids(f),
            })),
            ['domain', 'status', 'title', 'ips', 'tech', 'ids']
        )}
        ${tags.length ? `<div class="text-xs text-gray-400 flex flex-wrap items-center gap-x-3 gap-y-1">Tags: ${tags.map(trackerTag).join('')}</div>` : ''}
    </div>`;
}

function renderWhoisHistory(data) {
    const records = (data && data.records) || [];
    if (!records.length) return renderValue(data);
    const contacts = ((data.analysis || {}).contacts || []).filter((c) => !c.privacy);
    const nsHtml = nsLookupSuggestion(
        records.map((r) => {
            const date = String(
                (r.audit && r.audit.updatedDate) || r.updatedDateISO8601 || r.createdDateISO8601 || ''
            ).slice(0, 10);
            return { servers: r.nameServers || [], first_seen: date, last_seen: date };
        }),
        { compact: true }
    );
    return `
        <div class="space-y-3">
            <span class="text-sm font-semibold text-gray-300">${records.length} historical record${records.length === 1 ? '' : 's'}</span>
            ${
                contacts.length
                    ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Real contacts ever listed</h5>
                <div class="space-y-1.5">${contacts
                    .map(
                        (c) => `<div class="flex items-center gap-2 flex-wrap text-sm">
                    <span class="text-gray-200">${escapeHtml([c.name, c.organization].filter(Boolean).join(' · ') || 'Unnamed')}</span>
                    ${c.email ? pivotChip('email', c.email) : ''}${c.telephone ? pivotChip('phone', c.telephone) : ''}
                    <span class="text-xs text-gray-500">${escapeHtml((c.roles || []).join(', '))} · ${escapeHtml(c.first_seen || '?')} → ${escapeHtml(c.last_seen || '?')}</span>
                </div>`
                    )
                    .join('')}</div></div>`
                    : ''
            }
            ${nsHtml ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Same name servers</h5><div class="bg-gray-900 rounded-lg border border-gray-800">${nsHtml}</div></div>` : ''}
            ${renderTable(
                records.map((r) => ({
                    updated: (r.updatedDateISO8601 || r.audit?.updatedDate || '').slice(0, 10),
                    created: (r.createdDateISO8601 || '').slice(0, 10),
                    expires: (r.expiresDateISO8601 || '').slice(0, 10),
                    registrar: r.registrarName,
                    registrant: r.registrantContact && (r.registrantContact.name || r.registrantContact.organization),
                    email: r.registrantContact && r.registrantContact.email,
                    name_servers: (r.nameServers || []).join(', '),
                }))
            )}
        </div>`;
}

function renderWhoisRecord(data) {
    if (!data || typeof data !== 'object') return renderValue(data);
    const { domain_raw_text, ip_raw_text, ...fields } = data;
    return `${renderValue(fields)}${domain_raw_text ? `<details class="mt-3"><summary class="text-xs text-gray-500 cursor-pointer">Raw WHOIS</summary><pre class="mt-2 bg-gray-950 rounded-lg p-3 text-xs text-gray-400 whitespace-pre-wrap break-all max-h-80 overflow-y-auto">${escapeHtml(domain_raw_text)}</pre></details>` : ''}`;
}

function renderDnsRecon(data) {
    if (!data || typeof data !== 'object') return renderValue(data);
    const summary = data.summary || {};
    const subdomains = (data.subdomains || []).map((s) => (typeof s === 'string' ? { name: s } : s));
    const records = Object.entries(data.dns_records || {}).filter(([, v]) => v && v.length);
    const intel = data.intel || {};
    const whois = data.whois_info || {};
    const emails = [
        ...new Set(
            [
                ...(intel.emails || []),
                ...(intel.cert_emails || []),
                ...((intel.dmarc || {}).report_emails || []),
                ...[].concat(whois.emails || []),
            ].map((e) => String(e).toLowerCase())
        ),
    ];
    const networks = {};
    (data.hosting || []).forEach((h) => {
        const key = h.as_name || 'Unknown network';
        (networks[key] = networks[key] || []).push(h.ip);
    });
    const field = (label, value) =>
        value
            ? `<div><div class="text-xs text-gray-500">${escapeHtml(label)}</div><div class="text-sm text-gray-200">${escapeHtml(value)}</div></div>`
            : '';
    return `
        <div class="space-y-5">
            <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
                ${stat('Domain', data.domain || data.target_domain)}
                ${stat('Names found', summary.total_subdomains ?? subdomains.length, 'text-purple-400')}
                ${stat('Resolve now', summary.resolving_subdomains ?? '—', 'text-blue-400')}
                ${stat('Respond over HTTP', summary.alive_subdomains ?? subdomains.filter((s) => s.is_alive).length, 'text-emerald-400')}
            </div>
            ${
                data.intel
                    ? `<div class="grid grid-cols-2 md:grid-cols-4 gap-3">
                ${field('Mail provider', (intel.mail_providers || []).join(', '))}
                ${field('DNS provider', (intel.dns_providers || []).join(', '))}
                ${field('Sends email through', ((intel.spf || {}).services || []).join(', '))}
                ${field('First certificate', intel.first_certificate)}
                ${
                    (intel.tracking_ids || []).length
                        ? `<div class="col-span-2 md:col-span-4"><div class="text-xs text-gray-500">Tracking IDs</div><div class="text-sm flex flex-wrap gap-x-3 gap-y-1">${intel.tracking_ids
                              .map(
                                  (t) =>
                                      `<span title="${escapeAttr(`${t.label} · ${t.names.join(', ')}`)}">${trackerTag(t.id)}</span>`
                              )
                              .join('')}</div></div>`
                        : ''
                }
                ${field('Registrar', whois.registrar)}
                ${field('Registered', (whois.creation_date || '').slice(0, 10))}
                ${field('Registrant', [whois.registrant, whois.org, whois.country].filter(Boolean).join(' · '))}
            </div>`
                    : ''
            }
            ${emails.length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Email addresses</h5><div class="flex flex-wrap gap-1.5">${emails.map((e) => pivotChip('email', e)).join('')}</div></div>` : ''}
            ${(() => {
                const sets = [
                    { servers: (data.dns_records || {}).NS || [], label: 'current' },
                    ...(((data.dns_history || {}).securitytrails || {}).NS || []).map((r) => ({
                        servers: r.values || [],
                        first_seen: r.first_seen,
                        last_seen: r.last_seen || 'now',
                    })),
                ];
                const html = nsLookupSuggestion(sets, { compact: true });
                return html
                    ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Same name servers</h5><div class="bg-gray-900 rounded-lg border border-gray-800">${html}</div></div>`
                    : '';
            })()}
            ${(intel.verifications || []).length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Verification tokens</h5>${renderTable(intel.verifications, ['service', 'token'])}</div>` : ''}
            ${
                Object.keys(networks).length
                    ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Hosting</h5><div class="space-y-2">${Object.entries(
                          networks
                      )
                          .map(
                              ([name, ips]) => `
                <div class="bg-gray-900 rounded-lg p-3 border border-gray-800"><div class="text-sm text-gray-200 mb-2">${escapeHtml(name)}</div><div class="flex flex-wrap gap-1.5">${ips.map((ip) => pivotChip('ip', ip)).join('')}</div></div>`
                          )
                          .join('')}</div></div>`
                    : ''
            }
            ${
                subdomains.length
                    ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Subdomains</h5>${renderTable(
                          subdomains.map((s) => ({
                              name: s.name,
                              resolves: s.resolves,
                              ips: (s.ips || []).join(', '),
                              status_code: s.status_code,
                              title: s.title,
                              first_cert: s.first_cert,
                          })),
                          ['name', 'resolves', 'ips', 'status_code', 'title', 'first_cert']
                      )}</div>`
                    : ''
            }
            ${
                records.length
                    ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">DNS records</h5><div class="grid grid-cols-1 md:grid-cols-2 gap-3">${records
                          .map(
                              ([type, list]) => `
                <div class="bg-gray-900 rounded-lg p-3 border border-gray-800"><div class="text-xs font-bold text-blue-400 mb-2">${escapeHtml(type)}</div>${chips(list.map(String))}</div>`
                          )
                          .join('')}</div></div>`
                    : ''
            }
            ${!data.intel && whois && Object.keys(whois).length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">WHOIS</h5>${renderValue(whois)}</div>` : ''}
            ${data.port_scan_results && data.port_scan_results.length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Open ports</h5>${renderTable(data.port_scan_results)}</div>` : ''}
        </div>`;
}

// An email provider's icon (the favicon of the address's domain), named in its tooltip: through
// the toolkit's own icon cache (icon.horse, crisp and de-whited), then Google's, then a globe
function mailboxIcon(provider, email, size = 'w-4 h-4') {
    const domain = String(email || '').split('@')[1] || '';
    const name = escapeHtml(provider || domain);
    const src = domain ? `/api/oi/icon/${encodeURIComponent(domain)}` : SITE_ICON_PLACEHOLDER;
    return `<img src="${escapeAttr(src)}" alt="" title="${name}" loading="lazy"
        class="${size} shrink-0 rounded-sm object-contain" data-img-error="siteIconFailed">`;
}
window.mailboxIcon = mailboxIcon;

// ----------------- Email accounts -----------------
// The sites an email address is registered on (services/email_accounts.py), also the page's
// own view (static/js/services/email_accounts.js); a phone number's too (data.phone,
// services/phone_accounts.py). opts.running: answers still coming;
// opts.retry: a button to ask again the sites that couldn't tell.

function emailAccountValue(label, value) {
    if (typeof value === 'boolean') return value ? 'yes' : 'no';
    if (label === 'Name') return pivotText('name', String(value));
    if (label === 'Username') return pivotText('username', String(value));
    if (label === 'Gaia ID') return pivotText('gaia_id', String(value));
    if (label === 'Verified accounts')
        return (Array.isArray(value) ? value : [])
            .map((a) => `<div>${escapeHtml(a.service || '')} ${webLink(a.url)}</div>`)
            .join('');
    if (Array.isArray(value) && value.every((v) => typeof v !== 'object'))
        return value.map((v) => pivotInText(String(v))).join(', ');
    return pivotInText(typeof value === 'object' ? JSON.stringify(value) : String(value));
}

// Profile fields shown at the top of a card, not in its facts
const EMAIL_ACCOUNT_HEAD = new Set(['Picture', 'Name', 'Username', 'Display name', 'Signs in with']);
const EMAIL_ACCOUNT_CATEGORIES = {
    social: 'Social',
    dating: 'Dating',
    adult: 'Adult',
    tech: 'Tech and developers',
    communication: 'Messaging and calls',
    work: 'Work',
    finance: 'Money',
    shopping: 'Shopping',
    food: 'Food and delivery',
    music: 'Music',
    entertainment: 'Entertainment',
    gaming: 'Gaming',
    learning: 'Learning',
    osint: 'OSINT and security',
    underground: 'Hacking and fraud forums',
    news: 'News',
    sport: 'Sport',
    health: 'Health',
    travel: 'Travel',
    email: 'Email',
    other: 'Other',
};

const emailAccountRich = (a) => {
    const d = a.details || {};
    return Boolean(d.Picture || d.Name || d.Username || d['Display name']);
};

function emailAccountCard(a) {
    const details = a.details || {};
    const open = a.url && safeUrl(a.url);
    const picture = details.Picture && safeUrl(details.Picture);
    const name = details.Name || details['Display name'];
    const username = details.Username;
    const methods = details['Signs in with'];
    const methodTags = (Array.isArray(methods) ? methods : methods ? [methods] : [])
        .map((m) => `<span class="tag">${escapeHtml(String(m).toLowerCase().replace(/_/g, ' '))}</span>`)
        .join(' ');
    const facts = Object.entries(details).filter(([label]) => !EMAIL_ACCOUNT_HEAD.has(label));
    // the account's own picture, with the site's icon on its corner; else the site's icon
    const avatar = picture
        ? `<div class="relative shrink-0" data-fallback-wrap>
            <button type="button" class="username-avatar-preview-btn" data-image-view="${escapeAttr(picture)}" data-image-title="${escapeAttr(a.name)}" data-image-note="Profile picture" title="Preview profile picture">
                <img src="${escapeAttr(picture)}" alt="" loading="lazy" referrerpolicy="no-referrer" data-img-error="imageLoadFailed" data-fallback-site="${escapeAttr(a.site || '')}" data-placeholder-size="w-11 h-11 rounded-full shrink-0" class="w-11 h-11 rounded-full object-cover bg-gray-800">
            </button>
            <span class="absolute -bottom-1 -right-1 pointer-events-none">${mailboxIcon(a.name, `x@${a.site}`, 'w-5 h-5')}</span>
        </div>`
        : mailboxIcon(a.name, `x@${a.site}`, 'w-9 h-9');
    const title = name ? emailAccountValue('Name', name) : escapeHtml(a.name);
    const subtitle = [
        username ? `@${emailAccountValue('Username', username)}` : '',
        name ? escapeHtml(a.name) : escapeHtml(a.site),
    ]
        .filter(Boolean)
        .join(' <span class="text-gray-600">·</span> ');
    return `<div class="card !p-4 min-w-0">
        <div class="flex items-center gap-3">
            ${avatar}
            <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2 min-w-0">
                    <span class="font-semibold text-white truncate">${title}</span>
                    ${open ? `<a href="${escapeAttr(open)}" target="_blank" rel="noopener noreferrer" class="text-gray-500 hover:text-white shrink-0" title="${escapeAttr(a.url)}"><i class="fas fa-arrow-up-right-from-square text-[10px]"></i></a>` : ''}
                </div>
                <div class="text-xs text-gray-500 truncate">${subtitle}</div>
            </div>
            <i class="fas ${a.method === 'signup' ? 'fa-user-plus' : 'fa-right-to-bracket'} text-gray-600 text-xs shrink-0" title="${a.method === 'signup' ? 'Asked as the sign-up page does' : 'Asked as the sign-in page does'}"></i>
        </div>
        ${methodTags ? `<div class="flex flex-wrap gap-1 mt-3">${methodTags}</div>` : ''}
        ${
            facts.length
                ? `<dl class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 mt-3 text-xs">${facts
                      .map(
                          ([label, value]) =>
                              `<dt class="text-gray-500">${escapeHtml(label)}</dt><dd class="text-gray-200 break-words min-w-0">${emailAccountValue(label, value)}</dd>`
                      )
                      .join('')}</dl>`
                : ''
        }
    </div>`;
}

// What the accounts say about the person, on top as in username search (oiSummaryHtml): names,
// usernames, pictures, places, and the hints sites give of a phone or another address. Phone
// hints that can only be one number are put together (lib/hints.js).
const ACCOUNT_PHONES = ['Phone', 'Phones', 'Phone (masked)', 'Phone hint'];
const ACCOUNT_EMAILS = [
    'Email',
    'Other emails',
    'Other addresses',
    'Sign-in addresses',
    'Sign-in name',
    'Email (masked)',
    'Email hint',
];

function accountsOverview(data) {
    const cards = [];
    const phones = [];
    const emailHints = [];
    const rows = { nameHints: [], work: [], person: [], money: [], addresses: [], links: [] };
    (data.accounts || []).forEach((a) => {
        const d = a.details || {};
        const values = (...labels) =>
            labels
                .flatMap((label) => d[label] ?? [])
                .filter((v) => ['string', 'number'].includes(typeof v) && String(v).trim())
                .map((v) => String(v).trim());
        const add = (row, list) => list.forEach((value) => row.push({ module: a.name, value }));
        const also = (fields) => cards.push({ module: a.name, ...fields });
        const place = values('Location', 'Place')[0] || values('City', 'State', 'Country').join(', ');
        also({
            picture: values('Picture')[0],
            location: place,
            created: values('Joined')[0],
            last_seen: values('Last seen', 'Last sign-in', 'Last used')[0],
        });
        const names = [
            ...values('Name', 'Display name', 'Other names', 'Names on commits'),
            values('First name', 'Last name').join(' '),
        ];
        // once per site, however many of its fields say it
        const once = (list) => [...new Map(list.filter(Boolean).map((v) => [v.toLowerCase(), v])).values()];
        once(names)
            .filter((name) => !name.includes('@'))
            .forEach((name) => also({ name }));
        once(values('Username', 'Other usernames'))
            .filter((username) => !username.includes('@'))
            .forEach((username) => also({ username }));
        once(values(...ACCOUNT_EMAILS))
            .filter((email) => email.includes('@') && !(data.email && hintFitsEmail(email, data.email)))
            .forEach((email) => (/[*•●…]/.test(email) ? add(emailHints, [email]) : also({ email })));
        [...values(...ACCOUNT_PHONES), ...values('Phone ends in').map((end) => `*${end}`)]
            .filter((phone) => !phone.includes('@') && !(data.phone && hintFitsPhone(phone, data.phone)))
            .forEach((text) => phones.push({ text, source: a.name }));
        add(rows.nameHints, values('Name (masked)'));
        add(rows.work, values('Company', 'Organisation', 'Works at', 'Job', 'Occupation'));
        ['Birthday', 'Age', 'Gender', 'Pronouns'].forEach((label) =>
            add(
                rows.person,
                values(label).map((v) => `${label}: ${v}`)
            )
        );
        add(rows.money, values('Default payment', 'Saved cards', 'Card numbers (masked)'));
        add(rows.addresses, values('Address cities (masked)', 'Address states'));
        (Array.isArray(d['Verified accounts']) ? d['Verified accounts'] : []).forEach(
            (v) => v?.url && rows.links.push({ module: a.name, value: v.url, service: v.service })
        );
    });
    const tags = (icon, label, list) =>
        oiSummaryRow(
            icon,
            label,
            oiTally(list, (e) => e.value),
            oiTag
        );
    return oiSummaryHtml(cards, {
        timeline: false,
        phones: oiSummaryRow('phone', 'Phones', mergePhoneHints(phones), phoneHintHtml, 5),
        more: [
            tags('user', 'Name hints', rows.nameHints),
            tags('envelope', 'Email hints', emailHints),
            tags('briefcase', 'Work', rows.work),
            tags('id-card', 'Person', rows.person),
            tags('location-dot', 'Address hints', rows.addresses),
            tags('credit-card', 'Payment', rows.money),
            oiSummaryRow(
                'link',
                'Linked',
                oiTally(rows.links, (e) => e.value),
                (e) => `<span class="text-sm min-w-0 break-all">${webLink(e.value)}</span>`
            ),
        ].join(''),
    });
}

// One number: what is known of it, how much, and which site showed which part
function phoneHintHtml(number) {
    const from = number.parts
        .map((p) => `${number.parts.length > 1 ? `${p.text} ` : ''}${p.sources.join(', ')}`.trim())
        .join(' · ');
    return `<div class="w-full min-w-0 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
        ${number.full ? pivotText('phone', number.text) : `<span class="font-mono text-gray-100">${escapeHtml(number.text)}</span>`}
        ${number.length && !number.full ? `<span class="text-xs text-gray-400">${number.known} of ${number.length} digits</span>` : ''}
        ${number.parts.length > 1 ? `<span class="tag" title="These agree on every digit they both show">merged from ${number.parts.length} hints</span>` : ''}
        <span class="text-xs text-gray-500 min-w-0 truncate" title="${escapeAttr(from)}">${escapeHtml(from)}</span>
    </div>`;
}

// The accounts flat or by category, as on the username search page. The choice is remembered;
// `category` shows only that one (its pill was pressed).
const ACCOUNTS_VIEW_KEY = 'accounts_view';

function accountsView() {
    try {
        return localStorage.getItem(ACCOUNTS_VIEW_KEY) === 'grouped' ? 'grouped' : 'flat';
    } catch {
        return 'flat';
    }
}

// entries: [{index, id, category, html}] in the order they are shown
function accountsLayout(entries, view, category = '') {
    const cards = (list) =>
        list
            .map(
                (e) =>
                    `<div data-masonry-item data-account-id="${escapeAttr(e.id)}" data-account-index="${e.index}" data-account-category="${escapeAttr(e.category)}">${e.html}</div>`
            )
            .join('');
    if (view !== 'grouped') return `<div class="username-masonry" data-masonry-pack>${cards(entries)}</div>`;
    const present = Object.keys(EMAIL_ACCOUNT_CATEGORIES).filter((key) => entries.some((e) => e.category === key));
    return `<div class="username-grouped">${present
        .map((key) => {
            const list = entries.filter((e) => e.category === key);
            return `<section data-account-section="${escapeAttr(key)}" class="username-category-section${category && category !== key ? ' hidden' : ''}">
                <div class="username-category-heading"><h2 class="!normal-case">${escapeHtml(EMAIL_ACCOUNT_CATEGORIES[key])}</h2><span>${list.length}</span></div>
                <div class="username-category-results" data-masonry-pack>${cards(list)}</div>
            </section>`;
        })
        .join('')}</div>`;
}

function accountsControls(entries, view, category) {
    const button = (key, icon, label) =>
        `<button type="button" class="${view === key ? 'active' : ''}" aria-pressed="${view === key}" data-click="accountsShow" data-args="${clickArgs(key, '')}"><i class="fas ${icon}"></i><span>${label}</span></button>`;
    const present = Object.keys(EMAIL_ACCOUNT_CATEGORIES).filter((key) => entries.some((e) => e.category === key));
    return `<div class="flex flex-wrap items-start justify-between gap-3 mb-4">
        <div class="flex flex-wrap gap-2 min-w-0 flex-1">${present
            .map((key) => {
                const on = view === 'grouped' && category === key;
                return `<button type="button" class="username-category-pill${on ? ' !border-purple-500' : ''}" aria-pressed="${on}" data-click="accountsShow" data-args="${clickArgs('grouped', on ? '' : key)}">
                    <span>${escapeHtml(EMAIL_ACCOUNT_CATEGORIES[key])}</span><strong>${entries.filter((e) => e.category === key).length}</strong></button>`;
            })
            .join('')}</div>
        <div class="username-segmented shrink-0" role="group" aria-label="Result layout">${button('flat', 'fa-border-all', 'Flat')}${button('grouped', 'fa-layer-group', 'Grouped')}</div>
    </div>`;
}

function accountsBody(entries, view, category) {
    return (
        `<div data-accounts-controls>${accountsControls(entries, view, category)}</div>` +
        accountsLayout(entries, view, category)
    );
}

// Another layout for the accounts on screen: the same cards, put elsewhere
function accountsShow(view, category) {
    const root = this.closest('[data-accounts]');
    if (!root) return;
    if (!category) {
        try {
            localStorage.setItem(ACCOUNTS_VIEW_KEY, view);
        } catch {
            // Storage blocked: only this view changes
        }
    }
    root.dataset.view = view;
    root.dataset.category = category;
    const entries = [...root.querySelectorAll('[data-account-index]')]
        .map((el) => ({
            index: Number(el.dataset.accountIndex),
            id: el.dataset.accountId,
            category: el.dataset.accountCategory,
            html: el.innerHTML,
        }))
        .sort((a, b) => a.index - b.index);
    replaceKeepingImages(root, accountsBody(entries, view, category));
    masonryPackAll(root);
}

// Sites as a wall of icons, each named on hover (the ones that said no)
function emailAccountIcons(entries) {
    return `<div class="flex flex-wrap gap-1.5">${entries
        .map(
            (e) =>
                `<span class="inline-flex" title="${escapeAttr(`${e.name || e.id} (${e.site || ''})${e.reason ? ` - ${e.reason}` : ''}`)}">${mailboxIcon(e.name, `x@${e.site}`, 'w-6 h-6')}</span>`
        )
        .join('')}</div>`;
}

// The breaches the address is in (services/email_breaches.py: XposedOrNot, LeakCheck)
const EMAIL_BREACH_SHOWN = 25;
const EMAIL_BREACH_RISK = { critical: 'text-red-300', high: 'text-red-300', medium: 'text-amber-300' };

function emailBreachRow(b) {
    const exposed = (b.data || [])
        .map((d) => `<span class="tag${/password/i.test(d) ? ' !text-red-300' : ''}">${escapeHtml(d)}</span>`)
        .join(' ');
    return `<div class="py-2 flex gap-3 min-w-0">
        <div class="w-5 shrink-0 pt-0.5">${b.domain ? mailboxIcon(b.name, `x@${b.domain}`, 'w-5 h-5') : '<i class="fas fa-database text-gray-600"></i>'}</div>
        <div class="min-w-0 flex-1 space-y-1">
            <div class="flex flex-wrap items-baseline gap-x-2">
                <span class="text-gray-100 font-medium">${escapeHtml(b.name)}</span>
                ${b.domain ? pivotText('domain', b.domain) : ''}
                <span class="text-xs text-gray-500">${escapeHtml(b.date || '')}${b.records ? ` · ${Number(b.records).toLocaleString()} records` : ''}${b.passwords ? ` · passwords ${escapeHtml(b.passwords)}` : ''}</span>
            </div>
            ${exposed ? `<div class="flex flex-wrap gap-1">${exposed}</div>` : ''}
            ${b.about ? `<p class="text-xs text-gray-500 line-clamp-2" title="${escapeAttr(b.about)}">${escapeHtml(b.about)}</p>` : ''}
        </div>
    </div>`;
}

function emailBreaches(found, pending) {
    if (!found) return pending ? '<p class="text-sm text-gray-500">Looking up breaches…</p>' : '';
    const list = found.breaches || [];
    const problems = (found.problems || [])
        .map(
            (p) =>
                `<p class="text-xs text-amber-300">${escapeHtml(p.source)} couldn't be checked: ${escapeHtml(p.reason)}</p>`
        )
        .join('');
    const risk = found.risk?.label
        ? `<span class="${EMAIL_BREACH_RISK[String(found.risk.label).toLowerCase()] || 'text-gray-300'}">risk ${escapeHtml(found.risk.label)}${found.risk.score != null ? ` (${escapeHtml(found.risk.score)})` : ''}</span>`
        : '';
    const passwords = found.passwords
        ? `<span class="text-gray-400">passwords: ${Object.entries(found.passwords)
              .map(([k, n]) => `${escapeHtml(n)} ${escapeHtml(k)}`)
              .join(', ')}</span>`
        : '';
    const fields = (found.fields || []).length
        ? `<div class="flex flex-wrap items-center gap-1 text-xs"><span class="text-gray-500 mr-1">Leaked across them:</span>${found.fields
              .map(
                  (f) =>
                      `<span class="tag${/password|ssn|dob/i.test(f) ? ' !text-red-300' : ''}">${escapeHtml(String(f).replace(/_/g, ' '))}</span>`
              )
              .join(' ')}</div>`
        : '';
    const more = found.more
        ? `<p class="text-xs text-gray-500">and ${escapeHtml(found.more)} older ones not kept</p>`
        : '';
    const rows = (items) => `<div class="divide-y divide-gray-800">${items.map(emailBreachRow).join('')}</div>`;
    return `<section class="space-y-2">
        <h3 class="text-xs uppercase tracking-wide text-gray-500">Breaches <span class="text-gray-600">${list.length}</span></h3>
        ${
            list.length
                ? `<div class="card !p-4 space-y-3">
            <div class="flex flex-wrap gap-x-4 gap-y-1 text-sm">${risk}${passwords}${found.pastes ? `<span class="text-gray-400">${escapeHtml(found.pastes)} pastes</span>` : ''}<span class="text-gray-600 ml-auto text-xs">from ${escapeHtml((found.checked || []).join(', '))}</span></div>
            ${fields}
            ${rows(list.slice(0, EMAIL_BREACH_SHOWN))}
            ${list.length > EMAIL_BREACH_SHOWN ? `<details><summary class="cursor-pointer w-fit text-sm text-gray-400 hover:text-gray-200">${list.length - EMAIL_BREACH_SHOWN} more</summary>${rows(list.slice(EMAIL_BREACH_SHOWN))}</details>` : ''}
            ${more}
        </div>`
                : (found.checked || []).length
                  ? `<p class="text-sm text-gray-500">In none of the breaches ${escapeHtml(found.checked.join(' and '))} know of.</p>`
                  : ''
        }
        ${problems}
    </section>`;
}

function renderEmailAccounts(data, opts = {}) {
    if (!data || typeof data !== 'object' || !Array.isArray(data.accounts)) return renderValue(data);
    const checks = data.checks || {};
    const failed = checks.error || [];
    const missing = checks.not_registered || [];
    const skipped = checks.skipped || [];
    const stats = data.stats || {};
    const answered = data.accounts.length + failed.length + missing.length + skipped.length;
    const total = opts.total || stats.sites || answered;
    const progress =
        opts.running && total
            ? `<div class="h-1 bg-gray-800 rounded-full overflow-hidden"><div class="h-full bg-purple-500 transition-all" style="width:${Math.min(100, Math.round((answered / total) * 100))}%"></div></div>`
            : '';
    // The ones with a profile first; while answers come in, in the order they came
    const found = opts.running
        ? data.accounts
        : [...data.accounts].sort(
              (a, b) => emailAccountRich(b) - emailAccountRich(a) || String(a.name).localeCompare(String(b.name))
          );
    const entries = found.map((a, index) => ({
        index,
        id: a.id || a.site,
        category: EMAIL_ACCOUNT_CATEGORIES[a.category] ? a.category : 'other',
        html: emailAccountCard(a),
    }));
    const view = opts.view || accountsView();
    const category = entries.some((e) => e.category === opts.category) ? opts.category : '';
    const stat = (label, value, title = '') =>
        `<div class="username-stat"><span title="${escapeAttr(title)}">${label}</span><strong>${value}</strong></div>`;
    // Named parts: the page redraws only the ones that changed (updateAccountParts)
    const part = (name, html) => (html.trim() ? `<div data-part="${name}">${html}</div>` : '');
    return `<div class="space-y-5">
        ${part(
            'counts',
            `<div>
            <div class="flex flex-wrap items-center gap-x-5 gap-y-1 text-sm mb-3">
                <span class="font-mono text-white">${data.email ? pivotText('email', data.email) : data.phone ? pivotText('phone', data.phone) : ''}</span>
                <span class="text-gray-500 ml-auto">${opts.running ? `asked ${answered} of ${total}` : stats.duration != null ? `${escapeHtml(stats.duration)}s` : ''}</span>
            </div>
            <div class="username-status-row">
                ${stat('Registered', data.accounts.length)}
                ${stat('With profile data', data.accounts.filter(emailAccountRich).length)}
                ${stat("Couldn't tell", failed.length, "Sites that blocked the request, limited it or didn't answer")}
                ${stat('Not registered', missing.length)}
            </div>
            ${progress}
        </div>`
        )}
        ${part('overview', accountsOverview(data))}
        ${part(
            'accounts',
            `${
                entries.length
                    ? `<div data-accounts data-view="${escapeAttr(view)}" data-category="${escapeAttr(category)}">${accountsBody(entries, view, category)}</div>`
                    : opts.running
                      ? ''
                      : '<p class="text-sm text-gray-500">Not registered on any of the sites that answered.</p>'
            }`
        )}
        ${part('breaches', emailBreaches(data.breaches, opts.breachesPending))}
        ${part(
            'failed',
            `${
                failed.length && !opts.running
                    ? `<div class="bg-yellow-900/20 border border-yellow-700/50 rounded-lg px-4 py-3 text-sm space-y-2">
            <div class="flex items-center justify-between gap-3 flex-wrap text-yellow-100">
                <span>${failed.length} site${failed.length === 1 ? '' : 's'} couldn't tell (blocks, rate limits, timeouts): that isn't proof there is no account.</span>
                ${opts.retry ? `<button type="button" data-click="emailAccountsRetry" class="px-3 py-1.5 rounded-lg bg-yellow-700/60 hover:bg-yellow-600/70 text-white shrink-0">Retry ${failed.length}</button>` : ''}
            </div>
            <div class="space-y-0.5 text-xs">${failed
                .map(
                    (e) =>
                        `<div class="flex items-center gap-2">${mailboxIcon(e.name, `x@${e.site}`, 'w-4 h-4')}<span class="text-gray-200">${escapeHtml(e.name || e.id)}</span><span class="text-gray-500 truncate">${escapeHtml(e.reason || '')}</span></div>`
                )
                .join('')}</div>
        </div>`
                    : ''
            }`
        )}
        ${part(
            'missing',
            `${
                missing.length
                    ? `<details class="text-sm" data-keep-open="not-registered"><summary class="cursor-pointer w-fit text-gray-400 hover:text-gray-200">Not registered on ${missing.length} sites</summary><div class="mt-2">${emailAccountIcons(missing)}${
                          missing.some((e) => e.reason)
                              ? `<div class="mt-2 space-y-0.5 text-xs text-gray-400">${missing
                                    .filter((e) => e.reason)
                                    .map((e) => `<div>${escapeHtml(e.name)}: ${escapeHtml(e.reason)}</div>`)
                                    .join('')}</div>`
                              : ''
                      }</div></details>`
                    : ''
            }`
        )}
        ${part(
            'others',
            `${skipped.length ? `<p class="text-xs text-gray-500">Not asked: ${skipped.map((e) => `${escapeHtml(e.name)} (${escapeHtml(e.reason || '')})`).join(', ')}</p>` : ''}
        ${(data.left_out || []).length ? `<p class="text-xs text-gray-500">Left out, their self-test says yes to any address: ${data.left_out.map((e) => escapeHtml(e.name)).join(', ')}</p>` : ''}`
        )}
    </div>`;
}

// The usernames a username search followed from found profiles: where each came from
// (the account and the link in it) and how many accounts it had
function usernameTrailHtml(data) {
    const followed = (data.followed || []).filter((item) => item && item.username);
    if (!followed.length) return '';
    return `<div>
        <h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Followed clues (${followed.length})</h5>
        <div class="space-y-1.5">${followed
            .map((item) => {
                const via = item.via || {};
                const link = via.link ? safeUrl(/^https?:/i.test(via.link) ? via.link : `https://${via.link}`) : '';
                return `<div class="flex flex-wrap items-center gap-2 text-sm" style="padding-left:${(Math.max(1, item.depth || 1) - 1) * 1.25}rem">
                    ${pivotText('username', via.username || data.username, '@' + (via.username || data.username))}
                    <span class="text-gray-500">→ ${escapeHtml(via.site_name || 'a profile')}</span>
                    ${link ? `<a href="${escapeAttr(link)}" target="_blank" rel="noopener noreferrer" class="text-amber-300 hover:underline font-mono text-xs truncate max-w-[16rem]" title="${escapeAttr(via.link)}">${escapeHtml(String(via.link).replace(/^https?:\/\/(www\.)?/i, ''))}</a>` : `<span class="text-gray-500 text-xs">${escapeHtml(String(via.field || '').replace(/_/g, ' '))}</span>`}
                    <span class="text-gray-500">→</span>
                    ${pivotText('username', item.username, '@' + item.username)}
                    <span class="text-xs text-gray-400">${escapeHtml(item.found ?? 0)} account${item.found === 1 ? '' : 's'}</span>
                </div>`;
            })
            .join('')}</div>
    </div>`;
}

// Email finder (/email-finder): the addresses a username has at the email providers, and
// the Yandex profile. Also the module page's view: opts.retry offers a re-check of the
// providers that couldn't tell, opts.running shows they are still being asked.
function renderEmailFinder(data, opts = {}) {
    if (!data || typeof data !== 'object' || !Array.isArray(data.mailboxes)) return renderValue(data);
    const checks = data.mailbox_checks || {};
    const user = data.username || '';
    const failed = checks.error || [];
    const asAddress = (entry) => `${user}@${entry.domain || ''}`;
    const list = (title, items, withReason) =>
        items.length
            ? `<details class="text-xs text-gray-400">
                <summary class="cursor-pointer w-fit hover:text-gray-200">${escapeHtml(title)} (${items.length})</summary>
                <div class="mt-1.5 space-y-0.5">${items
                    .map(
                        (entry) =>
                            `<div class="flex items-center gap-1.5 flex-wrap">${mailboxIcon(entry.provider, asAddress(entry), 'w-3.5 h-3.5')}<span class="text-gray-300">${escapeHtml(asAddress(entry))}</span>${
                                withReason && entry.reason
                                    ? ` <span class="text-gray-500">- ${escapeHtml(entry.reason)}</span>`
                                    : ''
                            }</div>`
                    )
                    .join('')}</div>
            </details>`
            : '';
    const stats = data.stats || {};
    return `
        <div class="space-y-5">
            <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
                ${stat('Username', user)}
                ${stat('Addresses found', data.mailboxes.length, 'text-emerald-400')}
                ${stat("Couldn't check", failed.length, failed.length ? 'text-amber-300' : 'text-white')}
                ${stat('Duration', opts.running ? '…' : stats.duration != null ? `${stats.duration}s` : '—')}
            </div>
            ${
                data.mailboxes.length
                    ? `<div class="flex flex-wrap gap-2">${data.mailboxes.map(emailFinderChip).join('')}</div>`
                    : opts.running
                      ? ''
                      : '<p class="text-sm text-gray-500">No mailbox with this name at the providers that answered.</p>'
            }
            ${data.yandex ? emailFinderYandexHtml(data.yandex) : ''}
            ${
                opts.retry && failed.length && !opts.running
                    ? `<div class="flex items-center justify-between gap-3 flex-wrap bg-yellow-900/20 border border-yellow-700/50 rounded-lg px-4 py-2 text-sm text-yellow-100">
                <span>${failed.length} address${failed.length === 1 ? '' : 'es'} couldn't be checked (timeouts, blocks or rate limits) - that isn't proof they don't exist.</span>
                <button type="button" data-click="emailFinderRetry" class="px-3 py-1.5 rounded-lg bg-yellow-700/60 hover:bg-yellow-600/70 text-white shrink-0">Retry ${failed.length}</button>
            </div>`
                    : ''
            }
            <div class="space-y-2">
                ${list("Couldn't check", failed, true)}
                ${list('Not registered', checks.not_found || [], false)}
                ${list('Not checked', checks.skipped || [], true)}
            </div>
        </div>`;
}

// A found address: Gravatar's picture and name, the provider, the address as a pivot
function emailFinderChip(box) {
    const details = box.details || {};
    const picture = safeUrl(details.picture);
    const aliases = box.aliases || [];
    return `
        <div class="inline-flex items-center gap-2 max-w-full px-2.5 py-1.5 rounded-lg bg-gray-800/40 border border-gray-800"${details.note ? ` title="${escapeAttr(details.note)}"` : ''}>
            ${picture ? `<img src="${escapeAttr(picture)}" alt="" loading="lazy" referrerpolicy="no-referrer" class="w-6 h-6 rounded-md object-cover" data-img-error="removeImage">` : ''}
            ${mailboxIcon(box.provider, box.email)}
            ${pivotText('email', box.email)}
            ${details.name ? `<span class="text-xs text-gray-300 truncate">${escapeHtml(details.name)}</span>` : ''}
            ${details.gaia_id ? pivotText('gaia_id', details.gaia_id, 'Gaia ID') : ''}
            ${aliases.length ? `<span class="text-xs text-gray-500 shrink-0" title="${escapeAttr(aliases.join(', '))}">+${aliases.length} alias${aliases.length === 1 ? '' : 'es'}</span>` : ''}
        </div>`;
}

const YANDEX_SOURCE_STATUS = {
    read: ['read', 'text-emerald-300'],
    empty: ['nothing there', 'text-gray-400'],
    blocked: ['blocked here', 'text-amber-300'],
    error: ["couldn't read", 'text-red-300'],
};

// The Yandex profile of login@yandex.ru, with what each Yandex service said
function emailFinderYandexHtml(ya) {
    const picture = safeUrl(ya.picture);
    const url = safeUrl(ya.url);
    const music = ya.music || {};
    const pages = ya.pages || {};
    const facts = [
        ['UID', ya.uid],
        ['Public ID', ya.public_id],
        ['Messenger', ya.messenger_guid],
        ['Verified', ya.verified ? 'yes' : null],
        ['Gender', ya.gender],
        ['Liked artists', music.liked_artists],
        ['Liked albums', music.liked_albums],
        ['Own tracks', music.own_tracks],
        ['Music statistics', music.private ? 'private' : null],
        ...Object.entries(pages).map(([name, page]) => [
            name.charAt(0).toUpperCase() + name.slice(1),
            [
                page.reviews != null && `${page.reviews} reviews`,
                page.followers != null && `${page.followers} followers`,
                page.following != null && `${page.following} following`,
            ]
                .filter(Boolean)
                .join(' · ') || 'profile',
        ]),
    ].filter(([, value]) => value !== undefined && value !== null && value !== '');
    const read = (ya.sources || []).some((source) => source.status === 'read');
    return `
        <div class="panel space-y-3">
            <div class="flex items-center gap-3 flex-wrap">
                ${picture ? `<img src="${escapeAttr(picture)}" alt="" loading="lazy" referrerpolicy="no-referrer" class="w-12 h-12 rounded-md object-cover" data-img-error="removeImage">` : '<i class="fab fa-yandex text-2xl text-red-400 w-12 text-center" aria-hidden="true"></i>'}
                <div class="min-w-0">
                    <div class="flex items-center gap-2 flex-wrap">
                        <span class="text-sm font-semibold text-white">${escapeHtml(ya.name || 'Yandex profile')}</span>
                        ${pivotText('username', ya.login, '@' + ya.login)}
                        ${url ? `<a href="${escapeAttr(url)}" target="_blank" rel="noopener noreferrer" class="text-purple-400 hover:text-purple-300" title="Open the profile"><i class="fas fa-arrow-up-right-from-square text-xs" aria-hidden="true"></i></a>` : ''}
                    </div>
                    <div class="text-xs text-gray-500">${ya.session ? 'Read with your Yandex session' : 'Read without logging in'}</div>
                </div>
            </div>
            ${
                facts.length
                    ? `<dl class="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1 text-sm">${facts
                          .map(
                              ([label, value]) =>
                                  `<div class="flex gap-2 min-w-0"><dt class="text-gray-500 shrink-0">${escapeHtml(label)}</dt><dd class="text-gray-200 truncate">${escapeHtml(value)}</dd></div>`
                          )
                          .join('')}</dl>`
                    : read
                      ? ''
                      : '<p class="text-sm text-gray-500">Nothing could be read about this account.</p>'
            }
            ${
                (ya.links || []).length
                    ? `<div class="flex flex-wrap gap-2 text-sm"><span class="text-gray-500">Links</span>${ya.links.map((link) => pivotField('url', link)).join('')}</div>`
                    : ''
            }
            ${
                (ya.playlists || []).length
                    ? `<details class="text-sm"><summary class="cursor-pointer text-gray-400 hover:text-gray-200">Playlists (${ya.playlists.length})</summary><div class="mt-1 text-gray-300">${ya.playlists.map((title) => escapeHtml(title)).join(' · ')}</div></details>`
                    : ''
            }
            <div class="space-y-0.5 text-xs">${(ya.sources || [])
                .map((source) => {
                    const [label, color] = YANDEX_SOURCE_STATUS[source.status] || [source.status, 'text-gray-400'];
                    return `<div class="flex items-center gap-2 flex-wrap"><span class="text-gray-300">${escapeHtml(source.name)}</span><span class="tag ${color}">${escapeHtml(label)}</span>${source.note ? `<span class="text-gray-500">${escapeHtml(source.note)}</span>` : ''}</div>`;
                })
                .join(
                    ''
                )}${(ya.problems || []).map((problem) => `<div class="text-amber-300">${escapeHtml(problem)}</div>`).join('')}</div>
        </div>`;
}

function renderUsernameSearch(data) {
    if (!data || typeof data !== 'object' || !Array.isArray(data.results)) return renderValue(data);
    const stats = data.stats || {};
    const found = data.results;
    const byCategory = {};
    found.forEach((acc) => {
        (byCategory[acc.category || 'other'] = byCategory[acc.category || 'other'] || []).push(acc);
    });
    return `
        <div class="space-y-5">
            <div class="grid grid-cols-2 md:grid-cols-4 gap-3">
                ${stat('Username', data.username)}
                ${stat('Profiles found', found.length, 'text-emerald-400')}
                ${stat('Sites checked', stats.checked ?? stats.total)}
                ${stat('Duration', stats.duration != null ? `${stats.duration}s` : '—')}
            </div>
            ${
                (data.mailboxes || []).length
                    ? `<div>
                <h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Email addresses (${data.mailboxes.length})</h5>
                <div class="flex flex-wrap gap-2">${data.mailboxes
                    .map(
                        (m) => `
                    <span class="inline-flex items-center gap-2 max-w-full px-2.5 py-1.5 rounded-lg bg-gray-800/40 border border-gray-800">
                        ${mailboxIcon(m.provider, m.email)}${pivotText('email', m.email)}
                    </span>`
                    )
                    .join('')}</div>
            </div>`
                    : ''
            }
            ${usernameTrailHtml(data)}
            ${Object.entries(byCategory)
                .sort()
                .map(
                    ([cat, accounts]) => `
                <div>
                    <h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">${escapeHtml(cat)} (${accounts.length})</h5>
                    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                        ${accounts
                            .map(
                                (acc) => `
                            <div class="bg-gray-900 p-3 rounded-lg border border-gray-800 min-w-0">
                                <div class="flex items-center justify-between gap-2">
                                    <span class="font-semibold text-white text-sm truncate">${escapeHtml(acc.site_name || 'Site')}</span>
                                    ${safeUrl(acc.url) ? `<a href="${escapeAttr(safeUrl(acc.url))}" target="_blank" rel="noopener noreferrer" class="text-purple-400 hover:text-purple-300 shrink-0"><i class="fas fa-arrow-up-right-from-square w-4 text-[14px] text-center" aria-hidden="true"></i></a>` : ''}
                                </div>
                                ${acc.profile_data && Object.keys(acc.profile_data).length ? `<details class="mt-2"><summary class="text-xs text-gray-500 cursor-pointer">Profile data</summary><div class="mt-2">${renderValue(acc.profile_data, 1)}</div></details>` : ''}
                            </div>`
                            )
                            .join('')}
                    </div>
                </div>`
                )
                .join('')}
            ${data.web_mentions && data.web_mentions.length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Web mentions</h5>${renderTable(data.web_mentions, ['title', 'url', 'domain'])}</div>` : ''}
        </div>`;
}

// seven.io's values ("assumed_not_ported", roaming as an object) in words
function hlrWords(value) {
    if (value === null || value === undefined || value === '') return '';
    if (typeof value === 'object')
        return Object.entries(value)
            .filter(([, v]) => v !== null && v !== '')
            .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${v}`)
            .join(', ');
    return String(value).replace(/_/g, ' ');
}

// One number of a seven.io HLR lookup (also used by the phone page)
function hlrNumberCard(row) {
    const current = row.current_carrier || {};
    const original = row.original_carrier || {};
    const reachable = hlrWords(row.reachable);
    const tone =
        row.reachable === 'reachable'
            ? 'text-emerald-300'
            : row.reachable === 'absent' || row.reachable === 'bad_number'
              ? 'text-amber-300'
              : 'text-gray-300';
    const fact = (label, value) =>
        value
            ? `<div class="min-w-0"><div class="text-xs text-gray-500">${escapeHtml(label)}</div><div class="text-gray-100 break-words">${escapeHtml(value)}</div></div>`
            : '';
    const moved = original.name && original.name !== current.name;
    return `
        <div class="card">
            <div class="flex items-center justify-between gap-3 flex-wrap">
                <div class="flex items-center gap-3 min-w-0">
                    ${pivotText('phone', row.phone, row.phone)}
                    <span class="text-sm text-gray-400">${escapeHtml(row.country || '')}</span>
                </div>
                <span class="text-sm ${row.ok ? tone : 'text-red-300'}">${escapeHtml(row.ok ? reachable || 'reachability unknown' : row.message || 'lookup failed')}</span>
            </div>
            ${
                row.ok
                    ? `<div class="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm mt-4">
                ${fact('Network now', [current.name, current.network_type].filter(Boolean).join(' · '))}
                ${fact('Network code', current.network_code)}
                ${fact(moved ? 'Original network (ported away)' : 'Original network', original.name)}
                ${fact('Valid', hlrWords(row.valid))}
                ${fact('Ported', hlrWords(row.ported))}
                ${fact('Roaming', hlrWords(row.roaming))}
                ${fact('GSM status', row.gsm_message)}
            </div>`
                    : ''
            }
        </div>`;
}

function renderHlr(data) {
    const results = (data && data.results) || [];
    if (data && data.provider === 'seven.io')
        return `
        <div class="space-y-3">
            ${data.balance ? `<p class="text-sm text-gray-400">Balance after the lookup: <span class="text-gray-200">${escapeHtml(data.balance)}</span></p>` : ''}
            ${results.length ? results.map(hlrNumberCard).join('') : '<p class="text-gray-400 text-sm">No numbers in this lookup.</p>'}
        </div>`;
    // smsc.ru lookups saved before seven.io
    return `
        <div class="space-y-3">
            <div class="grid grid-cols-2 gap-3">
                ${stat('Numbers', results.length)}
                ${stat('Balance after lookup', data && data.balance)}
            </div>
            ${renderTable(results, ['phone', 'status', 'operator', 'region', 'mcc', 'mnc', 'imsi'])}
        </div>`;
}

function renderGitFive(data) {
    if (!data || typeof data !== 'object' || !('username' in data)) return renderValue(data);
    const emails = Object.entries(data.registered_emails || {}).map(([email, info]) => ({
        email,
        username: info && info.username,
        full_name: info && info.full_name,
        is_target: info && info.is_target,
    }));
    return `
        <div class="space-y-5">
            <div class="flex items-start gap-5 bg-gray-900 rounded-lg p-5 border border-gray-800">
                ${safeUrl(data.avatar_url) ? `<img src="${escapeAttr(safeUrl(data.avatar_url))}" alt="" loading="lazy" data-image-view="" data-image-title="Profile picture" class="w-16 h-16 rounded-lg border border-gray-700 shrink-0">` : ''}
                <div class="min-w-0">
                    <div class="flex items-center gap-2 flex-wrap">
                        <h4 class="text-xl font-bold text-white">${escapeHtml(data.name || data.username)}</h4>
                        <span class="text-sm text-gray-400 font-mono">${pivotText('username', data.username, '@' + data.username)}</span>
                        ${data.is_site_admin ? '<span class="px-2 py-0.5 text-xs bg-yellow-500 text-black rounded font-bold">Admin</span>' : ''}
                    </div>
                    ${data.bio ? `<p class="text-gray-300 text-sm mt-1">${pivotInText(data.bio)}</p>` : ''}
                    <div class="flex flex-wrap gap-x-4 gap-y-1 mt-2 text-xs text-gray-400">
                        ${data.company ? `<span><i class="fas fa-building w-3.5 inline mr-1 text-[12px] text-center" aria-hidden="true"></i>${escapeHtml(data.company)}</span>` : ''}
                        ${data.location ? `<span><i class="fas fa-location-dot w-3.5 inline mr-1 text-[12px] text-center" aria-hidden="true"></i>${escapeHtml(data.location)}</span>` : ''}
                        ${data.blog ? `<span><i class="fas fa-link w-3.5 inline mr-1 text-[12px] text-center" aria-hidden="true"></i>${link(data.blog)}</span>` : ''}
                        <span>${escapeHtml(data.nb_public_repos ?? 0)} repos · ${escapeHtml(data.nb_followers ?? 0)} followers · ${escapeHtml(data.nb_following ?? 0)} following</span>
                        ${data.created_at ? `<span>Joined ${escapeHtml(data.created_at)}</span>` : ''}
                    </div>
                </div>
            </div>
            ${emails.length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Emails found (${emails.length})</h5>${renderTable(emails, ['email', 'username', 'full_name', 'is_target'])}</div>` : ''}
            ${(data.usernames || []).length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Usernames</h5>${chips(data.usernames, 200, 'font-mono', 'username')}</div>` : ''}
            ${(data.domains || []).length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Domains</h5>${chips(data.domains, 200, 'font-mono', 'domain')}</div>` : ''}
            ${(data.ssh_keys || []).length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">SSH keys</h5>${chips(data.ssh_keys)}</div>` : ''}
            ${(data.repos || []).length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Repositories (${data.repos.length})</h5>${renderTable(data.repos, ['name', 'main_language', 'stars', 'forks', 'is_fork'])}</div>` : ''}
        </div>`;
}

// Columns of the snapshots table, shown when any snapshot has them
const VK_TABLE_COLUMNS = [
    'year_month',
    'full_name',
    'username',
    'email',
    'mobile_phone',
    'city',
    'region',
    'country',
    'birth_date',
    'last_login',
    'last_visit',
    'device',
    'followers',
    'university',
];

function renderVkProfile(data) {
    if (!data || typeof data !== 'object' || !Array.isArray(data.entries)) return renderValue(data);
    return `
        <div class="space-y-4">
            <span class="text-sm font-semibold text-gray-300">${data.entries.length} snapshot${data.entries.length === 1 ? '' : 's'}${(data.photos || []).length ? `, ${data.photos.length} photos` : ''}</span>
            ${renderTable(
                data.entries,
                VK_TABLE_COLUMNS.filter((c) =>
                    data.entries.some((e) => e && e[c] !== null && e[c] !== undefined && e[c] !== '')
                )
            )}
            ${(data.empty_periods || []).length ? `<p class="text-xs text-gray-500">No snapshot for ${escapeHtml(data.empty_periods.join(', '))}</p>` : ''}
            ${(data.photos || []).length ? `<div><h5 class="text-xs font-semibold text-gray-400 uppercase mb-2">Photos</h5><div class="space-y-1">${data.photos.map((p) => `<div class="text-xs">${link(p)}</div>`).join('')}</div></div>` : ''}
        </div>`;
}

function renderOi(data) {
    if (data && data.url) {
        return `
            <div class="bg-gray-900 p-5 rounded-lg border border-gray-800 flex items-center justify-between gap-4">
                <div class="flex items-center gap-3"><i class="fas fa-clipboard-check w-8 text-emerald-400 text-[28px] text-center" aria-hidden="true"></i><span class="text-white font-semibold">PDF report generated</span></div>
                <a href="${escapeAttr(safeUrl(data.url))}" target="_blank" class="btn-secondary"><i class="fas fa-download w-4 text-[14px] text-center" aria-hidden="true"></i>Open report</a>
            </div>`;
    }
    if (data && Array.isArray(data.modules)) {
        return (
            (data.error ? `<p class="text-sm text-red-300 mb-4">${escapeHtml(data.error)}</p>` : '') +
            oiResultsHtml(data.modules, data.modules_checked)
        );
    }
    return renderValue(data);
}

function renderCavalier(data) {
    if (!data || typeof data !== 'object') return renderValue(data);
    if (data.error)
        return `<p class="text-sm text-gray-400">No infostealer records for <span class="font-mono text-gray-200">${escapeHtml(data.query || '')}</span>.</p>`;
    const entries = data.stealers || data.data || [];
    if (!entries.length) return renderValue(data);
    return `
        <div class="space-y-3">
            <span class="text-sm font-semibold text-red-300">${entries.length} compromised machine${entries.length === 1 ? '' : 's'}</span>
            ${entries
                .map(
                    (e) => `
                <div class="bg-gray-900 rounded-lg p-4 border border-red-900/40 space-y-3">
                    <div class="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                        <div><div class="text-gray-500">Compromised</div><div class="text-gray-200">${escapeHtml((e.date_compromised || '').slice(0, 19).replace('T', ' '))}</div></div>
                        <div><div class="text-gray-500">Computer</div><div class="text-gray-200 break-all">${escapeHtml(e.computer_name)}</div></div>
                        <div><div class="text-gray-500">OS</div><div class="text-gray-200">${escapeHtml(e.operating_system)}</div></div>
                        <div><div class="text-gray-500">IP</div><div class="text-gray-200 font-mono">${pivotText('ip', e.ip)}</div></div>
                    </div>
                    ${e.malware_path ? `<div class="text-xs"><span class="text-gray-500">Malware path:</span> <span class="font-mono text-gray-300 break-all">${escapeHtml(e.malware_path)}</span></div>` : ''}
                    ${(e.top_logins || []).length ? `<div><div class="text-xs text-gray-500 mb-1">Top logins</div>${chips(e.top_logins, 200, 'font-mono', 'username')}</div>` : ''}
                    ${(e.top_passwords || []).length ? `<div><div class="text-xs text-gray-500 mb-1">Top passwords</div>${chips(e.top_passwords)}</div>` : ''}
                    ${(e.credentials || []).length ? `<div><div class="text-xs text-gray-500 mb-1">Credentials</div>${renderTable(e.credentials, ['domain', 'username', 'url'])}</div>` : ''}
                </div>`
                )
                .join('')}
        </div>`;
}

function renderWebSearch(data) {
    const results = (data && data.results) || [];
    if (!results.length) return renderValue(data);
    return `
        <div class="space-y-3">
            <div class="grid grid-cols-3 gap-3">
                ${stat('Hits', data.total_results ?? results.length)}
                ${stat('Dorks', data.dorks_executed ?? '—', 'text-purple-400')}
                ${stat('Engines', (data.engines_used || []).length || '—', 'text-blue-400')}
            </div>
            <div class="space-y-2">
                ${results
                    .slice(0, 200)
                    .map(
                        (r) => `
                    <div class="bg-gray-900 p-3 rounded-lg border border-gray-800">
                        <div class="flex items-start justify-between gap-3">
                            <div class="text-sm font-semibold">${link(r.link || r.url, r.title || r.link || r.url)}</div>
                            ${r.engine ? `<span class="text-[10px] px-1.5 py-0.5 rounded bg-gray-800 text-gray-400 uppercase shrink-0">${escapeHtml(r.engine)}</span>` : ''}
                        </div>
                        ${r.snippet ? `<p class="text-xs text-gray-400 mt-1">${pivotInText(r.snippet)}</p>` : ''}
                    </div>`
                    )
                    .join('')}
            </div>
        </div>`;
}

// Stands in for a photo that can't load (links to target photos often expire). When the photo
// belongs to a site (an account's profile picture), the site's own icon reads better than a blank
// box, so it falls back to that (then Google's favicon, then a globe). Small avatars show only the
// icon.
function imagePlaceholderHtml(sizeClass, iconOnly = false, site = '') {
    if (site) {
        return `<div class="${sizeClass} flex items-center justify-center bg-gray-800 shrink-0"><img
            src="/api/oi/icon/${encodeURIComponent(site)}" alt="" loading="lazy" referrerpolicy="no-referrer"
            data-site="${escapeAttr(site)}" data-img-error="siteIconFailed" class="w-1/2 h-1/2 object-contain rounded-sm"></div>`;
    }
    return `<div class="${sizeClass} flex flex-col items-center justify-center gap-2 bg-gray-800 text-gray-500 text-xs" title="Image unavailable"><i class="fas fa-user ${iconOnly ? '' : 'text-3xl'}"></i>${iconOnly ? '' : 'Image unavailable'}</div>`;
}

// onerror of an <img data-placeholder-size="...">: replaces it (or its viewer button, or a
// data-fallback-wrap ancestor so a corner badge goes with it) with the placeholder. A
// data-fallback-site turns the placeholder into that site's icon instead of a blank box.
function imageLoadFailed(img) {
    img.onerror = null;
    const target = img.closest('[data-fallback-wrap]') || img.closest('[data-image-view]') || img;
    target.insertAdjacentHTML(
        'afterend',
        imagePlaceholderHtml(
            img.dataset.placeholderSize,
            'placeholderIconOnly' in img.dataset,
            img.dataset.fallbackSite || ''
        )
    );
    target.remove();
}

function faceImageHtml(url, name, sizeClass, imageClass) {
    if (!url) return imagePlaceholderHtml(sizeClass);
    return `<img src="${escapeAttr(url)}" alt="" loading="lazy" referrerpolicy="no-referrer" data-image-view="" data-image-title="${escapeAttr(name || 'Match')}"
        data-placeholder-size="${sizeClass}" data-img-error="imageLoadFailed" class="${sizeClass} ${imageClass}">`;
}

function renderFaceSearch(data) {
    const list = Array.isArray(data) ? data : (data && data.results) || [];
    const query = !Array.isArray(data) && data && /^data:image\//.test(data.query_image || '') ? data.query_image : '';
    const queryHtml = query
        ? `<div class="flex items-center gap-3 text-xs text-gray-400 mb-3"><img src="${escapeAttr(query)}" alt="Searched face" data-image-view="" class="w-14 h-14 rounded-lg object-cover border border-gray-700">Searched face</div>`
        : '';
    if (!list.length) return queryHtml + '<p class="text-sm text-gray-400">No matches.</p>';
    return (
        queryHtml +
        `
        <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            ${list
                .map(
                    (f) => `
                <div class="bg-gray-900 rounded-lg border border-gray-800 overflow-hidden">
                    ${faceImageHtml(safeUrl(f.image_url), f.name, 'w-full h-32', 'object-cover bg-gray-800')}
                    <div class="p-2 text-xs space-y-0.5">
                        <div class="font-semibold text-white truncate">${escapeHtml(f.name || 'Match')}</div>
                        ${f.similarity_rate ? `<div class="text-emerald-400">${escapeHtml(f.similarity_rate)}% similar</div>` : ''}
                        ${f.city ? `<div class="text-gray-400 truncate">${escapeHtml(f.city)}</div>` : ''}
                        ${f.vk_id ? `<div>${pivotChip('vk', String(f.vk_id), 'vk.com/id' + f.vk_id)}</div>` : ''}
                    </div>
                </div>`
                )
                .join('')}
        </div>`
    );
}

function renderFunstatUsers(data) {
    const users = Array.isArray(data) ? data : [data];
    return users
        .map(
            (u) => `
        <div class="bg-gray-900 rounded-lg p-4 border border-gray-800 flex items-center gap-4">
            <div class="w-12 h-12 rounded-full bg-gray-800 text-gray-400 flex items-center justify-center shrink-0"><i class="fas ${u.is_bot ? 'fa-robot' : 'fa-user'}"></i></div>
            <div class="min-w-0">
                <div class="text-lg font-bold text-white">${u.first_name || u.last_name ? telegramName(u) : 'Unknown'}</div>
                <div class="text-sm text-gray-400">${u.username ? `${pivotText('telegram_username', u.username, '@' + u.username)} ${link(`https://t.me/${encodeURIComponent(u.username)}`, '↗')} · ` : ''}<span class="font-mono">ID ${pivotText('telegram_id', u.id)}</span></div>
            </div>
        </div>`
        )
        .join('');
}

function renderFunstatStickers(data) {
    const packs = Array.isArray(data) ? data : [];
    if (!packs.length) return '<p class="text-gray-400 text-sm">No sticker packs made by this user.</p>';
    return `<div class="space-y-2">${packs
        .map(
            (p) => `
        <div class="text-sm">
            <span class="text-white">${escapeHtml(p.title || p.short_name || 'Untitled pack')}</span>
            ${p.short_name ? link(`https://t.me/addstickers/${encodeURIComponent(p.short_name)}`, `t.me/addstickers/${p.short_name}`) : ''}
            <span class="text-xs text-gray-500">${escapeHtml([p.stickers_count && `${p.stickers_count} stickers`, p.min_seen && `seen from ${fmtDate(p.min_seen)}`].filter(Boolean).join(' · '))}</span>
        </div>`
        )
        .join('')}</div>`;
}

function renderFunstatUsernameUsage(data) {
    if (!data || typeof data !== 'object') return renderValue(data);
    const section = (title, body) =>
        body ? `<div><h5 class="text-xs font-semibold text-gray-400 mb-2">${escapeHtml(title)}</h5>${body}</div>` : '';
    const users = (list) => (list && list.length ? renderFunstatUsers(list) : '');
    const chats = (list) => (list && list.length ? renderTable(list, ['title', 'username', 'id', 'is_channel']) : '');
    const parts = [
        section('Has it now', users(data.actual_users)),
        section('Had it before', users(data.usage_by_users_in_the_past)),
        section('Groups and channels with it', chats(data.actual_groups_or_channels)),
        section('Groups and channels that mention it', chats(data.mention_by_channel_or_group_desc)),
    ].filter(Boolean);
    return parts.length
        ? `<div class="space-y-4">${parts.join('')}</div>`
        : '<p class="text-gray-400 text-sm">Nobody uses this username, as far as Funstat knows.</p>';
}

function renderFunstatGroups(data) {
    const groups = Array.isArray(data) ? data : [];
    return renderTable(
        groups.map((g) => ({
            title: g.chat && g.chat.title,
            username: g.chat && g.chat.username,
            id: g.chat && g.chat.id,
            messages: g.messages_count,
            admin: g.is_admin,
            last_message: g.last_message,
        }))
    );
}

function renderTmeProfile(p) {
    if (!p || !p.exists) return '<p class="text-gray-500 text-sm">No public t.me profile for this username.</p>';
    return `
        <div class="flex items-start gap-4">
            ${p.avatar_url ? `<img src="${escapeAttr(p.avatar_url)}" alt="Avatar" data-image-view="" data-image-title="${escapeAttr(p.name || 'Avatar')}" class="w-20 h-20 rounded-full object-cover border border-gray-700">` : ''}
            <div class="min-w-0 text-sm space-y-1">
                <div class="text-lg font-semibold text-white">${escapeHtml(p.name || '')}</div>
                <div>${pivotChip('telegram_username', p.username, '@' + p.username)}</div>
                ${p.bio ? `<div class="text-gray-300 whitespace-pre-wrap break-words">${pivotInText(p.bio)}</div>` : ''}
                ${link(p.link)}
            </div>
        </div>`;
}

function renderFunstatMessages(messages) {
    messages = messages || [];
    if (!messages.length) return '<p class="text-sm text-gray-400">No messages.</p>';
    const limit = 300;
    return `
        <div class="space-y-2 max-h-[36rem] overflow-y-auto pr-1">
            <span class="text-sm font-semibold text-gray-300">${messages.length} message${messages.length === 1 ? '' : 's'}</span>
            ${messages
                .slice(0, limit)
                .map(
                    (m) => `
                <div class="bg-gray-900 p-3 rounded-lg border border-gray-800">
                    <div class="flex justify-between gap-3 text-xs text-gray-500 mb-1">
                        <span class="text-purple-300 truncate">${escapeHtml((m.group && m.group.title) || 'Unknown chat')}</span>
                        <span class="shrink-0">${escapeHtml(m.date ? fmtDateTime(m.date, true) : '')}</span>
                    </div>
                    <div class="text-sm text-gray-200 whitespace-pre-wrap break-words">${m.text ? pivotInText(m.text) : '<i class="text-gray-500">media / no text</i>'}</div>
                </div>`
                )
                .join('')}
            ${messages.length > limit ? `<p class="text-xs text-gray-500">Showing ${limit} of ${messages.length} - open in module to browse all.</p>` : ''}
        </div>`;
}

function renderFunstatTextSearch(data) {
    const results = (data && (data.results || data.data)) || [];
    if (!results.length) return renderValue(data);
    return renderFunstatMessages(results.map((r) => ({ ...r, group: r.group, text: r.text })));
}

// ----------------- OathNet -----------------
// Breach records, stolen logins and infected computers (services/oathnet_service.py), as on
// the module page (static/js/services/oathnet.js) and in the investigation. "Load more" shows
// only on the module page, which sets window.oathnetMore.

// Breach fields in the order a record is read, with their labels (others follow as named)
const OATHNET_BREACH_FIELDS = [
    ['email', 'Email'],
    ['username', 'Username'],
    ['full_name', 'Name'],
    ['display_name', 'Display name'],
    ['first_name', 'First name'],
    ['middle_name', 'Middle name'],
    ['last_name', 'Last name'],
    ['phone_number', 'Phone'],
    ['phone_national', 'Phone (national)'],
    ['password', 'Password'],
    ['password_hash', 'Password hash'],
    ['salt', 'Salt'],
    ['date_birth', 'Birth date'],
    ['age', 'Age'],
    ['gender', 'Gender'],
    ['address_street', 'Address'],
    ['city', 'City'],
    ['state', 'State'],
    ['postal_code', 'Postal code'],
    ['country', 'Country'],
    ['location', 'Location'],
    ['ip', 'IP'],
    ['discordid', 'Discord ID'],
    ['instagram', 'Instagram'],
    ['linkedin', 'LinkedIn'],
    ['iban', 'IBAN'],
    ['ssn', 'SSN'],
    ['language', 'Language'],
    ['bio', 'Bio'],
    ['created_at', 'Account created'],
    ['last_login', 'Last login'],
];
const OATHNET_HIDDEN = new Set(['id', 'dbname', 'email_domain', 'indexed_at']);
const OATHNET_EXTRA_NAMES = {
    holehe: 'Holehe',
    ghunt: 'GHunt',
    ip_info: 'IP info',
    subdomains: 'Subdomains',
    discord: 'Discord',
    discord_history: 'Discord name history',
    steam: 'Steam',
    xbox: 'Xbox',
    roblox: 'Roblox',
    minecraft: 'Minecraft',
};

const oathnetDay = (value) => (value ? String(value).slice(0, 10) : '');
const oathnetSecret = (value) =>
    `<span class="font-mono text-amber-200 break-all select-all">${escapeHtml(value)}</span>`;
const oathnetList = (values) => (Array.isArray(values) ? values : values ? [values] : []);

function oathnetValue(key, value) {
    if (value === null || value === undefined || value === '') return '';
    if (Array.isArray(value)) return value.map((v) => oathnetValue(key, v)).join(', ');
    if (typeof value === 'object') return renderValue(value);
    if (/^(password|password_hash|salt)$/.test(key)) return oathnetSecret(value);
    if (key === 'country') return countryText(value);
    if (key === 'instagram') return pivotText('username', String(value).replace(/^@/, ''), value);
    if (/^(first_name|middle_name|last_name|discordid|iban|ssn)$/.test(key))
        return `<span class="font-mono">${escapeHtml(value)}</span>`;
    return pivotField(key, value);
}

function oathnetRecord(item) {
    const known = OATHNET_BREACH_FIELDS.filter(([k]) => item[k] !== undefined);
    const others = Object.keys(item)
        .filter((k) => !OATHNET_HIDDEN.has(k) && k !== 'extra' && !OATHNET_BREACH_FIELDS.some(([f]) => f === k))
        .map((k) => [k, k.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())]);
    const extra = item.extra && typeof item.extra === 'object' ? Object.entries(item.extra) : [];
    return `<div class="py-2 first:pt-0 last:pb-0">
        ${[...known, ...others].map(([k, label]) => webRow(label, oathnetValue(k, item[k]))).join('')}
        ${extra.map(([k, v]) => webRow(k.replace(/_/g, ' '), oathnetValue(k, v))).join('')}
    </div>`;
}

// "Showing 100 of 345" and, on the module page, the button for the next page
function oathnetPaging(section, part, shown) {
    const total = part.total ?? shown;
    const more = part.next_cursor && typeof window.oathnetMore === 'function';
    if (!more && total <= shown) return '';
    return `<div class="flex items-center gap-3 mt-3 text-xs text-gray-500">
        <span>Showing ${escapeHtml(shown)} of ${escapeHtml(total)}${part.total_at_least ? '+' : ''}</span>
        ${more ? `<button type="button" class="btn-secondary !py-1 !px-3 text-xs" data-click="oathnetMore" data-args="${clickArgs(section)}">Load more</button>` : ''}
    </div>`;
}

function oathnetBreaches(part) {
    const items = part.items || [];
    if (!items.length) return '';
    const databases = part.databases || {};
    const groups = new Map();
    items.forEach((item) => {
        const db = item.dbname || 'Unknown breach';
        if (!groups.has(db)) groups.set(db, []);
        groups.get(db).push(item);
    });
    const html = [...groups]
        .map(([db, records]) => {
            const info = databases[db] || {};
            const meta = [
                info.domain ? pivotText('domain', info.domain) : '',
                info.date ? `breached ${escapeHtml(oathnetDay(info.date))}` : '',
                info.records ? `${escapeHtml(Number(info.records).toLocaleString())} accounts` : '',
            ].filter(Boolean);
            return `<div class="panel">
                <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 mb-2">
                    <span class="font-semibold text-white">${escapeHtml(info.title || db)}${info.title && info.title !== db ? ` <span class="text-xs font-normal text-gray-500 font-mono">${escapeHtml(db)}</span>` : ''}</span>
                    <span class="text-xs text-gray-400 flex flex-wrap items-center gap-x-3">${meta.join('<span class="text-gray-700">·</span>')}</span>
                </div>
                ${info.description ? `<details class="mb-2 text-xs text-gray-400"><summary class="cursor-pointer text-gray-500 hover:text-gray-300 select-none">About this breach</summary><p class="mt-1 break-words">${escapeHtml(String(info.description).replace(/<[^>]*>/g, ''))}</p></details>` : ''}
                <div class="divide-y divide-gray-800">${records.map(oathnetRecord).join('')}</div>
            </div>`;
        })
        .join('');
    return webSection(
        'fa-database',
        'Breach records',
        `<div class="space-y-3">${html}</div>${oathnetPaging('breaches', part, items.length)}`,
        `${groups.size} ${groups.size === 1 ? 'breach' : 'breaches'}`
    );
}

function oathnetLogins(creds) {
    return `<div class="overflow-x-auto"><table class="w-full text-sm">
        <thead><tr class="text-left text-xs text-gray-500"><th class="py-1 pr-3 font-normal">Site</th><th class="py-1 pr-3 font-normal">Login</th><th class="py-1 pr-3 font-normal">Password</th><th class="py-1 font-normal">Stolen</th></tr></thead>
        <tbody class="divide-y divide-gray-800">${creds
            .map((c) => {
                const url = c.url || c.url_str || '';
                const site = (c.subdomain || c.domain || [])[0] || url.replace(/^[a-z]+:\/\//i, '').split(/[/:?#]/)[0];
                const open = safeUrl(url);
                return `<tr class="align-top">
                    <td class="py-1.5 pr-3 min-w-0"><span class="inline-flex items-center gap-1.5">${site ? pivotText('domain', site) : escapeHtml(url)}${open ? `<a href="${escapeAttr(open)}" target="_blank" rel="noopener noreferrer" class="text-gray-500 hover:text-white" title="${escapeAttr(url)}"><i class="fas fa-arrow-up-right-from-square text-[10px]"></i></a>` : ''}</span></td>
                    <td class="py-1.5 pr-3 break-all">${c.username ? pivotLogin(c.username) : ''}${(c.email || [])
                        .filter((e) => e !== c.username)
                        .map((e) => ` ${pivotText('email', e)}`)
                        .join('')}</td>
                    <td class="py-1.5 pr-3">${c.password ? oathnetSecret(c.password) : ''}</td>
                    <td class="py-1.5 text-xs text-gray-400 whitespace-nowrap">${escapeHtml(oathnetDay(c.pwned_at))}</td>
                </tr>`;
            })
            .join('')}</tbody></table></div>`;
}

function oathnetVictim(v, creds, searchId) {
    const place =
        [v.device_city, v.device_country].filter(Boolean).join(', ') ||
        [v.geo_city, v.geo_country].filter(Boolean).join(', ');
    const flag = countryFlag(v.device_country) || countryFlag(v.geo_country);
    const ips = [...new Set([v.victim_ip, ...oathnetList(v.device_ips)].filter(Boolean))];
    const chipsOf = (type, values) =>
        oathnetList(values)
            .map((x) => pivotText(type, String(x)))
            .join(' ');
    const mono = (values) => escapeHtml(oathnetList(values).join(', '));
    const target = `oathnet-files-${String(v.log_id || '').replace(/[^\w-]/g, '_')}`;
    return `<div class="panel">
        <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 mb-2">
            <span class="font-semibold text-white">${flag ? `${flag} ` : ''}<i class="fas fa-laptop text-red-300 mr-2"></i>${escapeHtml(oathnetList(v.device_users)[0] || 'Infected computer')}${v.device_os ? ` <span class="text-xs font-normal text-gray-400">${escapeHtml(v.device_os)}</span>` : ''}</span>
            <span class="text-xs text-gray-400">${v.pwned_at ? `infected ${escapeHtml(oathnetDay(v.pwned_at))}` : ''}</span>
        </div>
        ${webRow('Place', place ? `${flag ? `${flag} ` : ''}${escapeHtml(place)}` : '')}
        ${webRow('IP', ips.map((ip) => pivotText('ip', ip)).join(' '))}
        ${webRow('Computer users', mono(v.device_users))}
        ${webRow('Emails', chipsOf('email', v.device_emails))}
        ${webRow('Phones', chipsOf('phone', v.phone_numbers))}
        ${webRow('Discord IDs', mono(v.discord_ids))}
        ${webRow('Steam', mono([...oathnetList(v.steam_names), ...oathnetList(v.steam_ids)]))}
        ${webRow('HWID', mono(v.hwids))}
        ${webRow('Malware path', v.infection_path ? `<span class="font-mono text-xs break-all">${escapeHtml(v.infection_path)}</span>` : '')}
        ${webRow('Antivirus', mono(v.antivirus))}
        ${webRow('Logins for', v.service_count || oathnetList(v.domains).length ? `${escapeHtml(v.service_count || oathnetList(v.domains).length)} sites` : '')}
        ${webRow('Log', v.log_id ? `<span class="font-mono text-xs break-all">${escapeHtml(v.log_id)}</span>${v.total_docs ? ` <span class="text-xs text-gray-500">· ${escapeHtml(v.total_docs)} files</span>` : ''}` : '')}
        ${creds.length ? `<details class="mt-2" open><summary class="cursor-pointer text-sm text-gray-300 select-none">Stolen logins found for the search (${creds.length})</summary><div class="mt-2">${oathnetLogins(creds)}</div></details>` : ''}
        ${
            oathnetList(v.domains).length
                ? `<details class="mt-2"><summary class="cursor-pointer text-sm text-gray-300 select-none">Sites with saved logins (${oathnetList(v.domains).length})</summary><div class="mt-2 flex flex-wrap gap-1">${oathnetList(
                      v.domains
                  )
                      .slice(0, 300)
                      .map((d) => `<span class="tag">${escapeHtml(d)}</span>`)
                      .join('')}</div></details>`
                : ''
        }
        ${v.log_id ? `<div class="mt-3"><button type="button" class="btn-ghost !py-1 !px-2 text-xs" data-click="oathnetFiles" data-args="${clickArgs(v.log_id, searchId || '', target)}"><i class="fas fa-folder-open mr-1.5"></i>Files in the log</button><div id="${escapeAttr(target)}"></div></div>` : ''}
    </div>`;
}

function oathnetAccount(icon, title, a, rows, url) {
    const open = url && safeUrl(url);
    let site = '';
    try {
        if (open) site = new URL(open).hostname.replace(/^www\./, '');
    } catch (e) {
        site = '';
    }
    return `<div class="panel flex gap-3 min-w-0">
        ${a.avatar && safeUrl(a.avatar) ? `<img src="${escapeAttr(safeUrl(a.avatar))}" alt="" loading="lazy" referrerpolicy="no-referrer" data-img-error="imageLoadFailed" data-fallback-site="${escapeAttr(site)}" data-placeholder-size="w-12 h-12 rounded-full shrink-0" class="w-12 h-12 rounded-full object-cover shrink-0">` : ''}
        <div class="min-w-0 flex-1">
            <div class="font-semibold text-white mb-1"><i class="${icon} text-purple-300 mr-2"></i>${escapeHtml(title)}${open ? ` <a href="${escapeAttr(open)}" target="_blank" rel="noopener noreferrer" class="text-gray-500 hover:text-white ml-1"><i class="fas fa-arrow-up-right-from-square text-[10px]"></i></a>` : ''}</div>
            ${rows.map(([label, html]) => webRow(label, html)).join('')}
        </div>
    </div>`;
}

function oathnetExtras(extras, query) {
    const out = [];
    const user = (v) => (v ? pivotText('username', String(v)) : '');
    const plain = (v) => escapeHtml(v ?? '');
    if (extras.discord || extras.discord_history) {
        const d = extras.discord || {};
        const earlier = (extras.discord_history && extras.discord_history.history) || [];
        out.push(
            oathnetAccount(
                'fab fa-discord',
                'Discord',
                { avatar: d.avatar_url },
                [
                    ['Username', user(d.username)],
                    ['Display name', plain(d.global_name)],
                    ['ID', d.id ? `<span class="font-mono">${escapeHtml(d.id)}</span>` : ''],
                    ['Created', plain(d.creation_date)],
                    ['Badges', plain(oathnetList(d.badges).join(', '))],
                    [
                        'Earlier names',
                        earlier
                            .map(
                                (h) =>
                                    `${user(h.name)}${h.time ? ` <span class="text-xs text-gray-500">seen ${escapeHtml(oathnetDay(h.time))}</span>` : ''}`
                            )
                            .join('<br>'),
                    ],
                ],
                d.id ? `https://discord.com/users/${d.id}` : null
            )
        );
    }
    if (extras.ghunt) {
        const g = extras.ghunt;
        out.push(
            oathnetAccount('fab fa-google', 'Google', { avatar: g.picture }, [
                ['Name', g.name ? pivotText('name', g.name) : ''],
                ['Gaia ID', g.gaia_id ? pivotText('gaia_id', String(g.gaia_id)) : ''],
                ['Profile edited', plain(g.updated)],
                ['Maps reviews', g.maps_reviews && typeof g.maps_reviews !== 'object' ? link(g.maps_reviews) : ''],
            ])
        );
    }
    const games = [
        ['steam', 'fab fa-steam', 'Steam', (a) => a.profile_url],
        ['xbox', 'fab fa-xbox', 'Xbox', () => null],
        ['roblox', 'fas fa-cube', 'Roblox', (a) => (a.id ? `https://www.roblox.com/users/${a.id}/profile` : null)],
        ['minecraft', 'fas fa-cubes', 'Minecraft', () => null],
    ];
    games.forEach(([key, icon, title, urlOf]) => {
        const a = extras[key];
        if (!a) return;
        out.push(
            oathnetAccount(
                icon,
                title,
                a,
                [
                    ['Username', user(a.username)],
                    ['Display name', plain(a.display_name)],
                    [
                        'ID',
                        a.id || a.uuid ? `<span class="font-mono break-all">${escapeHtml(a.id || a.uuid)}</span>` : '',
                    ],
                    ['Real name', a.real_name ? pivotText('name', a.real_name) : ''],
                    [
                        'Joined',
                        plain(a.joined || (a.created ? new Date(a.created * 1000).toISOString().slice(0, 10) : '')),
                    ],
                    ['Location', a.location ? plain(a.location) : a.country ? countryText(a.country) : ''],
                    ['Bio', plain(a.bio)],
                    ['Gamerscore', plain(a.gamerscore)],
                    ['Discord', plain(a.discord)],
                    [
                        'Earlier names',
                        [...oathnetList(a.old_usernames), ...oathnetList(a.history).map((h) => h.username)]
                            .filter(Boolean)
                            .map(user)
                            .join(' '),
                    ],
                ],
                urlOf(a)
            )
        );
    });
    const sections = [];
    if (out.length)
        sections.push(
            webSection('fa-user', 'Accounts', `<div class="grid md:grid-cols-2 gap-3">${out.join('')}</div>`)
        );
    if (extras.holehe && (extras.holehe.domains || []).length)
        sections.push(
            webSection(
                'fa-at',
                'Registered on',
                `<div class="flex flex-wrap gap-1.5">${extras.holehe.domains.map((d) => `<span class="tag">${escapeHtml(d)}</span>`).join('')}</div><p class="text-xs text-gray-500 mt-2">Sites that say ${escapeHtml(query || 'the email')} has an account (Holehe).</p>`,
                `${extras.holehe.domains.length} sites`
            )
        );
    if (extras.ip_info) {
        const ip = extras.ip_info;
        const flags = ['mobile', 'proxy', 'hosting'].filter((k) => ip[k]).join(', ');
        sections.push(
            webSection(
                'fa-location-dot',
                'IP address',
                [
                    webRow(
                        'Place',
                        [ip.city, ip.regionName, ip.country].some(Boolean)
                            ? `${countryFlag(ip.countryCode || ip.country)} ${plain([ip.city, ip.regionName, ip.country].filter(Boolean).join(', '))}`
                            : ''
                    ),
                    webRow('ISP', plain(ip.isp)),
                    webRow('Organisation', plain(ip.org)),
                    webRow('AS', plain(ip.as)),
                    webRow('Reverse DNS', ip.reverse ? pivotText('domain', ip.reverse) : ''),
                    webRow('Time zone', plain(ip.timezone)),
                    webRow('Kind', plain(flags)),
                ].join('')
            )
        );
    }
    if (extras.subdomains && (extras.subdomains.subdomains || []).length) {
        const subs = extras.subdomains.subdomains;
        sections.push(
            webSection(
                'fa-sitemap',
                'Subdomains seen in stealer logs',
                `<div class="flex flex-wrap gap-1.5">${subs
                    .slice(0, 500)
                    .map((s) => pivotText('domain', s))
                    .join(
                        ' '
                    )}</div>${subs.length > 500 ? `<p class="text-xs text-gray-500 mt-2">and ${subs.length - 500} more</p>` : ''}`,
                `${subs.length}`
            )
        );
    }
    return sections.join('');
}

function renderOathNet(d) {
    if (!d || typeof d !== 'object' || !('query' in d)) return renderValue(d);
    const breaches = d.breaches || { items: [] };
    const credentials = d.credentials || { items: [] };
    const victims = d.victims || { items: [] };
    const victimIds = new Set((victims.items || []).map((v) => v.log_id).filter(Boolean));
    const credsByLog = {};
    const looseCreds = [];
    (credentials.items || []).forEach((c) => {
        if (c.log_id && victimIds.has(c.log_id)) (credsByLog[c.log_id] = credsByLog[c.log_id] || []).push(c);
        else looseCreds.push(c);
    });
    const dbCount = new Set((breaches.items || []).map((i) => i.dbname)).size;
    const lookups = d.lookups || {};
    const left = lookups.is_unlimited
        ? 'Unlimited lookups'
        : lookups.left_today !== undefined
          ? `${Number(lookups.left_today).toLocaleString()} lookups left today`
          : '';
    const notFound = (d.not_found || []).map((n) => OATHNET_EXTRA_NAMES[n] || n);
    // a total, or a dash for a section that wasn't searched (stealer logs by name)
    const count = (section, part) =>
        (d.not_searched || []).includes(section)
            ? '—'
            : `${part.total ?? (part.items || []).length}${part.total_at_least ? '+' : ''}`;
    const empty =
        !(breaches.items || []).length &&
        !(credentials.items || []).length &&
        !(victims.items || []).length &&
        !Object.keys(d.extras || {}).length;
    return `<div class="space-y-4">
        ${
            d.page
                ? ''
                : `<div class="grid grid-cols-2 md:grid-cols-4 gap-3">
            ${stat('Breach records', `${breaches.total ?? (breaches.items || []).length}${breaches.total_at_least ? '+' : ''}`, (breaches.items || []).length ? 'text-red-300' : 'text-white')}
            ${stat('Breaches', dbCount)}
            ${stat('Stolen logins', count('credentials', credentials), (credentials.items || []).length ? 'text-red-300' : 'text-white')}
            ${stat('Infected computers', count('victims', victims), (victims.items || []).length ? 'text-red-300' : 'text-white')}
        </div>`
        }
        ${empty && !d.page ? `<p class="text-gray-400">OathNet has nothing on ${escapeHtml(d.query)}.</p>` : ''}
        ${(d.not_searched || []).length ? '<p class="text-xs text-gray-500">Stealer logs and infected computers have no name field, so a name is searched in breaches only. Search the emails and usernames found here to check them.</p>' : ''}
        ${d.locked ? `<p class="text-xs text-amber-300/90"><i class="fas fa-lock mr-1.5"></i>${escapeHtml(d.locked)} more records are locked on this OathNet plan.</p>` : ''}
        ${(d.problems || []).map((p) => `<p class="text-xs text-amber-300/90"><i class="fas fa-triangle-exclamation mr-1.5"></i>${escapeHtml(p)}</p>`).join('')}
        ${oathnetExtras(d.extras || {}, d.query)}
        ${oathnetBreaches(breaches)}
        ${(victims.items || []).length ? webSection('fa-virus', 'Infected computers', `<div class="space-y-3">${victims.items.map((v) => oathnetVictim(v, credsByLog[v.log_id] || [], d.search_id)).join('')}</div>${oathnetPaging('victims', victims, victims.items.length)}`, 'computers where malware stole saved logins') : ''}
        ${looseCreds.length || credentials.next_cursor ? webSection('fa-key', 'Stolen logins', `${looseCreds.length ? oathnetLogins(looseCreds) : '<p class="text-sm text-gray-500">All shown under their computers above.</p>'}${oathnetPaging('credentials', credentials, (credentials.items || []).length)}`, 'from infostealer logs') : ''}
        ${notFound.length ? `<p class="text-xs text-gray-500">No ${escapeHtml(notFound.join(', '))} account found.</p>` : ''}
        ${left && !d.page ? `<p class="text-xs text-gray-500">${escapeHtml(left)}</p>` : ''}
    </div>`;
}

// A stealer log's files: the tree, the screenshots in it, then a file under it (a picture,
// text, or a button to download a binary file). Each file and the whole log can be downloaded.
const OATHNET_IMAGE_RE = /\.(png|jpe?g|gif|bmp|webp)$/i;

function oathnetFileUrl(logId, fileId, searchId, extra = {}) {
    const params = new URLSearchParams({ ...(searchId ? { search_id: searchId } : {}), ...extra });
    return `/api/oathnet/victims/${encodeURIComponent(logId)}/files/${encodeURIComponent(fileId)}?${params}`;
}

function oathnetDownloadButton(url, filename, label = '') {
    return `<button type="button" class="${label ? 'btn-secondary !py-1 !px-2 text-xs' : 'text-gray-500 hover:text-white px-1'}" title="Download ${escapeAttr(filename)}" data-click="oathnetDownload" data-args="${clickArgs(url, filename)}"><i class="fas fa-download${label ? ' mr-1.5' : ''}"></i>${escapeHtml(label)}</button>`;
}

function oathnetTreeFiles(node, out = []) {
    if (!node) return out;
    if (node.type === 'directory' || (node.children || []).length)
        (node.children || []).forEach((c) => oathnetTreeFiles(c, out));
    else out.push(node);
    return out;
}

function oathnetTree(node, logId, searchId, target, depth = 0) {
    if (!node) return '';
    const children = node.children || [];
    if (node.type === 'directory' || children.length) {
        const inner = children.map((c) => oathnetTree(c, logId, searchId, target, depth + 1)).join('');
        return depth === 0
            ? inner
            : `<details${depth < 2 ? ' open' : ''}><summary class="cursor-pointer text-gray-300 select-none"><i class="fas fa-folder text-gray-500 mr-1.5"></i>${escapeHtml(node.name)}</summary><div class="ml-4">${inner}</div></details>`;
    }
    const size = node.size_bytes
        ? `<span class="text-gray-600 shrink-0">${escapeHtml(fileSize(node.size_bytes))}</span>`
        : '';
    const icon = OATHNET_IMAGE_RE.test(node.name || '') ? 'fa-image' : 'fa-file-lines';
    return `<div class="flex items-center gap-1.5 min-w-0">
        <button type="button" class="text-left text-purple-300 hover:text-white truncate min-w-0" title="${escapeAttr(node.name)}" data-click="oathnetFile" data-args="${clickArgs(logId, node.id, node.name, searchId, target)}"><i class="fas ${icon} text-gray-500 mr-1.5"></i>${escapeHtml(node.name)}</button>
        ${size}${oathnetDownloadButton(oathnetFileUrl(logId, node.id, searchId, { download: 'true', name: node.name }), node.name)}
    </div>`;
}

async function oathnetFiles(logId, searchId, target) {
    const box = document.getElementById(target);
    if (!box) return;
    if (box.dataset.loaded) {
        box.classList.toggle('hidden');
        return;
    }
    box.innerHTML =
        '<p class="text-xs text-gray-500 mt-2"><i class="fas fa-spinner fa-spin mr-1.5"></i>Asking OathNet for the files…</p>';
    try {
        const params = new URLSearchParams(searchId ? { search_id: searchId } : {});
        const response = await fetch(`/api/oathnet/victims/${encodeURIComponent(logId)}?${params}`);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        box.dataset.loaded = '1';
        const files = oathnetTreeFiles(data.tree);
        const shots = files.filter((f) => OATHNET_IMAGE_RE.test(f.name || '')).slice(0, 12);
        const zip = `/api/oathnet/victims/${encodeURIComponent(logId)}/archive?${params}`;
        box.innerHTML = `<div class="mt-2 space-y-3 text-xs">
            <div class="flex flex-wrap items-center gap-3">
                ${oathnetDownloadButton(zip, `oathnet-log-${logId}.zip`, 'Download all (.zip)')}
                <span class="text-gray-500">${escapeHtml(files.length)} files</span>
            </div>
            ${
                shots.length
                    ? `<div class="flex flex-wrap gap-2">${shots
                          .map(
                              (f) =>
                                  `<img src="${escapeAttr(oathnetFileUrl(logId, f.id, searchId))}" alt="" loading="lazy" data-image-view="" data-image-title="${escapeAttr(f.name)}" data-img-error="oathnetImageFailed" class="h-24 max-w-[12rem] object-cover rounded-md border border-gray-800 cursor-zoom-in">`
                          )
                          .join('')}</div>`
                    : ''
            }
            <div class="grid md:grid-cols-[minmax(0,18rem)_minmax(0,1fr)] gap-3">
                <div class="max-h-96 overflow-y-auto space-y-0.5">${oathnetTree(data.tree, logId, searchId, target) || '<p class="text-gray-500">No files.</p>'}</div>
                <div data-oathnet-file class="min-w-0"></div>
            </div>
        </div>`;
    } catch (error) {
        box.innerHTML = `<p class="text-xs text-red-400 mt-2">${escapeHtml(error.message)}</p>`;
    }
}

// A thumbnail whose file wasn't a picture after all
function oathnetImageFailed(img) {
    img.remove();
}

async function oathnetFile(logId, fileId, name, searchId, target) {
    const view = document.querySelector(`#${CSS.escape(target)} [data-oathnet-file]`);
    if (!view) return;
    if (view.dataset.blob) URL.revokeObjectURL(view.dataset.blob);
    delete view.dataset.blob;
    view.innerHTML = `<p class="text-gray-500"><i class="fas fa-spinner fa-spin mr-1.5"></i>${escapeHtml(name)}</p>`;
    const download = oathnetDownloadButton(
        oathnetFileUrl(logId, fileId, searchId, { download: 'true', name }),
        name,
        'Download'
    );
    const head = `<div class="flex items-center justify-between gap-3 mb-1"><span class="text-gray-400 font-mono break-all">${escapeHtml(name)}</span>${download}</div>`;
    try {
        const response = await fetch(oathnetFileUrl(logId, fileId, searchId));
        const type = response.headers.get('content-type') || '';
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            throw new Error(data.detail || `HTTP ${response.status}`);
        }
        if (type.startsWith('image/')) {
            const url = URL.createObjectURL(await response.blob());
            view.dataset.blob = url;
            view.innerHTML = `${head}<img src="${escapeAttr(url)}" alt="" data-image-view="" data-image-title="${escapeAttr(name)}" class="max-w-full max-h-[32rem] rounded-md border border-gray-800 cursor-zoom-in">`;
        } else if (type.startsWith('application/json')) {
            view.innerHTML = `${head}<p class="text-gray-400">Not text or a picture, so it isn't shown here: download it to open it.</p>`;
        } else {
            const text = await response.text();
            view.innerHTML = `${head}<pre class="text-xs text-gray-200 whitespace-pre-wrap break-words max-h-96 overflow-y-auto bg-gray-950 border border-gray-800 rounded-md p-2">${pivotInText(text.slice(0, 200000))}${text.length > 200000 ? '\n…' : ''}</pre>`;
        }
    } catch (error) {
        view.innerHTML = `${head}<p class="text-red-400">${escapeHtml(error.message)}</p>`;
    }
}

// A file (or the whole log as a zip) saved to disk; OathNet's refusal said, not saved as the file
async function oathnetDownload(url, filename) {
    const button = this;
    const before = button.innerHTML;
    button.disabled = true;
    button.innerHTML = `<i class="fas fa-spinner fa-spin${button.textContent.trim() ? ' mr-1.5' : ''}"></i>${button.textContent.trim() ? 'Downloading' : ''}`;
    try {
        const response = await fetch(url);
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            throw new Error(data.detail || `HTTP ${response.status}`);
        }
        const link = document.createElement('a');
        link.href = URL.createObjectURL(await response.blob());
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    } catch (error) {
        showTemporaryNotification(`Download failed: ${error.message}`, 'error');
    } finally {
        button.disabled = false;
        button.innerHTML = before;
    }
}

registerActions({ accountsShow, imageLoadFailed, oathnetFiles, oathnetFile, oathnetDownload, oathnetImageFailed });
