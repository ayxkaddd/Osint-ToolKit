// The investigation graph: what the server sends (/graph) drawn with Cytoscape: what
// was looked up, the cards (accounts, breaches...) found for it and what each exposed;
// groups opening on click, a node's panel on click, and the summary (summary.js).
// Editing (hide, remove, add, link, undo) is in edit.js; the saved view in state.js.
import { adding } from './add.js';
import { CARD_KINDS, FACT_KINDS, FLAG_NAMES, MANUAL_TYPES, OFF, cardColor, stylesheet, typeColor } from './style.js';
import { faIcon } from '../lib/icons.js';
import { box, overlaps, placeNew, spanningTree, treeLayout } from './layout.js';
import { History, SavedView } from './state.js';
import { editing } from './edit.js';
import { pivoting } from './pivot.js';
import { finding } from './find.js';
import { framing } from './chrome.js';
import { snapping } from './snap.js';
import { summing } from './summary.js';
import { laning } from './lanes.js';
import { LEAD_NAMES, LINK_NAMES, leading } from './leads.js';
import { acting } from './actions.js';
import { FAR, badgeOf, painting, shortValue, tileOf } from './tiles.js';

const REDUCED_MOTION = window.matchMedia('(prefers-reduced-motion: reduce)');
const motion = (ms) => (REDUCED_MOTION.matches ? 0 : ms);
// overshoots a little and settles: children spring out of their parent
const SPRING = 'cubic-bezier(0.34, 1.4, 0.64, 1)';
const LABEL_MAX = 36;
// more nodes than this moving at once are put in place without animating
const ANIMATE_MAX = 80;

export const clip = (text, max = LABEL_MAX) => {
    const s = String(text ?? '').replace(/\s+/g, ' ');
    return s.length > max ? `${s.slice(0, max - 1)}…` : s;
};
// moduleInfo and methodLabel: result_renderers.js (a classic script on every page)
const moduleOf = (service) =>
    typeof moduleInfo === 'function' ? moduleInfo(service) : { name: service || 'Lookup', icon: 'terminal' };
const methodName = (method) => (typeof methodLabel === 'function' ? methodLabel(method) : method || '');
export const typeName = (type) => MANUAL_TYPES[type]?.label || (window.ENTITY_LABELS || {})[type] || type;
const esc = (value) => window.escapeHtml(value);

function lookupTitle(node) {
    const info = moduleOf(node.service);
    const method = methodName(node.method);
    const generic = !method || ['run', 'upload'].includes(node.method);
    if (generic || info.name.toLowerCase().includes(method.toLowerCase())) return info.name;
    // "WHOIS lookup" says it all; "WHOIS · WHOIS lookup" twice
    if (method.toLowerCase().includes(info.name.toLowerCase())) return method;
    return `${info.name} · ${method}`;
}

export const cardName = (kind) => CARD_KINDS[kind]?.label || 'Record';
const flagText = (flags) => (flags || []).map((f) => FLAG_NAMES[f] || f).join(', ');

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

    // The part of the canvas, in pixels, that no panel covers: the summary on the left,
    // a node's panel on the right
    viewArea() {
        const width = this.canvas.clientWidth;
        const x1 = this.summaryOpen() ? this.summary.offsetLeft + this.summary.offsetWidth + 12 : 0;
        const x2 = this.panel.classList.contains('hidden') ? width : width - this.panel.offsetWidth;
        return x2 - x1 < 200
            ? { x1: 0, x2: width, y1: 0, y2: this.canvas.clientHeight }
            : { x1, x2, y1: 0, y2: this.canvas.clientHeight };
    }

    // The zoom and pan that show ``eles`` in that part, ``padding`` pixels from its edges
    fitView(eles, padding = 64, maxZoom = this.cy.maxZoom()) {
        const b = eles.boundingBox();
        const area = this.viewArea();
        const w = Math.max(40, area.x2 - area.x1 - padding * 2);
        const h = Math.max(40, area.y2 - area.y1 - padding * 2);
        const zoom = Math.max(this.cy.minZoom(), Math.min(maxZoom, w / Math.max(b.w, 1), h / Math.max(b.h, 1)));
        return {
            zoom,
            pan: {
                x: (area.x1 + area.x2) / 2 - (b.x1 + b.w / 2) * zoom,
                y: (area.y1 + area.y2) / 2 - (b.y1 + b.h / 2) * zoom,
            },
        };
    }

    // A node in the middle of that part
    centerOn(node, { zoom = this.cy.zoom(), duration = motion(300) } = {}) {
        this.stopZoom();
        this.cy.stop();
        this.moved = true;
        const area = this.viewArea();
        const p = node.position();
        const pan = { x: (area.x1 + area.x2) / 2 - p.x * zoom, y: (area.y1 + area.y2) / 2 - p.y * zoom };
        this.cy.animate({ zoom, pan }, { duration, easing: 'ease-in-out-cubic' });
    }

    // The node whose panel just opened, out from under the panel (or the summary)
    keepClear(node) {
        const area = this.viewArea();
        const b = node.renderedBoundingBox({ includeLabels: true });
        const margin = 40;
        let dx = 0;
        if (b.w > area.x2 - area.x1 - margin * 2) dx = (area.x1 + area.x2) / 2 - (b.x1 + b.x2) / 2;
        else if (b.x2 > area.x2 - margin) dx = area.x2 - margin - b.x2;
        else if (b.x1 < area.x1 + margin) dx = area.x1 + margin - b.x1;
        if (Math.abs(dx) < 1) return;
        this.stopZoom();
        this.cy.stop();
        this.moved = true;
        const pan = this.cy.pan();
        this.cy.animate({ pan: { x: pan.x + dx, y: pan.y } }, { duration: motion(250), easing: 'ease-in-out-cubic' });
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
            const { id, source, target, kind, service, method, timestamp, label, card } = edge;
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
            data.head = `Same ${String(node.name || 'fact').toLowerCase()} in ${node.count} records`;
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
        // the lanes, grids and clusters under the graph (lanes.js) follow it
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

    zoomIn() {
        this.zoomBy(1.4, this.center());
    }

    zoomOut() {
        this.zoomBy(1 / 1.4, this.center());
    }

    // Smooth zoom: every wheel notch, pinch or button moves a target, and the view eases
    // towards it a little each frame, keeping the point under the pointer where it is
    // (Cytoscape's own wheel zoom jumps a step per notch)
    zoomBy(factor, at) {
        const cy = this.cy;
        if (!cy) return;
        this.moved = true;
        const z = this.zooming || (this.zooming = { target: cy.zoom(), at, frame: 0, last: 0 });
        z.target = Math.min(cy.maxZoom(), Math.max(cy.minZoom(), z.target * factor));
        z.at = at;
        if (!motion(1)) {
            cy.zoom({ level: z.target, renderedPosition: at });
            this.zooming = null;
            return;
        }
        if (z.frame) return;
        cy.stop();
        z.last = performance.now();
        const step = (time) => {
            // eased by time, not frames: settled in about 0.4 s however fast the screen draws
            const done = 1 - Math.exp(-(time - z.last) / 90);
            z.last = time;
            const now = cy.zoom();
            const next = Math.abs(z.target - now) < z.target * 0.003 ? z.target : now + (z.target - now) * done;
            cy.zoom({ level: next, renderedPosition: z.at });
            if (next === z.target) {
                this.zooming = null;
                return;
            }
            z.frame = requestAnimationFrame(step);
        };
        z.frame = requestAnimationFrame(step);
    }

    // a zoom still easing stops (fit, focus and moving to new nodes take the view over)
    stopZoom() {
        if (this.zooming?.frame) cancelAnimationFrame(this.zooming.frame);
        this.zooming = null;
    }

    // Scrolling on the canvas: two fingers on a touchpad move the graph, as on a page; a
    // pinch (the browser sends it as Ctrl + scroll), Ctrl + scroll and a mouse wheel zoom;
    // Shift + scroll moves it sideways
    onWheel(e) {
        // the side panel, tray and lists scroll as usual (the selected node's bar is the graph's)
        if (!this.cy || !e.target.closest('.graph-canvas, .graph-actions')) return;
        e.preventDefault();
        e.stopPropagation(); // before Cytoscape's own wheel zoom
        const box = this.canvas.getBoundingClientRect();
        // read before the deltas: Firefox says "lines" for a mouse wheel only when asked first
        const mode = e.deltaMode;
        const unit = mode === 1 ? 16 : mode === 2 ? box.height : 1; // lines, pages, pixels
        let dx = e.deltaX * unit;
        let dy = e.deltaY * unit;
        const at = { x: e.clientX - box.left, y: e.clientY - box.top };
        if (e.ctrlKey) return this.zoomBy(Math.exp(-dy * 0.012), at);
        if (e.shiftKey && !dx) [dx, dy] = [dy, 0];
        if (!e.shiftKey && this.isMouseWheel(e, mode)) return this.zoomBy(Math.exp(-dy * 0.0025), at);
        this.stopZoom();
        this.moved = true;
        this.cy.panBy({ x: -dx, y: -dy });
    }

    // A mouse wheel's notch, not a touchpad's scroll. Firefox gives a wheel's in lines;
    // Chrome in pixels, in steps of 120 (wheelDelta) with nothing sideways. A touchpad's
    // gesture is many small, uneven steps: once one is seen, the next half second is the
    // touchpad's too (a step of 120 can happen in it)
    isMouseWheel(e, mode) {
        const now = performance.now();
        if (mode === 1 || mode === 2) return true;
        if (now - (this.touchpadAt || 0) < 500) {
            this.touchpadAt = now;
            return false;
        }
        const notch = e.wheelDeltaY;
        const wheel =
            !e.deltaX &&
            (notch
                ? Math.abs(notch) >= 120 && notch % 120 === 0
                : Math.abs(e.deltaY) >= 50 && Number.isInteger(e.deltaY));
        if (!wheel) this.touchpadAt = now;
        return wheel;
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
        const { positions: tree, parentOf, decor } = treeLayout(this.cy, this.fullTree());
        this.parentOf = parentOf;
        this.scheduleSnapshot();
        const web = this.layoutName() === 'web';
        this.cy.edges().toggleClass('web', web);
        // lanes, grids and clusters are the tree's
        this.decor = web ? null : decor;
        if (web) this.cy.edges().removeClass('in-grid');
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

    async toggle(node, options = {}) {
        if (node.data('busy')) return;
        if (node.data('open') && node.outgoers('node').length) await this.fold(node, options);
        else await this.open(node, options);
        // its panel's Fold / +N button says what it does now
        if (this.panelNode === node.id() && node.inside()) this.openPanel(node);
    }

    // record: remember it in the saved view and in undo; quiet: no animation or layout
    // (several at once while the saved view is put back)
    // prefetched: the page of graph/expand, already asked for (restoreView)
    async open(node, { record = false, quiet = false, prefetched = null } = {}) {
        const id = node.id();
        let added;
        if (this.stash.has(id)) {
            const saved = this.stash.get(id);
            this.stash.delete(id);
            const ids = new Set(this.cy.nodes().map((n) => n.id()));
            const nodes = saved.filter((e) => e.group === 'nodes' && !ids.has(e.data.id));
            nodes.forEach((e) => ids.add(e.data.id));
            const edges = saved.filter(
                (e) =>
                    e.group === 'edges' &&
                    ids.has(e.data.source) &&
                    ids.has(e.data.target) &&
                    !this.cy.getElementById(e.data.id).length
            );
            added = this.cy.add([...nodes, ...edges]);
        } else {
            if (['lookup', 'identifier', 'card', 'fact'].includes(node.data('kind')) && !node.data('hidden')) return;
            node.data('busy', true);
            try {
                const page = prefetched || (await this.api('graph/expand', { node: id }));
                added = this.cy.add(this.elements(page.nodes, page.edges));
            } catch (error) {
                window.showTemporaryNotification?.(`Could not open it: ${error.message}`, 'error');
                return;
            } finally {
                node.data('busy', false);
            }
        }
        this.setData(node, { open: true, hidden: 0 });
        this.attachManualEdges();
        if (record) {
            this.state.change((s) => {
                s.collapsed = s.collapsed.filter((x) => x !== id);
                if (!s.expanded.includes(id)) s.expanded.push(id);
            });
            this.history.push({ undo: () => this.foldById(id), redo: () => this.openById(id) });
        }
        if (quiet) return;
        await this.grow(added.nodes(), node, null, { anchor: id });
    }

    async loadMore(more, { record = false, quiet = false, prefetched = null } = {}) {
        if (more.data('busy')) return;
        more.data('busy', true);
        let page;
        try {
            page = prefetched || (await this.api('graph/expand', { node: more.id() }));
        } catch (error) {
            more.data('busy', false);
            window.showTemporaryNotification?.(`Could not load more: ${error.message}`, 'error');
            return;
        }
        const from = more.position();
        if (more.data('of')) this.placeHints.set(more.data('of'), { ...from });
        more.remove();
        const added = this.cy.add(this.elements(page.nodes, page.edges));
        this.attachManualEdges();
        if (record) this.state.add('expanded', more.id());
        if (quiet) return;
        this.applyVisibility();
        await this.grow(added.nodes(), null, from, { anchor: more.data('of') });
    }

    // New nodes start small and clear at their parent and spring out to their places.
    // ``anchor``, ``reveal``: as relayout's (the view keeps the anchor still, then shows them)
    async grow(nodes, parent, from = null, { anchor = parent?.id(), reveal = true } = {}) {
        nodes.forEach((n) => {
            // opened again: it goes back to where it was
            if (n.data('placed')) {
                n.scratch('_to', { ...n.position() });
                n.data('placed', false);
            }
            // from the parent given, else from what links to it, else the middle of the screen
            const origin = n.incomers('node').not(nodes).first();
            const start = from || parent?.position() || (origin.length ? origin.position() : this.modelCenter());
            n.position({ x: start.x, y: start.y });
        });
        this.applyVisibility();
        this.refreshFoldable(this.cy.nodes());
        this.updateStats();
        await this.relayout({ grown: new Set(nodes.map((n) => n.id())), anchor, reveal });
    }

    // What hangs only under this node, in the tree: what folds into it. A node another
    // branch also links to stays (with what hangs under it).
    branch(node, parentOf = this.fullTree().parentOf) {
        const children = new Map();
        parentOf.forEach((parent, child) => {
            if (!children.has(parent)) children.set(parent, []);
            children.get(parent).push(child);
        });
        const under = new Set();
        const collect = (id) =>
            (children.get(id) || []).forEach((child) => {
                under.add(child);
                collect(child);
            });
        collect(node.id());
        let changed = true;
        while (changed) {
            changed = false;
            for (const id of [...under]) {
                const elsewhere = this.cy
                    .getElementById(id)
                    .incomers('node')
                    .some((src) => src.id() !== node.id() && !under.has(src.id()));
                if (elsewhere) {
                    const keep = new Set([id]);
                    const gather = (k) => (children.get(k) || []).forEach((c) => (keep.add(c), gather(c)));
                    gather(id);
                    keep.forEach((k) => under.delete(k));
                    changed = true;
                }
            }
        }
        return this.cy.nodes().filter((n) => under.has(n.id()));
    }

    async fold(node, { record = false, quiet = false } = {}) {
        const id = node.id();
        const folding = this.branch(node);
        if (!folding.length) {
            // all that is under it hangs under other nodes too: nothing would go
            if (!quiet)
                window.showTemporaryNotification?.(
                    'Nothing to fold: what is under it is also under other nodes',
                    'info'
                );
            return;
        }
        if (record) {
            this.state.change((s) => {
                s.expanded = s.expanded.filter((x) => x !== id);
                if (!s.collapsed.includes(id)) s.collapsed.push(id);
            });
            this.history.push({ undo: () => this.openById(id), redo: () => this.foldById(id) });
        }
        const edges = folding.connectedEdges();
        // what its +N badge says: the nodes right under it that fold away
        const { parentOf } = this.fullTree();
        const under = folding.filter((n) => parentOf.get(n.id()) === id).length;
        this.stash.set(node.id(), [...folding.jsons(), ...edges.jsons()]);
        node.data('busy', true);
        const duration = quiet || folding.length > ANIMATE_MAX ? 0 : motion(220);
        if (duration) {
            await Promise.all(
                folding.map((n) =>
                    n.animation({ position: node.position() }, { duration, easing: 'ease-in-cubic' }).play().promise()
                )
            );
        }
        if (folding.some((n) => n.id() === this.panelNode)) this.closePanel();
        this.cy.remove(folding);
        node.data('busy', false);
        this.setData(node, { open: false, hidden: Math.max(node.data('hidden') || 0, under) });
        if (quiet) return;
        this.refreshFoldable(this.cy.nodes());
        this.updateStats();
        await this.relayout({ anchor: id });
    }

    async openById(id) {
        const node = this.cy.getElementById(id);
        if (node.length && !(node.data('open') && node.outgoers('node').length)) await this.open(node);
        this.state.change((s) => {
            s.collapsed = s.collapsed.filter((x) => x !== id);
            if (!s.expanded.includes(id)) s.expanded.push(id);
        });
    }

    async foldById(id) {
        const node = this.cy.getElementById(id);
        if (node.length && node.data('open')) await this.fold(node);
        this.state.change((s) => {
            s.expanded = s.expanded.filter((x) => x !== id);
            if (!s.collapsed.includes(id)) s.collapsed.push(id);
        });
    }

    // Everything folded at once: one layout, and one step to undo
    async collapseAll() {
        const ids = await this.foldMany(
            this.cy
                .nodes('[kind = "lookup"], [kind = "group"], [kind = "card"], [kind = "identifier"]')
                .filter((n) => n.data('open') && n.outgoers('node').length)
                .map((n) => n.id())
        );
        if (!ids.length) return;
        this.history.push({ undo: () => this.openMany(ids), redo: () => this.foldMany(ids) });
        this.fit();
    }

    // Fold these quietly, the deepest first (each keeps what is folded inside it), then lay
    // out once; the ones that folded
    async foldMany(ids) {
        const { parentOf } = this.fullTree();
        const depth = (id) => {
            let d = 0;
            for (let at = id; parentOf.has(at); at = parentOf.get(at)) d++;
            return d;
        };
        const folded = [];
        for (const id of [...ids].sort((a, b) => depth(b) - depth(a))) {
            const node = this.cy.getElementById(id);
            if (!node.inside() || !node.data('open') || !node.outgoers('node').length) continue;
            await this.fold(node, { quiet: true });
            if (!node.data('open')) folded.push(id);
        }
        this.state.change((s) => {
            s.expanded = s.expanded.filter((x) => !folded.includes(x));
            s.collapsed = [...new Set([...s.collapsed, ...folded])];
        });
        this.afterFolding();
        await this.relayout({ animate: false });
        return folded;
    }

    // Open these again quietly, the outermost first, then lay out once
    async openMany(ids) {
        for (const id of [...ids].reverse()) {
            const node = this.cy.getElementById(id);
            if (node.length && !node.data('open')) await this.open(node, { quiet: true });
        }
        this.state.change((s) => {
            s.collapsed = s.collapsed.filter((x) => !ids.includes(x));
            s.expanded = [...new Set([...s.expanded, ...ids])];
        });
        this.applyVisibility();
        this.afterFolding();
        await this.relayout({ animate: false });
    }

    afterFolding() {
        this.refreshFoldable(this.cy.nodes());
        this.updateStats();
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

    // -----------------------------------------------------------------------
    // Side panel
    // -----------------------------------------------------------------------
    closePanel() {
        this.panel.classList.add('hidden');
        this.panelNode = null;
    }

    async openPanel(node) {
        const id = node.id();
        this.panelNode = id;
        this.panel.classList.remove('hidden');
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
    }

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
    }

    // Open or fold what is under the node, from its panel
    panelToggle(d) {
        const node = this.cy.getElementById(d.id);
        if (!node.length || !['identifier', 'card', 'lookup', 'group'].includes(node.data('kind'))) return '';
        const open = node.data('open') && node.outgoers('node').length;
        const hidden = node.data('kind') === 'group' ? node.data('count') : node.data('hidden');
        if (!open && !hidden) return '';
        const title = open ? 'Fold what is under it' : `Show the ${hidden} under it`;
        return `<button type="button" data-panel-toggle class="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-gray-800 text-xs text-gray-300 hover:text-white hover:border-purple-500" title="${window.escapeAttr(title)}"><i class="${faIcon(open ? 'compress' : 'expand')} w-3.5 text-[12px] text-center" aria-hidden="true"></i>${open ? 'Fold' : `+${esc(hidden)}`}</button>`;
    }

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
        if (d.kind === 'fact') {
            return [
                `<p class="text-gray-300">The same ${esc(d.name.toLowerCase())} is in ${esc(d.count)} records: they may be the same person.</p>`,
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
    }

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
    }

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
    }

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
                    ${link ? `<a href="${window.escapeAttr(link)}" target="_blank" rel="noopener noreferrer" class="block text-xs text-purple-300 hover:text-white break-all">${esc(d.url)}</a>` : ''}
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
            facts,
            addFields,
            section('Its identifiers', own),
            section('What it holds', holds),
            section('Shares with other records', shared),
            section('Found for', (details.subject || []).map(nodeRow).join('')),
            section('Found by', (details.lookups || []).map(lookupRow).join('')),
            section('Also in other cases', elsewhere),
        ].join('');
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
