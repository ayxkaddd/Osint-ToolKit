// The selected node's panel: what is known of it, its records, links and actions.
// Mixed into GraphView (view.js).
import { faIcon } from '../lib/icons.js';
import { LEAD_NAMES, LINK_NAMES } from './leads.js';
import { CARD_KINDS, FACT_KINDS, cardColor, typeColor } from './style.js';
import { cardName, esc, flagText, lookupTitle, typeName } from './view.js';

export const panelling = {
    // -----------------------------------------------------------------------
    // Side panel
    // -----------------------------------------------------------------------
    closePanel() {
        this.panel.classList.add('hidden');
        this.panelNode = null;
        this.fitTimes();
    },

    async openPanel(node) {
        const id = node.id();
        this.panelNode = id;
        this.panel.classList.remove('hidden');
        this.fitTimes();
        this.panel.innerHTML = this.panelFrame(node.data(), '<p class="text-sm text-gray-500">Loading…</p>');
        let details;
        if (node.data('kind') === 'manual') details = { node: node.data() };
        else
            try {
                details = await this.api('graph/node', { node: id });
            } catch (error) {
                details = { node: node.data(), error: error.message };
            }
        if (this.panelNode !== id) return;
        this.panelDetails = details;
        this.panel.innerHTML = this.panelFrame(details.node, this.panelBody(details));
        this.panel.querySelector('[data-panel-retry]')?.addEventListener('click', () => this.openPanel(node));
    },

    panelFrame(d, body) {
        let kind = '';
        let title = '';
        if (d.kind === 'identifier') {
            kind = typeName(d.type);
            title = d.display || d.value;
        } else if (d.kind === 'lookup') {
            kind = 'Lookup';
            title = lookupTitle(d);
        } else if (d.kind === 'group') {
            kind = d.section ? `Section · ${lookupTitle(d)}` : 'Group';
            title = d.label;
        } else if (d.kind === 'card') {
            kind = cardName(d.card);
            title = d.title;
        } else if (d.kind === 'fact') {
            kind = `${d.name} · shared`;
            title = d.label;
        } else if (d.kind === 'manual') {
            kind = `${typeName(d.type)} · yours`;
            title = d.label;
        }
        return `
            <div class="flex items-start justify-between gap-3 px-5 py-4 border-b border-gray-800">
                <div class="min-w-0">
                    <div class="text-xs text-gray-400">${esc(kind)}</div>
                    <div class="text-white font-semibold break-all mt-0.5">${esc(title)}</div>
                </div>
                <div class="flex items-center gap-2 shrink-0">
                    ${this.panelToggle(d)}
                    ${d.kind === 'identifier' ? '<button type="button" data-panel-menu class="text-gray-400 hover:text-white" aria-label="More" title="Look up, assess, note"><i class="fas fa-ellipsis w-5 text-[17px] text-center" aria-hidden="true"></i></button>' : ''}
                    <button type="button" data-panel-close class="text-gray-400 hover:text-white" aria-label="Close"><i class="fas fa-xmark w-5 text-[17px] text-center" aria-hidden="true"></i></button>
                </div>
            </div>
            <div class="flex-1 overflow-y-auto custom-scrollbar px-5 py-4 space-y-5 text-sm">${body}</div>`;
    },

    // Open or fold what is under the node, from its panel
    panelToggle(d) {
        const node = this.cy.getElementById(d.id);
        if (!node.length || !['identifier', 'card', 'lookup', 'group'].includes(node.data('kind'))) return '';
        const open = node.data('open') && node.outgoers('node').length;
        const hidden = node.data('kind') === 'group' ? node.data('count') : node.data('hidden');
        if (!open && !hidden) return '';
        const title = open ? 'Fold what is under it' : `Show the ${hidden} under it`;
        return `<button type="button" data-panel-toggle class="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-gray-800 text-xs text-gray-300 hover:text-white hover:border-purple-500" title="${window.escapeAttr(title)}"><i class="${faIcon(open ? 'compress' : 'expand')} w-3.5 text-[12px] text-center" aria-hidden="true"></i>${open ? 'Fold' : `+${esc(hidden)}`}</button>`;
    },

    panelBody(details) {
        if (details.error)
            return `<p class="text-red-400">Could not load the details (${esc(details.error)}).</p>
                <button type="button" class="btn-secondary" data-panel-retry>Try again</button>`;
        const d = details.node;
        const section = (heading, inner) =>
            inner
                ? `<section><h3 class="text-[11px] uppercase tracking-wider text-gray-500 mb-2">${esc(heading)}</h3>${inner}</section>`
                : '';
        const resultHref = (lookup) =>
            `/api/investigations/${encodeURIComponent(this.investigationId)}/view#result-${encodeURIComponent(lookup.result_id)}`;
        // a card or identifier in a list: opens what it is folded in and goes to it
        const nodeRow = (x) => {
            const isCard = x.kind === 'card';
            const color = isCard ? cardColor(x.card) : typeColor(x.type);
            const icon = isCard ? CARD_KINDS[x.card]?.icon || 'file-lines' : 'circle';
            const main = isCard ? x.title : x.display || x.value;
            const sub = isCard ? [x.subtitle, x.date].filter(Boolean).join(' · ') : typeName(x.type);
            return `
            <button type="button" data-reveal-node="${window.escapeAttr(x.id)}" class="w-full flex items-center gap-2 py-1 text-left hover:text-purple-300">
                <i class="${faIcon(window.escapeAttr(icon))} w-4 shrink-0 text-[14px] text-center" style="color:${esc(color)}" aria-hidden="true"></i>
                <span class="min-w-0 flex-1">
                    <span class="block truncate text-gray-200">${esc(main)}${isCard && x.flags?.includes('password') ? ' <span class="text-red-300 text-xs">password</span>' : ''}</span>
                    ${sub ? `<span class="block truncate text-xs text-gray-500">${esc(sub)}</span>` : ''}
                </span>
            </button>`;
        };
        // what each site shows of a phone, an email or a name
        const partRows = (parts) =>
            (parts || [])
                .map(
                    (p) =>
                        `<div class="flex justify-between gap-3 text-xs py-0.5"><span class="text-gray-400 truncate">${esc(p.title)}</span><span class="font-mono text-gray-200 break-all">${esc(p.text)}</span></div>`
                )
                .join('');
        const lookupRow = (lookup) => `
            <div class="flex items-center gap-2 py-1">
                <button type="button" data-focus-node="${window.escapeAttr(lookup.id)}" class="min-w-0 flex-1 text-left hover:text-purple-300">
                    <span class="block truncate text-gray-200">${esc(lookupTitle(lookup))}${lookup.rerun ? ` <span class="text-amber-300 text-xs">×${lookup.runs.length}</span>` : ''}</span>
                    <span class="block truncate text-xs text-gray-500">${esc(lookup.target || '')} · ${esc(window.fmtDateTime?.(lookup.timestamp) || lookup.timestamp || '')}</span>
                </button>
                <a href="${window.escapeAttr(resultHref(lookup))}" class="text-gray-500 hover:text-purple-300 shrink-0" title="Open the result"><i class="fas fa-arrow-up-right-from-square w-4 text-[14px] text-center" aria-hidden="true"></i></a>
            </div>`;

        if (d.kind === 'identifier') {
            const status = { confirmed: 'Confirmed', important: 'Important', false_positive: 'False positive' }[
                d.status
            ];
            const picture = d.image
                ? `<img src="${window.escapeAttr(window.safeUrl(d.image))}" alt="" referrerpolicy="no-referrer" data-img-error="hideImage" class="w-24 h-24 rounded-lg object-cover">`
                : '';
            const elsewhere = (details.elsewhere || [])
                .map(
                    (place) =>
                        `<a class="block py-1 text-purple-300 hover:text-white truncate" href="/api/investigations/${encodeURIComponent(place.investigation_id)}/view?identifier=${encodeURIComponent(d.value)}#identifiers">${esc(place.name)}</a>`
                )
                .join('');
            return [
                picture,
                // the chip's lookups are attached under the result that found it, as from the node's menu
                `<div>${window.pivotChip(d.type, d.value, d.display || d.value).replace('<button ', `<button data-pivot-parent="${window.escapeAttr(this.parentResultFor(this.cy.getElementById(d.id)) || '')}" `)}</div>`,
                status || d.note
                    ? `<div class="space-y-1">${status ? `<div class="text-purple-300">${esc(status)}</div>` : ''}${d.note ? `<div class="text-gray-300 whitespace-pre-line">${esc(d.note)}</div>` : ''}</div>`
                    : '',
                this.leadBlock(d),
                this.linkBlock(details.link, { section, nodeRow }),
                section('Sites that show a part of it', partRows(details.fits)),
                this.personBlock(d.id, { section, nodeRow }),
                section('In these records', (details.cards || []).map(nodeRow).join('')),
                section('Looked up with', (details.searched_in || []).map(lookupRow).join('')),
                section('Found by', (details.found_in || []).map(lookupRow).join('')),
                section('Also in other cases', elsewhere),
                d.first_seen
                    ? `<p class="text-xs text-gray-500">First seen ${esc(window.fmtDateTime?.(d.first_seen) || d.first_seen)}${d.last_seen && d.last_seen !== d.first_seen ? `, last seen ${esc(window.fmtDateTime?.(d.last_seen) || d.last_seen)}` : ''}</p>`
                    : '',
            ].join('');
        }
        if (d.kind === 'lookup') {
            const runs = (d.runs || [])
                .map(
                    (run, i) => `
                <div class="flex items-center justify-between gap-2 py-1">
                    <span class="text-gray-300">${esc(window.fmtDateTime?.(run.timestamp) || run.timestamp || '')}${i === 0 ? ' <span class="text-xs text-gray-500">latest</span>' : ''}${run.partial ? ' <span class="text-xs text-amber-300">incomplete</span>' : ''}</span>
                    <a href="${window.escapeAttr(resultHref(run))}" class="text-gray-500 hover:text-purple-300" title="Open this run"><i class="fas fa-arrow-up-right-from-square w-4 text-[14px] text-center" aria-hidden="true"></i></a>
                </div>`
                )
                .join('');
            return [
                d.target ? `<div class="text-gray-300 break-all">${esc(d.target)}</div>` : '',
                d.summary ? `<div class="text-gray-400">${esc(d.summary)}</div>` : '',
                `<div class="text-gray-400">${esc(d.found)} identifiers found</div>`,
                d.rerun
                    ? `<p class="text-xs text-amber-300/90">Run ${esc(d.runs.length)} times on the same ${d.runs.length > 1 ? 'identifiers' : 'identifier'}: one node, with what every run found.</p>`
                    : '',
                section(d.rerun ? 'Runs' : 'Run', runs),
                details.parent ? section('Follow-up of', lookupRow(details.parent)) : '',
            ].join('');
        }
        if (d.kind === 'manual') {
            const picture = d.picture
                ? `<img src="${window.escapeAttr(d.picture)}" alt="" data-img-error="hideImage" class="w-24 h-24 rounded-lg object-cover">`
                : '';
            const link = d.url && window.safeUrl(d.url);
            return [
                picture,
                d.note ? `<div class="text-gray-300 whitespace-pre-line break-words">${esc(d.note)}</div>` : '',
                link
                    ? `<a href="${window.escapeAttr(link)}" target="_blank" rel="noopener noreferrer" class="block text-purple-300 hover:text-white break-all">${esc(d.url)}</a>`
                    : '',
                `<div class="flex flex-wrap gap-2">
                    <button type="button" data-panel-edit class="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 border border-gray-700 rounded-lg text-xs text-gray-200"><i class="fas fa-pencil-alt mr-1.5"></i>Edit</button>
                    ${this.canAddToCase(d.id) ? '<button type="button" data-panel-add-to-case class="px-3 py-1.5 bg-purple-700 hover:bg-purple-600 rounded-lg text-xs text-white"><i class="fas fa-plus-circle mr-1.5"></i>Add to the investigation</button>' : ''}
                </div>`,
                d.type in (window.ENTITY_LABELS || {}) && !this.canAddToCase(d.id)
                    ? `<p class="text-xs text-gray-500">Masked or partial: it can't be looked up or added to the investigation as ${esc(typeName(d.type).toLowerCase())}.</p>`
                    : '',
                '<p class="text-xs text-gray-500">Added by you in the graph. It is only in this graph until you add it to the investigation.</p>',
            ].join('');
        }
        if (d.kind === 'card') return this.cardPanel(details, { section, nodeRow, lookupRow });
        const evidence = d.link
            ? `<p class="text-xs text-gray-400"><span class="${d.link === 'weak' ? 'text-amber-300' : 'text-gray-200'}">${esc(LINK_NAMES[d.link])}.</span> ${esc(d.why || '')}</p>`
            : '';
        if (d.kind === 'fact' && d.parts) {
            return [
                evidence,
                section('What each shows', partRows(d.parts)),
                section('Records', (details.cards || []).map(nodeRow).join('')),
            ].join('');
        }
        if (d.kind === 'fact') {
            return [
                `<p class="text-gray-300">The same ${esc(d.name.toLowerCase())} is in ${esc(d.count)} records.</p>`,
                evidence,
                section('Records', (details.cards || []).map(nodeRow).join('')),
            ].join('');
        }
        if (d.kind === 'group') {
            const more =
                d.count > (details.members || []).length
                    ? `<p class="text-xs text-gray-500">and ${esc(d.count - details.members.length)} more</p>`
                    : '';
            return [
                `<div class="text-gray-300">${esc(d.count)} ${d.card ? 'records' : 'identifiers'}${d.open ? '' : ', folded'}.</div>`,
                details.owner ? section('Under', nodeRow(details.owner)) : '',
                // why a group of domains is likely one owner's (the NS page's reasons)
                section(
                    'Why together',
                    (d.reasons || [])
                        .map(
                            ([label, value]) =>
                                `<div class="text-xs py-0.5"><span class="text-gray-400">${esc(label)}</span> <span class="text-gray-200 break-all">${esc(value)}</span></div>`
                        )
                        .join('')
                ),
                section('In it', (details.members || []).map(nodeRow).join('') + more),
            ].join('');
        }
        return '';
    },

    // Where the identifier is as a lead, and what to do with it: look it up, or settle it
    leadBlock(d) {
        const mark = this.state.data.leads?.[d.id] || null;
        const lead = this.leadOf(d.id, d.lead);
        const small = (attrs, icon, text, on = false) =>
            `<button type="button" ${attrs} class="inline-flex items-center gap-1 px-2 py-1 rounded-md border text-xs ${on ? 'border-purple-500 text-purple-200 bg-purple-900/40' : 'border-gray-800 text-gray-300 hover:text-white hover:border-purple-500'}"><i class="${faIcon(icon)} w-3.5 text-[12px] text-center" aria-hidden="true"></i>${esc(text)}</button>`;
        const says =
            lead === 'open'
                ? `<span class="text-amber-300">${LEAD_NAMES.open}</span>${d.lead_why ? `<span class="text-gray-400"> · ${esc(d.lead_why)}</span>` : ''}`
                : lead === 'dead_end'
                  ? `<span class="text-gray-300">Dead end</span><span class="text-gray-500"> · ${mark ? 'you marked it' : 'looked up, nothing found'}</span>`
                  : lead === 'done'
                    ? `<span class="text-gray-300">${mark ? 'Checked' : 'Looked up'}</span><span class="text-gray-500"> · ${mark ? 'you marked it' : 'see what it found below'}</span>`
                    : '<span class="text-gray-500">No module looks this up</span>';
        return `
            <div class="rounded-lg border border-gray-800 bg-gray-900 px-3 py-2 space-y-2">
                <div class="text-xs">${says}</div>
                <div class="flex flex-wrap gap-1.5">
                    ${small('data-lead-lookup', 'search', 'Look up')}
                    ${small(`data-lead-mark="${mark === 'done' ? '' : 'done'}"`, 'check-double', 'Checked', mark === 'done')}
                    ${small(`data-lead-mark="${mark === 'dead_end' ? '' : 'dead_end'}"`, 'ban', 'Dead end', lead === 'dead_end')}
                </div>
            </div>`;
    },

    // How much this identifier being in several records says about them being one person's
    linkBlock(link, { section, nodeRow }) {
        if (!link) return '';
        const color = { strong: 'text-emerald-300', fair: 'text-amber-300', weak: 'text-red-300' }[link.level];
        return section(
            'How strong a link',
            `<div class="space-y-2">
                <div class="${color} font-semibold">${esc(LINK_NAMES[link.level])}</div>
                <p class="text-xs text-gray-400">${esc(link.why)}</p>
                ${link.also?.length ? `<div><div class="text-xs text-gray-500 mb-1">The same records are also linked by</div>${link.also.map(nodeRow).join('')}</div>` : ''}
                <button type="button" data-leave-out class="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-gray-800 text-xs text-gray-300 hover:text-white hover:border-red-500" title="Mark it a false positive: it is left out of the graph and links nothing (Ctrl+Z puts it back)"><i class="fas fa-link-slash w-3.5 text-[12px] text-center" aria-hidden="true"></i>Not the same person: leave it out</button>
            </div>`
        );
    },

    // A card's panel: everything the record says, what it holds (to look up further), where
    // it was found
    cardPanel(details, { section, nodeRow, lookupRow }) {
        const d = details.node;
        const parentResult = d.runs?.[0]?.result_id || '';
        // the chips' lookups are attached under the result the card came from
        const attach = (html) =>
            html.replaceAll('<button ', `<button data-pivot-parent="${window.escapeAttr(parentResult)}" `);
        const cell = (label, value) => {
            const chip = window.pivotField(label, value);
            return chip === esc(value) ? window.pivotInText(value) : chip;
        };
        const picture = d.picture
            ? `<img src="${window.escapeAttr(window.safeUrl(d.picture))}" alt="" referrerpolicy="no-referrer" data-img-error="hideImage" class="w-24 h-24 rounded-lg object-cover shrink-0">`
            : '';
        const link = d.url && window.safeUrl(d.url);
        const head = `
            <div class="flex items-center gap-3">
                ${picture}
                <div class="min-w-0 space-y-0.5">
                    ${d.subtitle ? `<div class="text-gray-200 break-words">${esc(d.subtitle)}</div>` : ''}
                    ${d.date ? `<div class="text-xs text-gray-500">${esc(d.date)}</div>` : ''}
                    ${link ? `<a href="${window.escapeAttr(link)}" target="_blank" rel="noopener noreferrer" class="block text-xs text-purple-300 hover:text-white break-all">${esc(d.url)}</a>${window.proofButton(d.url, d.name || '', parentResult)}` : ''}
                </div>
            </div>`;
        const leaked =
            d.card === 'breach' && d.flags.length
                ? `<div class="flex items-center gap-2 text-red-300"><i class="fas fa-key w-4 text-[14px] text-center" aria-hidden="true"></i>Leaked: ${esc(flagText(d.flags))}</div>`
                : '';
        const facts = d.facts.length
            ? `<dl class="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-x-3 gap-y-1.5 text-xs">${d.facts
                  .map(
                      ([label, value]) =>
                          `<dt class="text-gray-500 break-words">${esc(label)}</dt><dd class="text-gray-200 break-words">${cell(label, value)}</dd>`
                  )
                  .join('')}</dl>`
            : '';
        // the ones on its card: they can be put on the graph on their own
        const chipIds = new Set((d.chips || []).map((c) => c.id));
        const holds = (details.exposed || [])
            .map(
                (x) => `
                <div class="flex items-center gap-2 py-0.5">
                    <span class="min-w-0 flex-1">${attach(window.pivotChip(x.type, x.value, x.display))}</span>
                    ${
                        chipIds.has(x.id)
                            ? `<button type="button" data-pull-out="${window.escapeAttr(x.id)}" class="text-gray-500 hover:text-purple-300 shrink-0" title="Put it on the graph on its own" aria-label="Put it on the graph on its own"><i class="fas fa-arrow-up-right-from-square w-4 text-[14px] text-center" aria-hidden="true"></i></button>`
                            : `<button type="button" data-reveal-node="${window.escapeAttr(x.id)}" class="text-gray-500 hover:text-purple-300 shrink-0" title="Show it on the graph" aria-label="Show it on the graph"><i class="fas fa-crosshairs w-4 text-[14px] text-center" aria-hidden="true"></i></button>`
                    }
                </div>`
            )
            .join('');
        // the card's own identifiers (an account's address, an ID): to look up further too
        const exposedKeys = new Set((details.exposed || []).map((x) => `${x.type}:${x.value}`));
        const own = (details.identifiers || [])
            .filter((x) => !exposedKeys.has(`${x.type}:${x.value}`))
            .map((x) => `<div class="py-0.5">${attach(window.pivotChip(x.type, x.value))}</div>`)
            .join('');
        const shared = (d.traits || [])
            .filter((t) => t.shared)
            .map(
                (t) => `
                <button type="button" data-reveal-node="${window.escapeAttr(t.id)}" class="w-full flex items-center gap-2 py-1 text-left hover:text-purple-300">
                    <i class="${faIcon(window.escapeAttr(FACT_KINDS[t.kind]?.icon || 'link'))} w-4 shrink-0 text-[14px] text-center" style="color:${esc(FACT_KINDS[t.kind]?.color || '#fbbf24')}" aria-hidden="true"></i>
                    <span class="truncate text-gray-200">${esc(FACT_KINDS[t.kind]?.label || t.kind)} · ${esc(t.shown)}</span>
                </button>`
            )
            .join('');
        const elsewhere = (details.elsewhere || [])
            .map(
                (place) =>
                    `<a class="block py-1 text-purple-300 hover:text-white truncate" href="/api/investigations/${encodeURIComponent(place.investigation_id)}/view#graph">${esc(place.name)}</a>`
            )
            .join('');
        // its fields as nodes of their own (edit.js)
        const addFields = this.fieldChoices(d, details).some((c) => !c.why)
            ? '<button type="button" data-panel-add-fields class="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 border border-gray-700 rounded-lg text-xs text-gray-200"><i class="fas fa-plus mr-1.5" aria-hidden="true"></i>Add fields to the graph</button>'
            : '';
        return [
            head,
            leaked,
            this.personBlock(d.id, { section, nodeRow }),
            facts,
            addFields,
            section('Its identifiers', own),
            section('What it holds', holds),
            section('Shares with other records', shared),
            section('Found for', (details.subject || []).map(nodeRow).join('')),
            section('Found by', (details.lookups || []).map(lookupRow).join('')),
            section('Also in other cases', elsewhere),
        ].join('');
    },
};
