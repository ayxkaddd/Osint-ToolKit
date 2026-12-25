let modules = [];

// The cards are drawn from the last answer right away, then corrected if the server's differs.
// It only holds names, icons and setting labels, never setting values.
const RESOURCES_CACHE_KEY = 'dashboard_resources';

function readResourcesCache() {
    try {
        return localStorage.getItem(RESOURCES_CACHE_KEY);
    } catch {
        return null;
    }
}

function writeResourcesCache(text) {
    try {
        localStorage.setItem(RESOURCES_CACHE_KEY, text);
    } catch {
        // Storage blocked or full: the page just loads from the server next time
    }
}

// Favicons come through the toolkit's own icon cache, so they only leave the network once
function resourceIcon(resource) {
    try {
        return `/api/oi/icon/${encodeURIComponent(new URL(resource.url).hostname)}`;
    } catch {
        return safeUrl(resource.favicon);
    }
}

// External resources, grouped by what they're for
const RESOURCE_CATEGORIES = [
    ['breaches', 'Breaches and leaks'],
    ['accounts', 'Accounts and usernames'],
    ['domains', 'Domains, DNS and websites'],
    ['infrastructure', 'IPs and infrastructure'],
    ['images', 'Images and faces'],
    ['telegram', 'Telegram'],
    ['companies', 'Companies, people and vehicles'],
    ['crypto', 'Crypto'],
    ['archives', 'Archives'],
    ['other', 'Other'],
];
const RESOURCE_COST = {
    free: ['free', 'bg-emerald-900/50 text-emerald-300'],
    freemium: ['free tier', 'bg-sky-900/50 text-sky-300'],
    paid: ['paid', 'bg-yellow-900/60 text-yellow-300'],
};
let externalResources = [];
const resourceFilter = { category: '', q: '' };

function resourceMatches(resource) {
    if (resourceFilter.category && (resource.category || 'other') !== resourceFilter.category) return false;
    const q = resourceFilter.q.toLowerCase();
    if (!q) return true;
    const types = (resource.types || []).map((t) => window.ENTITY_LABELS[t] || t);
    return [resource.name, resource.description, resource.url, ...types].join(' ').toLowerCase().includes(q);
}

// One line each; what the site is for and the identifiers it takes are in the tooltip
function resourceRow(resource) {
    const cost = RESOURCE_COST[resource.cost];
    const types = (resource.types || []).map((t) => window.ENTITY_LABELS[t] || t).join(', ');
    return `
        <a href="${escapeAttr(safeUrl(resource.url))}" target="_blank" rel="noopener noreferrer"
           title="${escapeAttr([resource.description, types && `Takes: ${types}`].filter(Boolean).join('\n'))}"
           class="bg-gray-900 border border-gray-800 hover:border-gray-600 rounded-lg px-3 py-2 flex items-center gap-3 transition-colors">
            <img src="${escapeAttr(resourceIcon(resource))}" alt="" loading="lazy" class="w-5 h-5 rounded shrink-0" data-img-error="siteIconFailed">
            <span class="text-sm text-white truncate">${escapeHtml(resource.name)}</span>
            ${cost ? `<span class="ml-auto shrink-0 text-[10px] px-1.5 py-0.5 rounded ${cost[1]}">${cost[0]}</span>` : ''}
        </a>`;
}

function renderExternalResources() {
    const counts = {};
    externalResources.forEach((r) => (counts[r.category || 'other'] = (counts[r.category || 'other'] || 0) + 1));
    document.getElementById('resourcesFacets').innerHTML = [
        `<button type="button" data-resource-category="" class="facet ${resourceFilter.category ? '' : 'active'}">All <span>${externalResources.length}</span></button>`,
        ...RESOURCE_CATEGORIES.filter(([id]) => counts[id]).map(
            ([id, label]) =>
                `<button type="button" data-resource-category="${id}" class="facet ${resourceFilter.category === id ? 'active' : ''}">${escapeHtml(label)} <span>${counts[id]}</span></button>`
        ),
    ].join('');

    const shown = externalResources.filter(resourceMatches);
    document.getElementById('resourcesCount').textContent =
        shown.length === externalResources.length
            ? `(${shown.length})`
            : `(${shown.length} of ${externalResources.length})`;
    const sections = RESOURCE_CATEGORIES.map(([id, label]) => {
        const items = shown.filter((r) => (r.category || 'other') === id);
        if (!items.length) return '';
        return `
            <section>
                <h3 class="text-xs font-semibold uppercase tracking-wider text-gray-500 mb-2">${escapeHtml(label)}</h3>
                <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2">${items.map(resourceRow).join('')}</div>
            </section>`;
    }).join('');
    document.getElementById('resourcesList').innerHTML =
        sections || '<p class="text-sm text-gray-500">Nothing matches the filter.</p>';
}

document.getElementById('resourcesFacets')?.addEventListener('click', (event) => {
    const facet = event.target.closest('[data-resource-category]');
    if (!facet) return;
    resourceFilter.category = facet.dataset.resourceCategory;
    renderExternalResources();
});
document.getElementById('resourcesSearch')?.addEventListener('input', (event) => {
    resourceFilter.q = event.target.value.trim();
    renderExternalResources();
});

// The module dialog that was here kept its own copy of each setting in the browser
// ("<module>_<KEY>", keys partly hidden); settings live on /settings. Remove the copies.
function forgetOldSettingCopies(list) {
    try {
        list.forEach((m) =>
            Object.keys(m.settings || {}).forEach((key) => localStorage.removeItem(`${m.name}_${key}`))
        );
    } catch (e) {
        // storage unavailable: nothing to remove
    }
}

// Modules pinned to the top of the list (right-click on a card), in the order they were pinned
const PINNED_KEY = 'pinned_modules';

function pinnedModules() {
    try {
        const saved = JSON.parse(localStorage.getItem(PINNED_KEY) || '[]');
        return Array.isArray(saved) ? saved : [];
    } catch {
        return [];
    }
}

function setPinned(endpoint, pinned) {
    const rest = pinnedModules().filter((e) => e !== endpoint);
    try {
        localStorage.setItem(PINNED_KEY, JSON.stringify(pinned ? [...rest, endpoint] : rest));
    } catch {
        showTemporaryNotification('The browser would not save the pin', 'error');
        return;
    }
    renderModules();
    annotateReadiness();
}

function pinnedFirst(list) {
    const pinned = pinnedModules();
    const place = (m) => (pinned.includes(m.endpoint) ? pinned.indexOf(m.endpoint) : pinned.length);
    return [...list].sort((a, b) => place(a) - place(b));
}

document.getElementById('modulesList')?.addEventListener('contextmenu', (event) => {
    const card = event.target.closest('[data-module]');
    const module = card && modules.find((m) => m.endpoint === card.dataset.module);
    if (!module) return;
    event.preventDefault();
    const pinned = pinnedModules().includes(module.endpoint);
    openContextMenu(
        event,
        [
            {
                label: pinned ? 'Unpin' : 'Pin to top',
                icon: 'fa-thumbtack',
                onClick: () => setPinned(module.endpoint, !pinned),
            },
            { label: 'Open in a new tab', icon: 'fa-external-link-alt', href: module.endpoint, newTab: true },
            ...(module.settings ? [{ label: 'Settings', icon: 'fa-cog', href: moduleSettings(module) }] : []),
        ],
        module.name,
        card
    );
});

const moduleSettings = (module) => `/settings#${encodeURIComponent(Object.keys(module.settings)[0].toUpperCase())}`;

function renderResources(resources) {
    modules = resources.modules;
    forgetOldSettingCopies(modules);
    renderModules();
    externalResources = resources.ext_res || [];
    renderExternalResources();

    document.getElementById('loadingState').style.display = 'none';
    document.getElementById('contentContainer').style.display = 'block';
}

function renderModules() {
    const pinned = pinnedModules();
    document.getElementById('modulesList').innerHTML =
        pinnedFirst(modules)
            .map(
                (module) => `
                <div data-module="${escapeAttr(module.endpoint)}" ${pinned.includes(module.endpoint) ? 'data-pinned' : ''}
                    class="bg-gray-900 border border-gray-800 hover:border-purple-700/60 rounded-lg overflow-hidden flex flex-col transition-colors">
                    <div class="relative flex flex-col flex-1">
                        ${
                            module.settings
                                ? `
                            <a href="${escapeAttr(moduleSettings(module))}"
                                title="${escapeAttr(module.name)} settings"
                                aria-label="${escapeAttr(module.name)} settings"
                                class="absolute top-4 right-4 p-1.5 text-gray-500 hover:text-white transition-colors z-10">
                                <i class="fas fa-cog"></i>
                            </a>
                        `
                                : ''
                        }
                        <a href="${escapeAttr(module.endpoint)}" class="block p-5 flex-1" title="${escapeAttr(module.description)}">
                            <h3 class="flex items-center gap-3 text-lg font-semibold text-white pr-8">
                                <i class="${module.icon_type} fa-${module.icon} text-${module.icon_color}-400 text-xl w-6 text-center shrink-0"></i><span class="truncate">${escapeHtml(module.name)}</span>${
                                    pinned.includes(module.endpoint)
                                        ? '<i class="fas fa-thumbtack text-[10px] text-gray-600 -ml-1 shrink-0" title="Pinned"></i>'
                                        : ''
                                }
                            </h3>
                            <p class="text-gray-400 mt-2 truncate">${escapeHtml(module.short || module.description)}</p>
                        </a>
                    </div>
                </div>
            `
            )
            .join('') +
        `
                <a href="/plugins/builder" class="border border-dashed border-gray-800 hover:border-purple-700/60 rounded-lg p-5 transition-colors">
                    <h3 class="flex items-center gap-3 text-lg font-semibold text-white"><i class="fas fa-plus text-purple-400 text-xl w-6 text-center"></i>Build a plugin</h3>
                    <p class="text-gray-400 mt-2 truncate">Add a site without code</p>
                </a>`;
}

async function loadResources() {
    let shown = readResourcesCache();
    if (shown) {
        try {
            renderResources(JSON.parse(shown));
        } catch {
            shown = null;
        }
    }
    loadActiveInvestigation();

    try {
        const response = await fetch('/api/resources/');
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const text = await response.text();
        if (text !== shown) {
            renderResources(JSON.parse(text));
            writeResourcesCache(text);
            shown = text;
        }
    } catch (error) {
        console.error('Error loading resources:', error);
        if (!shown) {
            document.getElementById('loadingState').innerHTML = `
                <p class="text-red-400">Couldn't load the modules. Is the server running?</p>
            `;
            return;
        }
    }
    annotateReadiness();
}

async function loadActiveInvestigation() {
    const banner = document.getElementById('activeInvestigationBanner');
    if (!banner) return;

    try {
        const response = await fetch('/api/investigations/current');
        const data = await response.json();
        const inv = data.investigation;

        if (inv) {
            // No picture: the first letters of its name ("Jdoe shop fraud" -> "JS")
            const initials = (inv.name || '?')
                .trim()
                .split(/\s+/)
                .slice(0, 2)
                .map((word) => [...word][0])
                .join('')
                .toUpperCase();
            banner.innerHTML = `
                <div class="card !py-3 !px-4 flex items-center justify-between gap-4 flex-wrap">
                    <div class="flex items-center gap-3 min-w-0">
                        ${
                            inv.picture_url
                                ? `<img src="${escapeAttr(inv.picture_url)}" alt="" class="w-9 h-9 rounded-md object-cover shrink-0">`
                                : `<div class="w-9 h-9 rounded-md bg-purple-900/40 text-purple-200 text-sm font-semibold flex items-center justify-center shrink-0" aria-hidden="true">${escapeHtml(initials)}</div>`
                        }
                        <div class="min-w-0">
                            <div class="text-xs text-gray-500">Lookups are saved into</div>
                            <div class="flex items-baseline gap-3 min-w-0">
                                <span class="font-semibold text-white truncate">${escapeHtml(inv.name || 'Untitled case')}</span>
                                <span id="caseNews" class="text-xs text-gray-500 truncate"></span>
                            </div>
                        </div>
                    </div>
                    <div class="flex items-center gap-2 shrink-0">
                        <a href="/api/investigations/${encodeURIComponent(inv.investigation_id)}/view" class="btn-primary !py-2 !px-4 text-sm">Results <span class="font-normal opacity-75">${escapeHtml(inv.results_count || 0)}</span></a>
                        <a href="/investigations/${encodeURIComponent(inv.investigation_id)}/graph" class="btn-secondary"><i class="fas fa-project-diagram" aria-hidden="true"></i>Graph</a>
                    </div>
                </div>
            `;
            showCaseNews(inv.investigation_id);
        } else {
            banner.innerHTML = `
                <div class="card !py-3 !px-4 flex items-center justify-between gap-4 flex-wrap">
                    <p class="text-sm text-gray-400">No investigation selected: lookups are shown but not saved.</p>
                    <div class="flex items-center gap-2 shrink-0">
                        <button type="button" data-click="openCreateInvestigationModal" class="btn-primary !py-2 !px-4 text-sm">New investigation</button>
                        <a href="/investigations" class="btn-secondary">Open one</a>
                    </div>
                </div>
            `;
        }
    } catch (e) {
        console.error('Error loading active investigation banner:', e);
    }
}

// "Last: Email accounts, 2 hours ago · 3 leads to look up", beside the case's name. The leads
// come with the graph's summary, which takes longer on a large case: added when they are there.
async function showCaseNews(id) {
    const line = document.getElementById('caseNews');
    const parts = [];
    const add = (href, text) => {
        parts.push(`<a href="${escapeAttr(href)}" class="hover:text-white transition-colors">${escapeHtml(text)}</a>`);
        line.innerHTML = parts.join(' · ');
    };
    const ask = async (path) => {
        const response = await fetch(`/api/investigations/${encodeURIComponent(id)}/${path}`);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
    };
    try {
        const { last } = await ask('last');
        if (!last) return;
        add(
            `/api/investigations/${encodeURIComponent(id)}/view#result-${encodeURIComponent(last.result_id)}`,
            `Last: ${last.module}, ${timeAgo(last.timestamp)}`
        );
        const open = (await ask('graph/summary')).leads?.open || 0;
        if (open)
            add(`/investigations/${encodeURIComponent(id)}/graph`, `${open} lead${open === 1 ? '' : 's'} to look up`);
    } catch (error) {
        console.error('Could not read the news of the case:', error); // the box is complete without it
    }
}

loadResources();

// Refresh the active-investigation banner when the header selector changes it
document.addEventListener('investigation:changed', loadActiveInvestigation);
document.addEventListener('investigation:created', loadActiveInvestigation);

// Readiness badge on each module card (missing keys, tools, Telegram login)
// Ready is the normal state and gets no marker. A module that can't run says
// what is missing, in words, with a link to fix it.
// The first thing to do for a module that can't run yet: {text, href}. The server says it
// in words (module_registry: "Add the OSINT Industries API Key").
function setupProblem(module) {
    const fix = (module.setup || [])[0];
    if (fix) return { text: fix.action, href: fix.href };
    return { text: module.problems[0] || 'Needs setup', href: '/settings' };
}

async function annotateReadiness() {
    const modules = await getModules();
    document.querySelectorAll('#modulesList a[href]').forEach((link) => {
        const related = modules.filter((m) => m.page === link.getAttribute('href'));
        const blocked = related.filter((m) => !m.ready);
        if (!blocked.length) return;
        const partial = blocked.length < related.length;
        const first = setupProblem(blocked[0]);
        const line = document.createElement('a');
        line.href = first.href;
        line.className =
            'flex items-center gap-2 px-5 py-2.5 border-t border-gray-800 text-xs text-amber-300/80 hover:text-amber-200 hover:bg-gray-800/50 transition-colors';
        line.title = blocked.map((m) => `${m.name}: ${m.problems.join('; ')}`).join('\n');
        line.innerHTML = `<i class="fas fa-wrench text-[10px]"></i><span class="truncate">${partial ? `${escapeHtml(blocked.map((m) => m.name).join(', '))}: ` : ''}${escapeHtml(first.text)}</span><span class="ml-auto shrink-0 text-gray-500">Set up →</span>`;
        link.parentElement.appendChild(line);
        if (!partial) {
            link.querySelector('i')?.classList.add('opacity-50');
            link.closest('#modulesList > div')?.setAttribute('data-needs-setup', '');
        }
    });
    sortModulesByReadiness();
}

// Modules that work now come first; the ones that still need a key, a tool or a login
// follow under their own heading (pinned ones stay where they were put), so a new install doesn't open on a wall of "set up".
function sortModulesByReadiness() {
    const list = document.getElementById('modulesList');
    const blocked = [...list.querySelectorAll(':scope > [data-needs-setup]:not([data-pinned])')];
    list.querySelector('[data-setup-heading]')?.remove();
    if (!blocked.length || blocked.length === list.querySelectorAll(':scope > div[class*="bg-"]').length) return;
    const heading = document.createElement('h3');
    heading.dataset.setupHeading = '';
    heading.className = 'col-span-full mt-4 text-sm font-semibold text-gray-400 flex items-center gap-2';
    heading.innerHTML = `<i class="fas fa-wrench text-xs" aria-hidden="true"></i>Needs setup <span class="font-normal text-gray-500">${blocked.length}</span>`;
    list.append(heading, ...blocked);
}
