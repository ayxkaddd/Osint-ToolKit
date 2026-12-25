// Saved results: Email and Phone accounts (the pages' view too), breaches and Email finder.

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
// The sites an email address is registered on (services/email_accounts/), also the page's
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
                    ${open ? `<a href="${escapeAttr(open)}" target="_blank" rel="noopener noreferrer" class="text-gray-500 hover:text-white shrink-0" title="${escapeAttr(a.url)}"><i class="fas fa-arrow-up-right-from-square text-[10px]"></i></a>${proofButton(a.url, a.name)}` : ''}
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
