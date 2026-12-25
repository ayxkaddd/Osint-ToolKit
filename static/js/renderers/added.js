// Saved results: what was added by hand, a phone number's and an IP address's details.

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
