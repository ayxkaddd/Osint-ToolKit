// Saved results: WHOIS, web fingerprints and DNS recon.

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
