// The investigation graph: what the server sends (/graph) drawn with Cytoscape: what
// was looked up, the cards (accounts, breaches...) found for it and what each exposed;
// groups opening on click, a node's panel on click, and the summary (summary.js).
// Editing (hide, remove, add, link, undo) is in edit.js; the saved view in state.js.
import { adding } from './add.js';
import { CARD_KINDS, FACT_KINDS, FLAG_NAMES, MANUAL_TYPES, OFF, cardColor, stylesheet, typeColor } from './style.js';

import { box, overlaps, placeNew, spanningTree, treeLayout } from './layout.js';
import { History, SavedView } from './state.js';
import { editing } from './edit.js';
import { pivoting } from './pivot.js';
import { finding } from './find.js';
import { framing } from './chrome.js';
import { snapping } from './snap.js';
import { viewing } from './camera.js';
import { folding } from './folding.js';
import { panelling } from './panel.js';
import { summing } from './summary.js';
import { laning } from './lanes.js';
import { LEAD_NAMES, LINK_NAMES, leading } from './leads.js';
import { peopling } from './people.js';
import { timing } from './times.js';
import { acting } from './actions.js';
import { FAR, badgeOf, painting, shortValue, tileOf } from './tiles.js';

const REDUCED_MOTION = window.matchMedia('(prefers-reduced-motion: reduce)');
export const motion = (ms) => (REDUCED_MOTION.matches ? 0 : ms);
// overshoots a little and settles: children spring out of their parent
const SPRING = 'cubic-bezier(0.34, 1.4, 0.64, 1)';
const LABEL_MAX = 36;
// more nodes than this moving at once are put in place without animating
export const ANIMATE_MAX = 80;

export const clip = (text, max = LABEL_MAX) => {
    const s = String(text ?? '').replace(/\s+/g, ' ');
    return s.length > max ? `${s.slice(0, max - 1)}…` : s;
};
// moduleInfo and methodLabel: result_renderers.js (a classic script on every page)
const moduleOf = (service) =>
    typeof moduleInfo === 'function' ? moduleInfo(service) : { name: service || 'Lookup', icon: 'terminal' };
const methodName = (method) => (typeof methodLabel === 'function' ? methodLabel(method) : method || '');
export const typeName = (type) => MANUAL_TYPES[type]?.label || (window.ENTITY_LABELS || {})[type] || type;
export const esc = (value) => window.escapeHtml(value);

export function lookupTitle(node) {
    const info = moduleOf(node.service);
    const method = methodName(node.method);
    const generic = !method || ['run', 'upload'].includes(node.method);
    if (generic || info.name.toLowerCase().includes(method.toLowerCase())) return info.name;
    // "WHOIS lookup" says it all; "WHOIS · WHOIS lookup" twice
    if (method.toLowerCase().includes(info.name.toLowerCase())) return method;
    return `${info.name} · ${method}`;
}

export const cardName = (kind) => CARD_KINDS[kind]?.label || 'Record';
export const flagText = (flags) => (flags || []).map((f) => FLAG_NAMES[f] || f).join(', ');

export class GraphView {
    constructor(root, investigationId, { fullscreen = false } = {}) {
        this.root = root;
        this.investigationId = investigationId;
        this.fullscreen = fullscreen;
        this.order = 0;
        this.stash = new Map(); // folded node id -> the elements it hid (restored without a request)
        this.parentOf = new Map();
        this.panelNode = null;
        this.state = new SavedView(investigationId);
        this.placeHints = new Map(); // parent id -> where its next new children start (pivot.js, loadMore)
        this.history = new History(() => this.updateToolbar());
        this.build();
        this.watchJobs();
        this.load();
    }

    api(path, params = {}) {
        // noise and false positives only when the filter asks for them (find.js)
        // (the first view: the server reads it from the saved view)
        if (path !== 'graph' && path.startsWith('graph') && this.state?.data.filters?.noise)
            params = { ...params, noise: 1 };
        const query = new URLSearchParams(params).toString();
        return fetch(`/api/investigations/${this.investigationId}/${path}${query ? `?${query}` : ''}`).then((r) => {
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            return r.json();
        });
    }

    // -----------------------------------------------------------------------
    // Page parts: canvas, toolbar, tooltip, side panel
    // -----------------------------------------------------------------------
    build() {
        this.root.innerHTML = `
            <canvas class="graph-under absolute inset-0 w-full h-full pointer-events-none" aria-hidden="true"></canvas>
            <div class="graph-canvas absolute inset-0" role="application" aria-label="Investigation graph"></div>
            <canvas class="graph-over absolute inset-0 w-full h-full pointer-events-none" aria-hidden="true"></canvas>
            <canvas class="graph-guides absolute inset-0 w-full h-full pointer-events-none" aria-hidden="true"></canvas>
            <div class="graph-toolbar absolute top-3 left-3 flex items-center gap-1 bg-gray-900 border border-gray-800 rounded-lg p-1 shadow-lg shadow-black/40">
                <button type="button" data-graph="fit" title="Fit to screen (0)"><i class="fas fa-expand w-4 text-[14px] text-center" aria-hidden="true"></i></button>
                <button type="button" data-graph="zoomOut" title="Zoom out (-)"><i class="fas fa-magnifying-glass-minus w-4 text-[14px] text-center" aria-hidden="true"></i></button>
                <span data-zoom class="graph-zoom text-xs text-gray-400 tabular-nums" title="Zoom">100%</span>
                <button type="button" data-graph="zoomIn" title="Zoom in (+)"><i class="fas fa-magnifying-glass-plus w-4 text-[14px] text-center" aria-hidden="true"></i></button>
                <button type="button" data-graph="toggleLayout" data-layout-button title="Web layout: shared identifiers pull branches together"><i class="fas fa-share-nodes w-4 text-[14px] text-center" aria-hidden="true"></i></button>
                <span class="w-px h-5 bg-gray-800 mx-1"></span>
                <button type="button" data-graph="toggleSummary" data-summary-button title="What we know (W)"><i class="fas fa-clipboard-list w-4 text-[14px] text-center" aria-hidden="true"></i><span class="text-xs">Summary</span></button>
                <button type="button" data-graph="togglePeople" data-people-button title="People: frame the records that are likely one person's"><i class="fas fa-users w-4 text-[14px] text-center" aria-hidden="true"></i><span class="text-xs">People</span></button>
                <button type="button" data-graph="toggleTimes" data-times-button title="Time: when accounts were made and breaches happened"><i class="fas fa-clock w-4 text-[14px] text-center" aria-hidden="true"></i><span class="text-xs">Time</span></button>
                <button type="button" data-graph="openSearch" title="Search (/ or Ctrl+F)"><i class="fas fa-magnifying-glass w-4 text-[14px] text-center" aria-hidden="true"></i><span class="text-xs">Search</span></button>
                <button type="button" data-graph="toggleFilters" data-filter-button title="Filters"><i class="fas fa-sliders w-4 text-[14px] text-center" aria-hidden="true"></i><span class="text-xs">Filters</span><span data-filter-dot class="hidden w-1.5 h-1.5 rounded-full bg-purple-400"></span></button>
                <span class="w-px h-5 bg-gray-800 mx-1"></span>
                <button type="button" data-graph="undo" title="Undo (Ctrl+Z)"><i class="fas fa-rotate-left w-4 text-[14px] text-center" aria-hidden="true"></i></button>
                <button type="button" data-graph="redo" title="Redo (Ctrl+Shift+Z)"><i class="fas fa-rotate-right w-4 text-[14px] text-center" aria-hidden="true"></i></button>
                <span class="w-px h-5 bg-gray-800 mx-1"></span>
                <button type="button" data-graph="exportMenu" title="Export"><i class="fas fa-download w-4 text-[14px] text-center" aria-hidden="true"></i><span class="text-xs">Export</span></button>
                <button type="button" data-graph="moreMenu" title="More: add, link, tidy, hidden nodes… (M)"><i class="fas fa-ellipsis w-4 text-[14px] text-center" aria-hidden="true"></i></button>
                <button type="button" data-graph="saveStatus" data-save-status class="graph-save-status" title="The view (what is open, moved, hidden, added) saves itself">Saved</button>
                ${
                    this.fullscreen
                        ? `<a href="/api/investigations/${esc(this.investigationId)}/view#graph" title="Back to the investigation"><i class="fas fa-compress w-4 text-[14px] text-center" aria-hidden="true"></i></a>`
                        : `<a href="/investigations/${esc(this.investigationId)}/graph" title="Full screen"><i class="fas fa-expand w-4 text-[14px] text-center" aria-hidden="true"></i></a>`
                }
            </div>
            <div class="graph-tray hidden absolute top-14 left-3 z-20 w-80 max-h-[60%] overflow-y-auto custom-scrollbar bg-gray-900 border border-gray-800 rounded-lg shadow-lg shadow-black/40 text-sm"></div>
            <div class="graph-mode hidden absolute bottom-3 left-1/2 -translate-x-1/2 z-20 bg-purple-950/90 border border-purple-700 text-purple-100 text-xs rounded-lg px-3 py-2"></div>
            <div class="graph-search hidden absolute top-14 left-1/2 -translate-x-1/2 z-20 w-96 max-w-[90%] bg-gray-900 border border-gray-800 rounded-lg shadow-lg shadow-black/40 text-sm">
                <div class="flex items-center gap-2 px-3 py-2">
                    <i class="fas fa-magnifying-glass w-4 text-gray-500 shrink-0 text-[14px] text-center" aria-hidden="true"></i>
                    <input type="search" aria-label="Search the graph" placeholder="Find an identifier… (Enter: next)" class="flex-1 min-w-0 bg-transparent text-white placeholder-gray-500 focus:outline-none">
                    <span data-search-count class="text-[11px] text-gray-500 shrink-0"></span>
                    <button type="button" data-search-close class="text-gray-500 hover:text-white" aria-label="Close the search"><i class="fas fa-xmark w-4 text-[14px] text-center" aria-hidden="true"></i></button>
                </div>
                <div data-search-more class="max-h-64 overflow-y-auto custom-scrollbar border-t border-gray-800 empty:border-0"></div>
            </div>
            <div class="graph-add hidden absolute z-30 w-80 bg-gray-900 border border-gray-700 rounded-lg shadow-lg shadow-black/40 text-sm overflow-hidden">
                <textarea rows="1" maxlength="5000" autocomplete="off" spellcheck="false" aria-label="What to add" placeholder="Email, @user, name, address, note…" class="w-full bg-transparent px-3 py-2.5 text-white placeholder-gray-500 resize-none focus:outline-none"></textarea>
                <div data-add-list role="listbox" aria-label="What it is" class="max-h-56 overflow-y-auto custom-scrollbar border-t border-gray-800 empty:border-0"></div>
                <div class="flex items-center justify-between px-3 py-1.5 border-t border-gray-800 text-[11px] text-gray-500">
                    <span>Enter to add · ↑ ↓ to change the type</span>
                    <button type="button" data-add-details class="text-gray-400 hover:text-white">More…</button>
                </div>
            </div>
            <div class="graph-drop hidden absolute inset-2 z-20 flex items-center justify-center rounded-lg border-2 border-dashed border-purple-500 pointer-events-none text-sm text-white"><span class="bg-gray-900 border border-gray-800 rounded-md px-3 py-2">Drop to add it to the investigation</span></div>
            <div class="graph-filters hidden absolute top-14 left-3 z-20 w-80 max-h-[70%] overflow-y-auto custom-scrollbar bg-gray-900 border border-gray-800 rounded-lg shadow-lg shadow-black/40 text-sm"></div>
            <div class="graph-legend absolute bottom-10 left-3 z-10 w-52 bg-gray-900/95 border border-gray-800 rounded-lg text-[11px] text-gray-300">
                <button type="button" data-legend-toggle class="w-full flex items-center justify-between px-3 py-1.5 text-gray-400 hover:text-white">Legend<i class="fas fa-sort w-3.5 text-[12px] text-center" aria-hidden="true"></i></button>
                <div data-legend-body class="px-3 pb-2 space-y-1 max-h-64 overflow-y-auto custom-scrollbar"></div>
            </div>
            <canvas class="graph-minimap absolute bottom-3 right-3 z-10 w-48 h-32 bg-gray-950/90 border border-gray-800 rounded-lg cursor-pointer" aria-label="Minimap: click to move there"></canvas>
            <div class="graph-stats absolute bottom-3 left-3 text-[11px] text-gray-500 bg-black/60 rounded px-2 py-1 pointer-events-none"></div>
            <div class="graph-tooltip hidden absolute z-20 max-w-sm pointer-events-none bg-gray-950 border border-gray-800 rounded-lg px-3 py-2 text-xs text-gray-200 shadow-lg shadow-black/40"></div>
            <div class="graph-message hidden absolute inset-0 flex items-center justify-center gap-3 text-sm text-gray-400 pointer-events-none"></div>
            <section class="graph-times hidden absolute bottom-0 left-0 right-0 z-10 bg-gray-900 border-t border-gray-800 px-3 pt-1.5 pb-1 text-xs text-gray-400" aria-label="Time">
                <div class="flex items-center gap-3 h-6">
                    <span data-times-text class="min-w-0 truncate" aria-live="polite"></span>
                    <button type="button" data-times-list class="hidden shrink-0 text-purple-300 hover:text-white">List them</button>
                    <button type="button" data-times-clear class="hidden shrink-0 text-gray-400 hover:text-white">Clear</button>
                    <button type="button" data-times-close class="ml-auto shrink-0 text-gray-500 hover:text-white" title="Close" aria-label="Close the time bar"><i class="fas fa-xmark w-4 text-[14px] text-center" aria-hidden="true"></i></button>
                </div>
                <canvas class="block w-full h-24 cursor-crosshair" role="img" aria-label="Records by date"></canvas>
                <div data-times-rows class="hidden absolute bottom-full left-3 mb-2 w-96 max-h-64 overflow-y-auto custom-scrollbar bg-gray-900 border border-gray-800 rounded-lg shadow-lg shadow-black/40 p-2"></div>
                <div data-times-tip class="hidden absolute bottom-full mb-1 pointer-events-none bg-gray-950 border border-gray-800 rounded-md px-2 py-1 text-gray-200 whitespace-nowrap"></div>
            </section>
            <aside class="graph-summary hidden absolute top-14 left-3 bottom-12 z-20 w-80 overflow-y-auto custom-scrollbar bg-gray-900 border border-gray-800 rounded-lg shadow-lg shadow-black/40 text-sm" aria-label="What we know"></aside>
            <div class="graph-actions hidden absolute top-0 left-0 z-20 flex items-center gap-0.5 bg-gray-900 border border-gray-800 rounded-lg p-0.5 shadow-lg shadow-black/40" role="toolbar" aria-label="The selected node"></div>
            <aside class="graph-panel hidden absolute top-0 right-0 h-full w-full sm:w-[400px] bg-gray-900 border-l border-gray-800 shadow-lg shadow-black/40 z-30 flex flex-col" aria-label="Selected node"></aside>`;
        this.canvas = this.root.querySelector('.graph-canvas');
        this.tooltip = this.root.querySelector('.graph-tooltip');
        this.panel = this.root.querySelector('.graph-panel');
        this.stats = this.root.querySelector('.graph-stats');
        this.message = this.root.querySelector('.graph-message');
        this.guides = this.root.querySelector('.graph-guides');
        this.tray = this.root.querySelector('.graph-tray');
        this.modeBar = this.root.querySelector('.graph-mode');
        this.buildSummary();
        this.buildLanes();
        this.buildActions();
        this.buildAdding();
        this.buildPeople();
        this.buildTimes();
        this.root.querySelectorAll('.graph-toolbar button, .graph-toolbar a').forEach((el) => {
            el.className =
                'h-8 min-w-8 px-1.5 inline-flex items-center justify-center gap-1.5 rounded-md text-gray-400 hover:text-white hover:bg-gray-800 disabled:opacity-40 disabled:hover:bg-transparent focus:outline-none focus-visible:ring-2 focus-visible:ring-purple-500';
            el.setAttribute('aria-label', el.title);
        });
        // the toolbar's "Saved": its text is what it says
        const saveStatus = this.root.querySelector('[data-save-status]');
        saveStatus.classList.add('graph-save-status', 'text-xs');
        saveStatus.removeAttribute('aria-label');
        saveStatus.setAttribute('aria-live', 'polite');
        this.state.onStatus = (status) => this.showSaveStatus(status);
        this.zoomText = this.root.querySelector('[data-zoom]');
        // keys work while the graph is on screen, wherever the focus is (not while typing)
        this.root.tabIndex = 0;
        window.addEventListener('keydown', (e) => this.onKey(e), true);
        window.addEventListener('keyup', (e) => this.onKeyUp(e), true);
        this.watchSpacePan();
        this.tray.addEventListener('click', (e) => this.onTrayClick(e));
        this.buildSearch();
        this.filterPanel = this.root.querySelector('.graph-filters');
        this.filterPanel.addEventListener('change', (e) => this.onFilterChange(e));
        this.filterPanel.addEventListener(
            'click',
            (e) => e.target.closest('[data-filter-clear]') && this.setFilters({})
        );
        this.legendBody = this.root.querySelector('[data-legend-body]');
        this.root.querySelector('[data-legend-toggle]').addEventListener('click', () => this.toggleLegend());
        try {
            if (localStorage.getItem('graphLegend') === 'closed') this.legendBody.classList.add('hidden');
        } catch {
            /* shown */
        }
        this.minimap = this.root.querySelector('.graph-minimap');
        let dragging = false;
        this.minimap.addEventListener('pointerdown', (e) => {
            dragging = true;
            this.minimap.setPointerCapture(e.pointerId);
            this.minimapPan(e);
        });
        this.minimap.addEventListener('pointermove', (e) => dragging && this.minimapPan(e));
        this.minimap.addEventListener('pointerup', () => (dragging = false));
        this.root.querySelector('.graph-toolbar').addEventListener('click', (e) => {
            const button = e.target.closest('[data-graph]');
            // nothing while the saved view is put back; before a graph is drawn only Reload
            if (!button || this.restoring || (!this.cy && button.dataset.graph !== 'reload')) return;
            this[button.dataset.graph](button);
        });
        this.panel.addEventListener('click', (e) => {
            if (e.target.closest('[data-panel-close]')) this.closePanel();
            const menu = e.target.closest('[data-panel-menu]');
            const shown = this.panelNode && this.cy.getElementById(this.panelNode);
            if (menu && shown?.length) window.openContextMenu(menu, this.identifierItems(shown), shown.data('label'));
            if (e.target.closest('[data-panel-edit]')) this.nodeDialog({ editing: this.panelNode });
            if (e.target.closest('[data-panel-add-fields]') && this.panelDetails?.node.id === this.panelNode)
                this.addFieldsDialog(this.panelDetails.node, this.panelDetails);
            if (e.target.closest('[data-panel-add-to-case]'))
                this.nodeDialog({ editing: this.panelNode, addToCase: true });
            if (e.target.closest('[data-panel-toggle]') && shown?.length) this.toggle(shown, { record: true });
            const focus = e.target.closest('[data-focus-node]');
            if (focus) this.focusNode(focus.dataset.focusNode);
            const reveal = e.target.closest('[data-reveal-node]');
            if (reveal) this.revealNode(reveal.dataset.revealNode);
            const pull = e.target.closest('[data-pull-out]');
            if (pull && shown?.length) this.pullOut(pull.dataset.pullOut, shown.id());
            // the node's lead settled by hand, looked up, or left out (leads.js)
            const mark = e.target.closest('[data-lead-mark]');
            if (mark && shown?.length) this.markLead(shown.id(), mark.dataset.leadMark || null);
            const lookUp = e.target.closest('[data-lead-lookup]');
            if (lookUp && shown?.length) this.lookUp(shown, lookUp);
            if (e.target.closest('[data-leave-out]') && shown?.length) this.leaveOut(shown.id());
        });
    }

    show(text) {
        this.message.textContent = text || '';
        this.message.classList.toggle('hidden', !text);
    }

    // -----------------------------------------------------------------------
    // Data
    // -----------------------------------------------------------------------
    async load() {
        if (this.restoring) return;
        // the last change is saved first, or it would be lost (after a conflict: the other
        // tab's view is loaded)
        const discard = this.state.conflict;
        if (!discard && !(await this.state.flush())) return;
        const before = this.state.revision;
        const request = (this.loading = (this.loading || 0) + 1);
        this.show('Loading the graph…');
        let graph;
        try {
            graph = await this.api('graph');
        } catch (error) {
            if (request !== this.loading) return;
            this.show(`The graph could not be loaded (${error.message}).`);
            const retry = document.createElement('button');
            retry.type = 'button';
            retry.className = 'btn-secondary pointer-events-auto';
            retry.textContent = 'Try again';
            retry.addEventListener('click', () => this.reload());
            this.message.append(retry);
            return;
        }
        // a newer load, or the view changed while this one was on its way
        if (request !== this.loading) return;
        if (!discard && (this.state.dirty || this.state.saving || this.state.revision !== before)) {
            this.show('');
            return;
        }
        if (!this.cy) this.createCanvas();
        this.cy.elements().remove();
        this.stash.clear();
        this.closePanel();
        this.state.load(graph.state);
        this.setCase(graph.case);
        if (!graph.nodes.length && !this.state.data.manual_nodes.length) {
            this.show(
                'Nothing to draw yet: run a lookup while this investigation is selected, or press T and type; files can be dropped here.'
            );
            this.updateToolbar();
            return;
        }
        this.show('');
        if (this.summaryWanted) this.showSummary(true);
        this.cy.add(this.elements(graph.nodes, graph.edges));
        this.statsData = graph.stats;
        // the view as the analyst left it (edit.js); nothing to click or press until it is back
        this.restoring = true;
        this.root.inert = true;
        try {
            await this.state.whileRestoring(() => this.restoreView());
        } finally {
            this.root.inert = false;
            this.restoring = false;
        }
        // a view saved for an older layout: kept in the new form from now on
        if (this.state.outdated) {
            this.state.outdated = false;
            this.state.change(() => {});
        }
        this.refreshFoldable(this.cy.nodes());
        this.updateStats();
        this.updateToolbar();
        this.relayout({ animate: false, initial: true });
        const viewport = this.state.data.viewport;
        if (viewport) {
            this.cy.viewport({ zoom: viewport.zoom, pan: { x: viewport.x, y: viewport.y } });
            this.moved = true;
        } else {
            this.moved = false;
            this.fitAll();
        }
        this.loadPeople();
        this.loadTimes();
        // lookups already running on this case's identifiers come in as pending nodes (pivot.js)
        window.refreshJobs?.();
    }

    lookupName(node) {
        return lookupTitle(node);
    }

    fitAll() {
        this.stopZoom();
        const drawn = this.cy.elements().not(OFF);
        if (drawn.length) this.cy.viewport(this.fitView(drawn, 64, 1.1));
    }

    // The tree over every node, shown or hidden (layout.js spanningTree), kept until nodes
    // or links come or go: visibility, filters, folding and the layout all ask for it
    fullTree() {
        if (!this.treeCache) this.treeCache = spanningTree(this.cy.nodes());
        return this.treeCache;
    }

    // Server nodes and edges as Cytoscape elements (new ones only)
    elements(nodes, edges) {
        const out = [];
        const known = new Set(this.cy.nodes().map((n) => n.id()));
        for (const node of nodes) {
            if (known.has(node.id)) continue;
            known.add(node.id);
            out.push({ group: 'nodes', data: this.nodeData(node) });
        }
        for (const edge of edges) {
            if (!known.has(edge.source) || !known.has(edge.target) || this.cy.getElementById(edge.id).length) continue;
            const { id, source, target, kind, service, method, timestamp, label, card, level } = edge;
            out.push({
                group: 'edges',
                data: {
                    id,
                    source,
                    target,
                    kind,
                    service,
                    method,
                    timestamp,
                    ...(label ? { label } : {}),
                    ...(card ? { card } : {}),
                    ...(level ? { level } : {}),
                },
            });
        }
        return out;
    }

    nodeData(node) {
        const data = { ...node, order: this.order++ };
        // "parent" makes a compound node in Cytoscape: the "+N more" node's group is "of"
        if ('parent' in data) {
            data.of = data.parent;
            delete data.parent;
        }
        if (node.kind === 'identifier') {
            data.picture = node.image || null;
            data.color = typeColor(node.type);
            data.head = typeName(node.type);
            data.shown = shortValue(node.type, node.display || node.value);
            data.label = clip(data.shown);
            // still to look up, looked up, a dead end: as the server says, unless settled by hand
            data.lead_auto = node.lead;
            data.lead = this.leadOf(node.id, node.lead);
        } else if (node.kind === 'card') {
            data.color = cardColor(node.card);
            data.head = [cardName(node.card), node.card === 'account' ? node.category : ''].filter(Boolean).join(' · ');
            // title, then who (the name or username on it), else when
            data.label = `${clip(node.title)}\n${clip(node.subtitle || node.date || cardName(node.card))}`;
            data.holds = node.chips || [];
            // whose it is, unless that is what it hangs under ("@jdoe" under jdoe)
            const whose = String(node.home || '')
                .split(':')
                .slice(2)
                .join(':')
                .toLowerCase();
            const second = String(node.subtitle || '');
            data.second = whose && second.replace(/^@/, '').toLowerCase() === whose ? '' : second;
        } else if (node.kind === 'fact') {
            data.color = FACT_KINDS[node.fact]?.color || '#fbbf24';
            data.head = node.parts
                ? `${node.name} put together from ${node.count} records`
                : `Same ${String(node.name || 'fact').toLowerCase()} in ${node.count} records`;
            data.label = clip(node.label, 60);
        } else if (node.kind === 'lookup') {
            data.icon = moduleOf(node.service).icon || 'terminal';
            data.head = 'Lookup';
            data.label = `${clip(lookupTitle(node))}\n${[`${node.found} found`, node.rerun ? `run ${node.runs.length} times` : ''].filter(Boolean).join(' · ')}`;
            data.color = '#9a9db2';
        } else if (node.kind === 'manual') {
            data.color = node.color || typeColor(node.type);
            data.head = `${typeName(node.type)} · yours`;
            data.label = clip(node.label, 90);
            if (node.image)
                data.picture = `/api/investigations/${encodeURIComponent(this.investigationId)}/note-images/${encodeURIComponent(node.image)}`;
        } else if (node.kind === 'group') {
            data.color = node.card ? cardColor(node.card) : typeColor(node.type || 'url');
            // what a lookup found that no card holds: which lookup (a section says what it is)
            const from = node.service ? lookupTitle(node) : '';
            data.what = node.label;
            data.head = from || 'List';
            data.label = clip(node.key.startsWith('lookup:') ? `${from} · ${node.label}` : node.label);
            data.open = false;
        } else {
            data.color = '#4b5563';
            data.label = `+${node.count} more`;
        }
        return this.withTile(data);
    }

    // The node's card laid out (tiles.js), and its size; the identifiers the analyst took off
    // the graph aren't on it
    withTile(data) {
        if (data.kind === 'card') {
            const s = this.state.data;
            data.chips = (data.holds || []).filter((c) => !s.hidden.includes(c.id) && !s.removed.includes(c.id));
        }
        data.tile = tileOf(data);
        data.w = data.tile.w;
        data.h = data.tile.h;
        return data;
    }

    setData(node, values) {
        node.data(this.withTile({ ...node.data(), ...values }));
    }

    // A node can fold when something hangs under it
    refreshFoldable(nodes) {
        nodes.filter('[kind = "lookup"], [kind = "group"], [kind = "card"], [kind = "identifier"]').forEach((node) => {
            const foldable = node.outgoers('node').length > 0;
            if (node.data('foldable') !== foldable || (node.data('kind') === 'group' && node.data('open') !== foldable))
                this.setData(node, { foldable, ...(node.data('kind') === 'group' ? { open: foldable } : {}) });
        });
    }

    // The counts, the legend and the minimap; each drawn again only when what it shows changed
    updateStats() {
        this.applyTimes();
        this.renderLegend();
        this.drawMinimap();
        const s = this.statsData || {};
        let shown = this.cy.nodes('[kind = "identifier"]').not(OFF).length;
        const records = this.cy.nodes('[kind = "card"]').not(OFF);
        const cards = records.length;
        // the identifiers on the cards are shown too
        records.forEach((n) => void (shown += n.data('chips')?.length || 0));
        const text = `${shown} of ${s.identifiers ?? '?'} identifiers · ${cards} of ${s.cards ?? 0} records · ${s.lookups ?? 0} lookups${
            s.noise || s.false_positive
                ? ` · ${(s.noise || 0) + (s.false_positive || 0)} left out (noise, false positives)`
                : ''
        }`;
        if (this.stats.textContent !== text) this.stats.textContent = text;
    }

    // -----------------------------------------------------------------------
    // Canvas
    // -----------------------------------------------------------------------
    createCanvas() {
        // the web layout (static/vendor/cytoscape-fcose), once per page
        if (window.cytoscapeFcose && !window.cytoscape.fcoseAdded) {
            window.cytoscape.use(window.cytoscapeFcose);
            window.cytoscape.fcoseAdded = true;
        }
        this.cy = window.cytoscape({
            container: this.canvas,
            style: stylesheet(),
            minZoom: 0.08,
            maxZoom: 3,
            // Shift + drag selects several nodes (to hide or remove them at once)
            boxSelectionEnabled: true,
            selectionType: 'single',
            pixelRatio: 'auto',
        });
        const cy = this.cy;

        // the dots are drawn under the graph, the nodes' cards over it (lanes.js, tiles.js)
        this.watchTiles();
        cy.on('viewport', () => this.hideTooltip());
        // the zoom in the toolbar (text only when it changes: nothing restyled)
        const zoomText = () => {
            const shown = `${Math.round(cy.zoom() * 100)}%`;
            if (this.zoomText.textContent !== shown) this.zoomText.textContent = shown;
        };
        cy.on('zoom', zoomText);
        zoomText();
        // zoomed out, cards are drawn in a shorter form (tiles.js): zooming restyles nothing
        this.root.addEventListener('wheel', (e) => this.onWheel(e), { capture: true, passive: false });
        cy.on('viewport', () => this.drawMinimap(false));
        // what is drawn under and over the graph (lanes.js) follows it
        cy.on('render', () => this.syncLanes());
        cy.on('position add remove', () => this.drawMinimap());
        // nodes or links came or went: the tree is worked out again when next asked for
        cy.on('add remove', () => {
            this.treeCache = null;
            // a search marks every element again (find.js searchHere)
            this.searchHits = null;
        });

        cy.on('tap', 'node', (e) => this.onTap(e.target, e.position));
        // the selected node's actions over it (actions.js)
        this.watchActions();
        // the pointer on a node's +N / − badge: it can be clicked
        cy.on('mousemove', 'node', (e) => this.badgeCursor(e.target, e.position));
        cy.on('mouseout', 'node', () => this.badgeCursor(null));
        cy.on('tap', () => this.root.focus({ preventScroll: true }));
        // the order nodes were selected in (a link goes from the first to the second)
        cy.on(
            'select',
            'node',
            (e) =>
                (this.selectedAt = [
                    ...(this.selectedAt || []).filter((id) => id !== e.target.id()),
                    e.target.id(),
                ].slice(-10))
        );
        // the links of what is selected, the ones outside the tree too
        cy.on('select unselect', 'node', () => {
            cy.$('edge.picked').removeClass('picked');
            cy.$('node:selected').connectedEdges().addClass('picked');
        });
        // right click, or a long press on a touch screen
        cy.on('cxttap taphold', 'node, edge', (e) => this.elementMenu(e.target, e));
        cy.on('cxttap taphold', (e) => e.target === cy && this.canvasMenu(e));
        cy.on('grab', 'node', (e) => {
            this.dragStart(e.target);
            // keys (Ctrl+Z after a move) go to the graph, as after a click
            this.root.focus({ preventScroll: true });
        });
        // the node under the pointer (grab fires for every selected node moving with it)
        cy.on('grabon', 'node', (e) => this.snapStart(e.target));
        // while dragging: lined up with the nodes around or the grid (snap.js)
        cy.on('drag', 'node', (e) => this.snapMove(e.target, e));
        cy.on('free', 'node', () => this.snapEnd());
        // double-click opens what hangs under a node, or folds it (a click only selects)
        cy.on('dbltap', 'node', (e) => {
            if (['identifier', 'card', 'lookup', 'group'].includes(e.target.data('kind')))
                this.toggle(e.target, { record: true });
        });
        cy.on('tap', (e) => {
            if (e.target !== cy && !e.target.isEdge()) return;
            // the part of a badge outside its node (over the canvas or the link leaving it)
            const badged = this.badgeAt(e.position);
            if (badged) this.toggle(badged, { record: true });
            else if (e.target === cy) this.closePanel();
            this.closeAdd();
        });
        cy.on('mouseover', 'node', (e) => this.hover(e.target, e.renderedPosition));
        cy.on('mouseout', 'node', () => this.unhover());
        cy.on('mouseover', 'edge', (e) => this.edgeTooltip(e.target, e.renderedPosition));
        cy.on('mouseout', 'edge', () => this.hideTooltip());
        // a node the analyst moved stays where they put it
        cy.on('dragfree', 'node', (e) => this.dragEnd(e.target));
        let viewportTimer;
        // where the view is, into the saved view (also at once before a reload or leaving)
        this.captureViewport = () => {
            clearTimeout(viewportTimer);
            if (!this.moved) return;
            const pan = cy.pan();
            const now = { zoom: +cy.zoom().toFixed(4), x: Math.round(pan.x), y: Math.round(pan.y) };
            const before = this.state.data.viewport;
            if (before && before.zoom === now.zoom && before.x === now.x && before.y === now.y) return;
            this.state.change((s) => {
                s.viewport = now;
            });
        };
        cy.on('viewport', () => {
            clearTimeout(viewportTimer);
            if (!this.restoring) viewportTimer = setTimeout(this.captureViewport, 400);
        });
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'hidden' && !this.restoring && this.moved) {
                this.captureViewport();
                this.state.flush({ keepalive: true });
            }
        });
        // until the analyst pans or zooms, a new size fits the graph again
        cy.on('dragpan scrollzoom pinchzoom', () => (this.moved = true));
        // the browser's own menu would cover the graph's (right click)
        this.canvas.addEventListener('contextmenu', (e) => e.preventDefault());
        new ResizeObserver(() => {
            cy.resize();
            this.scheduleLanes();
            if (!this.moved && cy.nodes().length) this.fitAll();
        }).observe(this.canvas);
    }

    // The case's card (graph.py _graph_case): drawn left of several starting points (lanes.js)
    setCase(info) {
        if (!info) return;
        const data = {
            id: 'case',
            kind: 'case',
            head: 'Investigation',
            label: info.name,
            picture: info.picture || undefined,
        };
        const tile = tileOf(data);
        this.caseTile = { ...data, tile, w: tile.w, h: tile.h };
    }

    center() {
        return { x: this.canvas.clientWidth / 2, y: this.canvas.clientHeight / 2 };
    }

    fit() {
        this.stopZoom();
        this.cy.stop();
        this.moved = true;
        const drawn = this.cy.elements().not(OFF);
        if (drawn.length) this.cy.animate(this.fitView(drawn), { duration: motion(300), easing: 'ease-in-out-cubic' });
    }

    reload() {
        this.captureViewport?.();
        this.load();
    }

    focusNode(id) {
        const node = this.cy.getElementById(id);
        if (!node.length) return;
        this.cy.$(':selected').unselect();
        node.select();
        this.openPanel(node);
        this.centerOn(node, { zoom: Math.max(this.cy.zoom(), 0.9) });
    }

    // Where nodes go. The tree (layout.js) gives every node its own row, the same way each
    // time: growing pushes only the rows below down, smoothly, and nodes the analyst moved
    // stay where they were put. The web keeps every place and puts new nodes in free
    // space beside their parent (placeNew); ``full`` lays the web out again.
    //
    // While it changes, the node the analyst is looking at stays where it is on screen
    // (``anchor``: the node opened or folded, see anchorFor): the view moves with it as the
    // nodes move, and only then, when new nodes are off the screen, towards them (``reveal``).
    relayout({ animate = true, grown = null, full = false, initial = false, anchor = null, reveal = true } = {}) {
        const { positions: tree, parentOf, decor } = treeLayout(this.cy, this.fullTree(), this.caseTile);
        this.parentOf = parentOf;
        this.scheduleSnapshot();
        const web = this.layoutName() === 'web';
        this.cy.edges().toggleClass('web', web);
        // the case's card and the summaries are the tree's, and so is what it leaves aside
        this.decor = web ? null : decor;
        if (web) this.cy.edges().removeClass('aside');
        this.scheduleLanes();
        const saved = this.state.data.positions;
        const pinned = new Set(this.pinnedIds());
        const drawn = this.cy.nodes().not(OFF);
        const xy = (p) => ({ x: p[0], y: p[1] });
        if (initial) drawn.forEach((n) => n.data('pinned', pinned.has(n.id())));
        const targets = new Map();
        if (web) {
            if (initial && drawn.filter((n) => saved[n.id()]).length < drawn.length / 2) full = true;
            if (full) return this.runWeb({ animate, fresh: !initial }).then(() => this.keepPlaces(drawn, true));
            const fresh = [];
            drawn.forEach((n) => {
                if (n.data('placed')) return;
                const back = n.scratch('_to') || (saved[n.id()] && xy(saved[n.id()]));
                if (back) targets.set(n.id(), back);
                else fresh.push(n);
            });
            const settled = new Map();
            drawn.forEach((n) => {
                if (targets.has(n.id())) settled.set(n.id(), { node: n, at: targets.get(n.id()) });
                else if (n.data('placed')) settled.set(n.id(), { node: n, at: { ...n.position() } });
            });
            placeNew(this.cy.collection(fresh), parentOf, settled, { web, hints: this.placeHints }).forEach((to, id) =>
                targets.set(id, to)
            );
        } else {
            drawn.forEach((n) => {
                if (!(pinned.has(n.id()) && saved[n.id()]) && tree.get(n.id())) targets.set(n.id(), tree.get(n.id()));
            });
            // a moved node stays where it was put, unless the tree has grown under it there:
            // then it goes back to its row (nothing is ever drawn over something else)
            const taken = [...targets].map(([id, to]) => box(this.cy.getElementById(id), to));
            const unpin = [];
            drawn.forEach((n) => {
                if (targets.has(n.id()) || !saved[n.id()]) return;
                const at = xy(saved[n.id()]);
                const b = box(n, at);
                if (taken.some((t) => overlaps(t, b))) {
                    unpin.push(n.id());
                    n.data('pinned', false);
                    if (tree.get(n.id())) targets.set(n.id(), tree.get(n.id()));
                    taken.push(box(n, tree.get(n.id()) || at));
                } else {
                    targets.set(n.id(), at);
                    taken.push(b);
                }
            });
            if (unpin.length)
                this.state.change((s) => {
                    s.pinned = (s.pinned ?? Object.keys(s.positions)).filter((id) => !unpin.includes(id));
                    unpin.forEach((id) => delete s.positions[id]);
                });
            // the tree needs no saved places but the moved ones
            if (initial && Object.keys(saved).some((id) => !pinned.has(id)))
                this.state.change((s) => {
                    s.pinned = s.pinned ?? Object.keys(s.positions);
                    s.positions = Object.fromEntries(
                        Object.entries(s.positions).filter(([id]) => s.pinned.includes(id))
                    );
                });
        }
        this.placeHints.clear();
        // many nodes moving at once: put in place (animating hundreds is slow on a modest laptop)
        const duration = animate && targets.size <= ANIMATE_MAX ? motion(260) : 0;
        const keep = initial || full ? null : this.anchorFor(anchor, grown);
        let pan = null;
        if (keep && targets.has(keep.id())) {
            const from = keep.position();
            const to = targets.get(keep.id());
            const zoom = this.cy.zoom();
            const now = this.cy.pan();
            if (Math.abs(to.x - from.x) > 0.5 || Math.abs(to.y - from.y) > 0.5)
                pan = { x: now.x - (to.x - from.x) * zoom, y: now.y - (to.y - from.y) * zoom };
        }
        const moves = [];
        targets.forEach((to, id) => {
            const node = this.cy.getElementById(id);
            const isNew = grown?.has(id);
            node.removeScratch('_to');
            // set only when it changes: writing a node's data restyles it (every node, every layout)
            if (!node.data('placed')) node.data('placed', true);
            const from = node.position();
            if (!duration) {
                node.position(to);
                return;
            }
            if (!isNew && Math.abs(from.x - to.x) < 0.5 && Math.abs(from.y - to.y) < 0.5) return;
            moves.push(
                node
                    .animation({ position: to }, { duration, easing: isNew ? SPRING : 'ease-in-out-cubic' })
                    .play()
                    .promise()
            );
        });
        if (pan) {
            // the same time and easing as the nodes: the anchor doesn't move on screen
            this.stopZoom();
            this.cy.stop();
            this.moved = true;
            if (duration)
                moves.push(this.cy.animation({ pan }, { duration, easing: 'ease-in-out-cubic' }).play().promise());
            else this.cy.pan(pan);
        }
        if (web && targets.size) this.keepPlaces(targets);
        const done = Promise.all(moves);
        if (grown?.size && !initial && reveal) {
            const points = [...grown].map((id) => targets.get(id)).filter(Boolean);
            done.then(() => this.bringIntoView(points, keep));
        }
        return done;
    }

    // What the view keeps still while the graph changes: ``id`` (the node opened or folded)
    // when it is on screen, else the selected node, else the one nearest the middle
    anchorFor(id, grown = null) {
        const area = this.viewArea();
        const onScreen = (n) => {
            if (!n?.length || n.is(OFF) || grown?.has(n.id())) return false;
            const p = n.renderedPosition();
            return p.x >= area.x1 && p.x <= area.x2 && p.y >= area.y1 && p.y <= area.y2;
        };
        const asked = id ? this.cy.getElementById(id) : null;
        if (onScreen(asked)) return asked;
        const selected = this.cy.$('node:selected').first();
        if (onScreen(selected)) return selected;
        const mid = { x: (area.x1 + area.x2) / 2, y: (area.y1 + area.y2) / 2 };
        let best = null;
        let nearest = Infinity;
        this.cy
            .nodes()
            .not(OFF)
            .forEach((n) => {
                if (grown?.has(n.id())) return;
                const p = n.renderedPosition();
                const d = (p.x - mid.x) ** 2 + (p.y - mid.y) ** 2;
                if (d < nearest) {
                    nearest = d;
                    best = n;
                }
            });
        return onScreen(best) ? best : null;
    }

    pinnedIds() {
        const s = this.state.data;
        // before "pinned" was saved, every saved position was a node the analyst moved
        return s.pinned ?? Object.keys(s.positions);
    }

    // Remember where nodes are (so the case opens as it was left). ``places``: a Map of
    // id -> {x, y}, or nodes (their positions now)
    keepPlaces(places, all = false) {
        const now = {};
        if (places instanceof Map) places.forEach((p, id) => (now[id] = [Math.round(p.x), Math.round(p.y)]));
        else places.forEach((n) => (now[n.id()] = [Math.round(n.position('x')), Math.round(n.position('y'))]));
        Object.keys(now)
            .filter((id) => id.startsWith('p:'))
            .forEach((id) => delete now[id]);
        this.state.change((s) => {
            s.pinned = s.pinned ?? Object.keys(s.positions);
            let positions = all ? { ...now } : { ...s.positions, ...now };
            if (all) s.pinned.forEach((id) => s.positions[id] && !now[id] && (positions[id] = s.positions[id]));
            // the cap of the saved view: what is pinned or drawn first
            const ids = Object.keys(positions);
            if (ids.length > 5000) {
                const keep = new Set([...s.pinned, ...this.cy.nodes().map((n) => n.id())]);
                positions = Object.fromEntries(
                    ids
                        .filter((id) => keep.has(id))
                        .slice(0, 5000)
                        .map((id) => [id, positions[id]])
                );
            }
            s.positions = positions;
        });
    }

    // New nodes off the screen (or under the toolbar or a panel): the view moves just enough
    // to show them, never so far that ``keep`` (the node the analyst is at) goes off it; the
    // nodes stay where they are
    bringIntoView(points, keep = null) {
        if (!points.length) return;
        const zoom = this.cy.zoom();
        const pan = this.cy.pan();
        const area = this.viewArea();
        // on screen, in pixels; the toolbar covers the top, the legend and minimap the bottom
        const xs = points.map((p) => p.x * zoom + pan.x);
        const ys = points.map((p) => p.y * zoom + pan.y);
        const box = { x1: area.x1 + 60, x2: area.x2 - 60, y1: 90, y2: area.y2 - 60 };
        let dx = 0;
        let dy = 0;
        if (Math.min(...xs) < box.x1) dx = box.x1 - Math.min(...xs);
        else if (Math.max(...xs) > box.x2) dx = Math.max(box.x2 - Math.max(...xs), box.x1 - Math.min(...xs));
        if (Math.min(...ys) < box.y1) dy = box.y1 - Math.min(...ys);
        else if (Math.max(...ys) > box.y2) dy = Math.max(box.y2 - Math.max(...ys), box.y1 - Math.min(...ys));
        if (keep?.length && !keep.removed()) {
            const k = keep.renderedPosition();
            dx = Math.min(Math.max(dx, box.x1 - k.x), box.x2 - k.x);
            dy = Math.min(Math.max(dy, box.y1 - k.y), box.y2 - k.y);
        }
        if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;
        this.stopZoom();
        this.moved = true;
        this.cy.animate(
            { pan: { x: pan.x + dx, y: pan.y + dy } },
            { duration: motion(450), easing: 'ease-in-out-cubic' }
        );
    }

    // Tidy up. The tree: the nodes the analyst moved go back into it. The web: laid out
    // again. Ctrl+Z puts things back as they were.
    async tidy() {
        const before = { positions: { ...this.state.data.positions }, pinned: [...this.pinnedIds()] };
        const places = new Map(this.cy.nodes().map((n) => [n.id(), { ...n.position() }]));
        const restore = async (view) => {
            this.state.change((s) => {
                s.positions = { ...view.positions };
                s.pinned = [...view.pinned];
            });
            this.cy.nodes().forEach((n) => n.data('pinned', view.pinned.includes(n.id())));
            if (this.layoutName() === 'web') {
                await Promise.all(
                    [...places].map(([id, to]) => {
                        const node = this.cy.getElementById(id);
                        return node.length
                            ? node
                                  .animation({ position: to }, { duration: motion(380) })
                                  .play()
                                  .promise()
                            : null;
                    })
                );
            } else await this.relayout();
        };
        const tidied = async () => {
            if (this.layoutName() === 'web') return this.relayout({ full: true });
            this.state.change((s) => {
                s.positions = {};
                s.pinned = [];
            });
            this.cy.nodes().data('pinned', false);
            return this.relayout();
        };
        await tidied();
        this.history.push({ undo: () => restore(before), redo: tidied });
        this.fit();
    }

    // -----------------------------------------------------------------------
    // Opening and folding
    // -----------------------------------------------------------------------
    // A click selects a node and shows its panel; nothing on the graph moves. What hangs
    // under it opens and folds with its +N / − badge, a double-click or Space.
    onTap(node, at = null) {
        if (this.linking) return this.finishLink(node);
        const kind = node.data('kind');
        if (kind === 'pending') return node.data('status') === 'failed' ? this.dismissPending(node) : undefined;
        if (kind === 'more') return this.loadMore(node, { record: true });
        if (at && this.onBadge(node, at)) return this.toggle(node, { record: true });
        const chip = this.chipAt(node, at);
        if (chip && !chip.more) return this.lookUpChip(node, chip);
        this.openPanel(node);
        this.keepClear(node);
    }

    // The +N / − badge of a node, in the graph's coordinates (tiles.js badgeOf)
    badgeBox(node) {
        const badge = node.data('tile') && this.cy.zoom() >= FAR ? badgeOf(node.data()) : null;
        if (!badge) return null;
        const x1 = node.position('x') - node.width() / 2 + badge.x;
        const y1 = node.position('y') - node.height() / 2 + badge.y;
        return { x1, y1, x2: x1 + badge.w, y2: y1 + badge.h };
    }

    onBadge(node, at) {
        const b = this.badgeBox(node);
        const pad = 3 / Math.min(1, this.cy.zoom());
        return !!b && at.x >= b.x1 - pad && at.x <= b.x2 + pad && at.y >= b.y1 - pad && at.y <= b.y2 + pad;
    }

    // A click beside a node that is on its badge (a badge sticks out of its node)
    badgeAt(at) {
        const near = this.cy
            .nodes()
            .not(OFF)
            .filter((n) => {
                const b = n.boundingBox();
                return at.x >= b.x1 - 40 && at.x <= b.x2 + 40 && at.y >= b.y1 - 20 && at.y <= b.y2 + 20;
            });
        const hit = near.filter((n) => this.onBadge(n, at));
        return hit.length ? hit.first() : null;
    }

    // The pointer over what a click does something else on: a badge, or a chip (lit)
    badgeCursor(node, at) {
        const chip = node && at ? this.chipAt(node, at) : null;
        const over = !!chip || (!!node && !!at && this.onBadge(node, at));
        if (over !== this.overBadge) {
            this.overBadge = over;
            this.canvas.style.cursor = over ? 'pointer' : '';
        }
        if (this.chipOver?.id !== chip?.id) {
            this.chipOver = chip?.id ? { id: chip.id, card: node.id() } : null;
            this.scheduleLanes();
        }
    }

    // -----------------------------------------------------------------------
    // Hover: the node, its links and its neighbours stay bright
    // -----------------------------------------------------------------------
    hover(node, at) {
        // only what touches the node changes (restyling every element is slow on big graphs)
        this.cy.batch(() => {
            node.addClass('hover');
            node.connectedEdges().addClass('lit');
        });
        // close enough to read, a card says it all itself
        if (this.cy.zoom() < FAR || node.data('kind') !== 'card' || node.data('row'))
            this.showTooltip(this.nodeTooltip(node.data()), at);
    }

    unhover() {
        this.cy.batch(() => {
            this.cy.$('.hover').removeClass('hover');
            this.cy.$('edge.lit').not(':selected').removeClass('lit');
        });
        this.hideTooltip();
    }

    nodeTooltip(d) {
        const lines = [];
        if (d.kind === 'identifier') {
            lines.push([typeName(d.type), 'text-gray-500'], [d.display || d.value, 'text-white break-all']);
            if (d.status)
                lines.push([
                    { confirmed: 'Confirmed', important: 'Important', false_positive: 'False positive' }[d.status],
                    'text-purple-300',
                ]);
            if (d.lead === 'open')
                lines.push([`${LEAD_NAMES.open}${d.lead_why ? ` · ${d.lead_why}` : ''}`, 'text-amber-300']);
            else if (d.lead === 'dead_end')
                lines.push([
                    d.lead_auto === 'dead_end' ? 'Dead end: looked up, nothing found' : 'Dead end (you marked it)',
                    'text-gray-400',
                ]);
            if (d.cards > 1)
                lines.push([
                    `In ${d.cards} records${d.link ? ` · ${LINK_NAMES[d.link].toLowerCase()}` : ''}`,
                    'text-gray-400',
                ]);
            else if (d.found_by > 1) lines.push([`Found by ${d.found_by} lookups`, 'text-gray-400']);
            if (d.shared) lines.push([`Also in ${d.shared} other case${d.shared > 1 ? 's' : ''}`, 'text-indigo-300']);
            if (d.hidden && !d.open) lines.push([`${d.hidden} more under it · double-click to open`, 'text-gray-500']);
        } else if (d.kind === 'card') {
            lines.push([`${cardName(d.card)}${d.date ? ` · ${d.date}` : ''}`, 'text-gray-500']);
            lines.push([d.title, 'text-white font-semibold'], [d.subtitle, 'text-gray-300 break-all']);
            for (const [label, value] of (d.facts || []).slice(0, 4))
                lines.push([`${label}: ${value.length > 80 ? `${value.slice(0, 79)}…` : value}`, 'text-gray-400']);
            if (d.card === 'breach' && d.flags?.length) lines.push([`Leaked: ${flagText(d.flags)}`, 'text-red-300']);
            lines.push([
                `Found by ${d.services.map((s) => moduleOf(s).name).join(', ')}${d.found_by > 1 ? ` (${d.found_by} lookups)` : ''}`,
                'text-purple-300',
            ]);
            if (d.chips?.length)
                lines.push([
                    `Holds ${d.chips
                        .slice(0, 3)
                        .map((c) => shortValue(c.type, c.display))
                        .join(', ')}${d.chips.length > 3 ? ` and ${d.chips.length - 3} more` : ''}`,
                    'text-purple-300 break-all',
                ]);
            if (d.hidden && !d.open) lines.push([`${d.hidden} more in it · double-click to open`, 'text-gray-500']);
        } else if (d.kind === 'fact') {
            lines.push([`${d.name} in ${d.count} records`, 'text-gray-500'], [d.label, 'text-white']);
            if (d.link) lines.push([LINK_NAMES[d.link], 'text-gray-400']);
        } else if (d.kind === 'lookup') {
            lines.push([lookupTitle(d), 'text-white']);
            if (d.target) lines.push([String(d.target), 'text-gray-300 break-all']);
            if (d.summary) lines.push([String(d.summary), 'text-gray-400']);
            lines.push([`${d.found} found${d.hidden && !d.open ? `, ${d.hidden} folded` : ''}`, 'text-gray-400']);
            if (d.rerun)
                lines.push([
                    `Re-run ${d.runs.length} times; latest ${window.fmtDateTime?.(d.timestamp) || d.timestamp}`,
                    'text-amber-300',
                ]);
            else if (d.timestamp) lines.push([window.fmtDateTime?.(d.timestamp) || d.timestamp, 'text-gray-500']);
        } else if (d.kind === 'pending') {
            lines.push([d.module_name, 'text-white'], [d.value, 'text-gray-300 break-all']);
            lines.push(
                d.status === 'failed'
                    ? [d.error || 'Failed', 'text-red-300']
                    : [d.label.split('\n')[1] || 'running…', 'text-purple-300']
            );
        } else if (d.kind === 'manual') {
            lines.push([`${typeName(d.type)} · added by you`, 'text-gray-500'], [d.label, 'text-white break-all']);
            if (d.note) lines.push([d.note.length > 200 ? `${d.note.slice(0, 199)}…` : d.note, 'text-gray-300']);
        } else if (d.kind === 'group') {
            lines.push(
                [d.label, 'text-white'],
                [d.section ? `From ${lookupTitle(d)}` : '', 'text-purple-300'],
                [
                    `${d.count} ${d.card ? 'records' : 'identifiers'} · double-click to ${d.open ? 'fold' : 'open'}`,
                    'text-gray-400',
                ]
            );
        } else {
            lines.push([`${d.count} more · click to load the next ones`, 'text-gray-300']);
        }
        return lines;
    }

    edgeTooltip(edge, at) {
        const d = edge.data();
        if (!d.service && !d.label) return;
        const when = d.timestamp ? window.fmtDateTime?.(d.timestamp) || d.timestamp : '';
        const verb =
            { searched: 'Looked up with', found: 'Found by', member: 'Found by', followup: 'Follow-up of' }[d.kind] ||
            '';
        this.showTooltip(
            [
                [d.label || '', 'text-white'],
                [d.service ? `${verb} ${lookupTitle(d)}`.trim() : '', 'text-gray-300'],
                [when, 'text-gray-500'],
            ],
            at
        );
    }

    // lines: [[text, classes]] - set as text, never as HTML
    showTooltip(lines, at) {
        this.tooltip.replaceChildren(
            ...lines
                .filter(([text]) => text)
                .map(([text, cls]) => {
                    const div = document.createElement('div');
                    div.className = cls;
                    div.textContent = text;
                    return div;
                })
        );
        const x = Math.min(at.x + 14, this.root.clientWidth - 300);
        this.tooltip.style.left = `${Math.max(4, x)}px`;
        this.tooltip.style.top = `${at.y + 14}px`;
        this.tooltip.classList.remove('hidden');
    }

    hideTooltip() {
        this.tooltip.classList.add('hidden');
    }
}

Object.assign(GraphView.prototype, editing);
Object.assign(GraphView.prototype, pivoting);
Object.assign(GraphView.prototype, finding);
Object.assign(GraphView.prototype, framing);
Object.assign(GraphView.prototype, snapping);
Object.assign(GraphView.prototype, summing);
Object.assign(GraphView.prototype, laning);
Object.assign(GraphView.prototype, leading);
Object.assign(GraphView.prototype, acting);
Object.assign(GraphView.prototype, painting);
Object.assign(GraphView.prototype, adding);
Object.assign(GraphView.prototype, viewing);
Object.assign(GraphView.prototype, folding);
Object.assign(GraphView.prototype, panelling);
Object.assign(GraphView.prototype, peopling);
Object.assign(GraphView.prototype, timing);
