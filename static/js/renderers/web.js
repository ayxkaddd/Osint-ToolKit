// Saved results: payment links, share links and a website's contacts.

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
                        <a href="${escapeAttr(safeUrl(a.url))}" target="_blank" rel="noopener noreferrer" class="ml-auto text-gray-500 hover:text-purple-300" title="Open the profile"><i class="fas fa-up-right-from-square"></i></a>${proofButton(a.url, a.site || a.name || '')}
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
