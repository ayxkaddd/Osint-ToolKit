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
