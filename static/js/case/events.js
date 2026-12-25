// Investigation page: the Timeline tab, the dates inside results.

// ----------------- TIMELINE: DATES INSIDE RESULTS -----------------

const eventState = { loaded: false, events: [], shown: 300 };

function setupEventsPanel() {
    const rerender = () => {
        eventState.shown = 300;
        renderEvents();
    };
    document.getElementById('eventSearchInput').addEventListener('input', debounce(rerender, 150));
    document.getElementById('eventModuleSelect').addEventListener('change', rerender);
    document.getElementById('eventSortSelect').addEventListener('change', rerender);
    document.getElementById('eventsList').addEventListener('click', (e) => {
        if (e.target.closest('[data-events-more]')) {
            eventState.shown += 500;
            renderEvents();
            return;
        }
        const open = e.target.closest('[data-open-result]');
        if (!open) return;
        e.preventDefault();
        history.replaceState(null, '', `#result-${encodeURIComponent(open.dataset.openResult)}`);
        openLinkedResult();
    });
}

async function loadEvents() {
    const list = document.getElementById('eventsList');
    list.innerHTML =
        '<p class="text-gray-400"><i class="fas fa-spinner fa-spin mr-2"></i>Reading the dates in the results…</p>';
    try {
        const response = await fetch(`/api/investigations/${investigationId}/events`);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
        eventState.events = data.events || [];
        eventState.loaded = true;
        document.getElementById('eventsCountBadge').textContent = eventState.events.length || '';
        const counts = {};
        eventState.events.forEach((e) => (counts[e.service] = (counts[e.service] || 0) + 1));
        const select = document.getElementById('eventModuleSelect');
        const chosen = select.value;
        select.innerHTML =
            '<option value="all">All modules</option>' +
            Object.keys(counts)
                .sort()
                .map(
                    (m) => `<option value="${escapeAttr(m)}">${escapeHtml(moduleInfo(m).name)} (${counts[m]})</option>`
                )
                .join('');
        if (counts[chosen]) select.value = chosen;
        renderEvents();
    } catch (e) {
        list.innerHTML = `<p class="text-red-400 text-sm">Failed to load the timeline: ${escapeHtml(e.message)}</p>`;
    }
}

function filteredEvents() {
    const search = document.getElementById('eventSearchInput').value.toLowerCase().trim();
    const service = document.getElementById('eventModuleSelect').value;
    const list = eventState.events.filter((e) => {
        if (service !== 'all' && e.service !== service) return false;
        if (!search) return true;
        return [e.label, e.section, e.context && e.context.value, e.target, moduleInfo(e.service).name, e.date, e.end]
            .join(' ')
            .toLowerCase()
            .includes(search);
    });
    if (document.getElementById('eventSortSelect').value === 'oldest')
        list.sort((a, b) => a.date.localeCompare(b.date) || (a.end || '').localeCompare(b.end || ''));
    return list;
}

function renderEvents() {
    const list = document.getElementById('eventsList');
    if (!eventState.events.length) {
        list.innerHTML = `<div class="text-center py-12 bg-gray-900 border border-gray-800 rounded-lg">
            <p class="text-gray-300 font-medium mb-1">No dates found in the results yet</p>
            <p class="text-gray-500 text-sm max-w-md mx-auto">Lookups that return creation dates, WHOIS records, leaks or messages fill this in.
                Dates you give when adding something manually are shown here too.</p></div>`;
        return;
    }
    const events = filteredEvents();
    if (!events.length) {
        list.innerHTML = '<p class="text-gray-500 text-sm">Nothing matches the filter.</p>';
        return;
    }
    const oldest = document.getElementById('eventSortSelect').value === 'oldest';
    let lastYear = null;
    const rows = events.slice(0, eventState.shown).map((e) => {
        const year = (oldest ? e.date : e.end || e.date).slice(0, 4);
        const heading =
            year !== lastYear
                ? `<h3 class="text-xs font-semibold uppercase tracking-wider text-gray-500 pt-4 pb-1">${escapeHtml(year)}</h3>`
                : '';
        lastYear = year;
        return heading + eventRow(e);
    });
    const left = events.length - eventState.shown;
    list.innerHTML =
        rows.join('') +
        (left > 0
            ? `<div class="text-center mt-4"><button type="button" data-events-more class="text-sm text-purple-300 hover:text-white">Show more (${left.toLocaleString()} left)</button></div>`
            : '');
}

function eventRow(e) {
    const info = moduleInfo(e.service);
    const when = e.count
        ? `${eventDateText(e.date, e.precision === 'time' ? 'day' : e.precision)} – ${eventDateText(e.end, e.end_precision === 'time' ? 'day' : e.end_precision)}`
        : eventDateText(e.date, e.precision);
    const upcoming = (e.end || e.date) > new Date().toISOString().slice(0, 19);
    const what = e.count
        ? `<span><b class="text-white">${e.count.toLocaleString()}</b> dates · ${escapeHtml(e.section ? `${e.section} · ${e.label}` : e.label)}</span>`
        : e.manual
          ? `<span class="text-white">${escapeHtml(e.label)}</span>`
          : `<span>${escapeHtml(e.label)}${e.section ? ` <span class="text-gray-500">in ${escapeHtml(e.section)}</span>` : ''}</span>`;
    return `
        <div class="flex items-start gap-3 bg-gray-900 border border-gray-800 rounded-lg px-3 py-2">
            <div class="w-56 shrink-0 text-xs text-gray-300 font-mono pt-0.5">${escapeHtml(when)}</div>
            <div class="min-w-0 flex-1">
                <div class="text-sm text-gray-300 flex flex-wrap items-center gap-2">
                    ${e.context ? pivotField(e.context.key, e.context.value) : ''}${what}
                    ${e.count ? '<span class="text-[10px] uppercase px-1.5 py-0.5 rounded bg-gray-800 text-gray-400 border border-gray-700" title="Many dates from one list, shown as their first and last">series</span>' : ''}
                    ${upcoming ? '<span class="text-[10px] uppercase px-1.5 py-0.5 rounded bg-blue-950/80 text-blue-300 border border-blue-800/60">upcoming</span>' : ''}
                </div>
                <div class="text-[11px] text-gray-500 mt-0.5 truncate">${escapeHtml(info.name)}${e.method ? ` · ${escapeHtml(methodLabel(e.method))}` : ''}${e.target && e.target !== e.label ? ` · ${escapeHtml(e.target)}` : ''}</div>
            </div>
            <a href="#result-${encodeURIComponent(e.result_id)}" data-open-result="${escapeAttr(e.result_id)}" class="text-xs text-purple-300 hover:text-white shrink-0 pt-0.5">Open result</a>
        </div>`;
}
