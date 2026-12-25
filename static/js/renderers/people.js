// Saved results: username search, HLR, GitFive, VK, OSINT Industries, Cavalier, web search,
// face search and Funstat.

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
