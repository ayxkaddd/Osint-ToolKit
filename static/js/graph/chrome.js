// Around the graph: the web layout and the switch between layouts, the legend, the
// minimap, exports (PNG, SVG, JSON, GEXF) and the picture kept for the case report.
// Methods of GraphView (view.js).
import { LEVEL_LINES, CARD_KINDS, FACT_KINDS, MANUAL_TYPES, OFF, TYPE_ICONS, iconUri } from './style.js';
import { tileOf, tileSvg } from './tiles.js';
import { arrowHead } from './lanes.js';
import { typeName } from './view.js';

const esc = (value) => window.escapeHtml(value);
const attr = (value) => window.escapeAttr(value);
const REDUCED_MOTION = window.matchMedia('(prefers-reduced-motion: reduce)');
const motion = (ms) => (REDUCED_MOTION.matches ? 0 : ms);
const SNAPSHOT_DELAY = 8000;

export const framing = {
    // -----------------------------------------------------------------------
    // Layouts: the tree (layout.js) or a web where shared identifiers pull branches together
    // -----------------------------------------------------------------------
    layoutName() {
        return this.state.data.layout === 'web' && window.cytoscapeFcose ? 'web' : 'tree';
    },

    async toggleLayout() {
        const web = this.layoutName() !== 'web';
        this.state.change((s) => {
            s.layout = web ? 'web' : 'tree';
        });
        this.updateToolbar();
        await this.relayout({ full: true });
        this.fit();
    },

    // fcose with the nodes the analyst placed held where they are
    runWeb({ animate = true, grown = null, fresh = false } = {}) {
        const drawn = this.cy.elements().not(OFF);
        const nodes = drawn.nodes();
        const fixed = nodes
            .filter((n) => n.data('pinned'))
            .map((n) => ({ nodeId: n.id(), position: { ...n.position() } }));
        const duration = animate ? motion(500) : 0;
        const layout = drawn.layout({
            name: 'fcose',
            quality: 'default',
            randomize: fresh && !fixed.length,
            animate: duration > 0 ? 'end' : false,
            animationDuration: duration,
            animationEasing: 'ease-out-cubic',
            fit: false,
            nodeDimensionsIncludeLabels: true,
            packComponents: true,
            nodeRepulsion: () => 30000,
            idealEdgeLength: (edge) => (edge.data('kind') === 'member' ? 120 : 190),
            edgeElasticity: () => 0.4,
            fixedNodeConstraint: fixed.length ? fixed : undefined,
        });
        const done = layout.promiseOn('layoutstop');
        layout.run();
        return done.then(() => {
            if (!grown?.size) return null;
            const fresh = nodes.filter((n) => grown.has(n.id()));
            return Promise.all(
                fresh.map((n) =>
                    n
                        .animation(
                            { style: { opacity: 1, width: n.data('w'), height: n.data('h') } },
                            { duration: motion(250) }
                        )
                        .play()
                        .promise()
                        .then(() => n.removeStyle('opacity width height'))
                )
            );
        });
    },

    // -----------------------------------------------------------------------
    // Legend: the kinds of node drawn now
    // -----------------------------------------------------------------------
    renderLegend() {
        // folded away: drawn when it is opened (toggleLegend)
        if (this.legendBody.classList.contains('hidden')) {
            this.legendShown = null;
            return;
        }
        const counts = new Map();
        const cards = new Map();
        const facts = new Map();
        this.cy
            .nodes()
            .not(OFF)
            .forEach((n) => {
                const d = n.data();
                if (d.kind === 'identifier' || d.kind === 'manual') counts.set(d.type, (counts.get(d.type) || 0) + 1);
                if (d.kind === 'card') cards.set(d.card, (cards.get(d.card) || 0) + 1);
                if (d.kind === 'fact') facts.set(d.fact, (facts.get(d.fact) || 0) + 1);
            });
        const row = (icon, label, count) => `
                <div class="flex items-center gap-2">
                    <img src="${attr(iconUri(icon, '#9a9db2', 1))}" alt="" class="w-4 h-4 shrink-0">
                    <span class="flex-1 truncate">${esc(label)}</span><span class="text-gray-500">${count}</span>
                </div>`;
        const most = (map) => [...map.entries()].sort((a, b) => b[1] - a[1]);
        const cardRows = most(cards)
            .map(([kind, count]) =>
                row(CARD_KINDS[kind]?.icon || 'file-lines', CARD_KINDS[kind]?.plural || kind, count)
            )
            .join('');
        const factRows = most(facts)
            .map(([kind, count]) =>
                row(
                    FACT_KINDS[kind]?.icon || 'link',
                    `Shared ${(FACT_KINDS[kind]?.label || kind).toLowerCase()}`,
                    count
                )
            )
            .join('');
        const rows = most(counts)
            .map(([type, count]) =>
                row(MANUAL_TYPES[type]?.icon || TYPE_ICONS[type] || 'circle', typeName(type), count)
            )
            .join('');
        const shapes = `
            <div class="flex items-center gap-2"><span class="w-4 h-3 rounded-sm bg-purple-500/30 shrink-0"></span>Click to look it up</div>
            ${
                this.cy.nodes('[kind = "identifier"][lead = "open"][?lead_top]').not(OFF).length
                    ? '<div class="flex items-center gap-2"><span class="w-4 h-3 flex items-center justify-center shrink-0"><span class="w-2 h-2 rounded-full bg-amber-400"></span></span>Look up next (G)</div>'
                    : ''
            }
            <div class="flex items-center gap-2"><span class="w-4 h-0 border-t border-dashed border-gray-500 shrink-0"></span>Also linked here</div>
            <div class="flex items-center gap-2"><span class="w-4 flex flex-col gap-[3px] shrink-0"><span class="h-[3px] bg-gray-400"></span><span class="h-px bg-gray-600"></span></span>Strong, weak evidence</div>
            <div class="flex items-center gap-2"><span class="w-4 h-0 border-t border-dashed border-purple-300 shrink-0"></span>Your link</div>`;
        const divider = (inner) =>
            inner ? `<div class="mt-1.5 pt-1.5 border-t border-gray-800 space-y-1">${inner}</div>` : '';
        const html =
            (cardRows || '') +
            (cardRows ? divider(rows) : rows) +
            divider(factRows) +
            `<div class="mt-1.5 pt-1.5 border-t border-gray-800 space-y-1 text-gray-400">${shapes}</div>`;
        if (html === this.legendShown) return;
        this.legendShown = html;
        this.legendBody.innerHTML = html;
    },

    toggleLegend() {
        const open = this.legendBody.classList.toggle('hidden');
        if (!open) this.renderLegend();
        try {
            localStorage.setItem('graphLegend', open ? 'closed' : 'open');
        } catch {
            /* not kept: private window */
        }
    },

    // -----------------------------------------------------------------------
    // Minimap: the whole graph small, and where the screen is on it
    // -----------------------------------------------------------------------
    // The nodes and links are drawn once they stop moving (``nodesMoved``: not on every frame
    // of an animation); panning and zooming only draw the frame of the screen over them
    drawMinimap(nodesMoved = true) {
        if (nodesMoved) {
            this.minimapDirty = true;
            clearTimeout(this.minimapSettle);
            this.minimapSettle = setTimeout(() => {
                this.minimapSettle = null;
                this.drawMinimap(false);
            }, 150);
            if (this.minimapBase) return;
        }
        if (this.minimapQueued) return;
        this.minimapQueued = true;
        // at most every 80 ms: while zooming, every frame was a noticeable cost
        const wait = Math.max(0, 80 - (performance.now() - (this.minimapAt || 0)));
        setTimeout(() => requestAnimationFrame(() => this.paintMinimap()), wait);
    },

    paintMinimap() {
        {
            this.minimapQueued = false;
            this.minimapAt = performance.now();
            const canvas = this.minimap;
            if (!this.cy || canvas.closest('.hidden')) return;
            const ratio = window.devicePixelRatio || 1;
            const width = canvas.clientWidth;
            const height = canvas.clientHeight;
            const settled = this.minimapDirty && !this.minimapSettle;
            if (settled || !this.minimapBase || this.minimapBase.width !== width * ratio) {
                this.minimapDirty = false;
                this.minimapBase = this.drawMinimapBase(width, height, ratio);
            }
            // resized only when its size changed (resizing a canvas reallocates it)
            if (canvas.width !== width * ratio || canvas.height !== height * ratio) {
                canvas.width = width * ratio;
                canvas.height = height * ratio;
            }
            const ctx = canvas.getContext('2d');
            ctx.setTransform(1, 0, 0, 1, 0, 0);
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            ctx.drawImage(this.minimapBase, 0, 0);
            const frame = this.minimapFrame;
            if (!frame) return;
            ctx.scale(ratio, ratio);
            const view = this.cy.extent();
            ctx.strokeStyle = '#a855f7';
            ctx.lineWidth = 1.2;
            ctx.strokeRect(
                view.x1 * frame.scale + frame.ox,
                view.y1 * frame.scale + frame.oy,
                view.w * frame.scale,
                view.h * frame.scale
            );
        }
    },

    drawMinimapBase(width, height, ratio) {
        const base = document.createElement('canvas');
        base.width = width * ratio;
        base.height = height * ratio;
        const ctx = base.getContext('2d');
        ctx.scale(ratio, ratio);
        const nodes = this.cy.nodes().not(OFF);
        this.minimapFrame = null;
        if (!nodes.length) return base;
        const box = nodes.boundingBox();
        const scale = Math.min((width - 12) / Math.max(box.w, 1), (height - 12) / Math.max(box.h, 1));
        const ox = (width - box.w * scale) / 2 - box.x1 * scale;
        const oy = (height - box.h * scale) / 2 - box.y1 * scale;
        this.minimapFrame = { scale, ox, oy };
        ctx.strokeStyle = 'rgba(75,85,99,.5)';
        ctx.lineWidth = 0.5;
        ctx.beginPath();
        this.cy
            .edges()
            .not(OFF)
            .forEach((e) => {
                const a = e.source().position();
                const b = e.target().position();
                ctx.moveTo(a.x * scale + ox, a.y * scale + oy);
                ctx.lineTo(b.x * scale + ox, b.y * scale + oy);
            });
        ctx.stroke();
        nodes.forEach((n) => {
            const p = n.position();
            const d = n.data();
            const w = Math.max(d.w * scale, 2);
            const h = Math.max(d.h * scale, 1.5);
            ctx.fillStyle = d.root ? '#dfe0e8' : '#6e7189';
            ctx.fillRect(p.x * scale + ox - w / 2, p.y * scale + oy - h / 2, w, h);
        });
        return base;
    },

    // Click or drag on the minimap: that place in the middle of the screen
    minimapPan(e) {
        const frame = this.minimapFrame;
        if (!frame) return;
        const box = this.minimap.getBoundingClientRect();
        const x = (e.clientX - box.left - frame.ox) / frame.scale;
        const y = (e.clientY - box.top - frame.oy) / frame.scale;
        const zoom = this.cy.zoom();
        this.moved = true;
        this.cy.pan({ x: this.canvas.clientWidth / 2 - x * zoom, y: this.canvas.clientHeight / 2 - y * zoom });
    },

    // -----------------------------------------------------------------------
    // The toolbar's "more" menu (M), the list of what is on screen, and whether the view
    // is saved
    // -----------------------------------------------------------------------
    moreMenu(button) {
        const s = this.state.data;
        const gone = s.hidden.length + s.removed.length;
        window.openContextMenu(
            button,
            [
                { label: 'Add: type anything (T)', icon: 'fa-plus', onClick: () => setTimeout(() => this.openAdd()) },
                {
                    label: 'Add with a note, a link, a picture (N)',
                    icon: 'fa-pencil',
                    onClick: () => this.nodeDialog({}),
                },
                { label: 'Link two nodes (L)', icon: 'fa-bezier-curve', onClick: () => this.startLink() },
                { divider: true },
                { label: 'Nodes on screen…', icon: 'fa-list', onClick: () => this.nodeList() },
                {
                    label: `Hidden and removed nodes (${gone || 'none'})`,
                    icon: 'fa-eye-slash',
                    onClick: () => this.toggleTray(),
                },
                { divider: true },
                { label: 'Tidy up: moved nodes back in place', icon: 'fa-wand-sparkles', onClick: () => this.tidy() },
                { label: 'Fold everything', icon: 'fa-compress', onClick: () => this.collapseAll() },
                { label: 'Snapping', icon: 'fa-magnet', checked: this.snapEnabled(), onClick: () => this.toggleSnap() },
                { divider: true },
                { label: 'Reload the graph', icon: 'fa-arrows-rotate', onClick: () => this.reload() },
                { label: 'Keys (?)', icon: 'fa-keyboard', onClick: () => this.showKeys() },
            ],
            'More'
        );
    },

    // Every node drawn, to filter by name and go to
    nodeList() {
        const nodes = this.cy
            .nodes()
            .not(OFF)
            .filter((n) => n.data('kind') !== 'more')
            .map((n) => ({
                id: n.id(),
                kind:
                    n.data('kind') === 'identifier' || n.data('kind') === 'manual'
                        ? typeName(n.data('type'))
                        : n.data('kind') === 'card'
                          ? CARD_KINDS[n.data('card')]?.label || 'Record'
                          : n.data('kind') === 'lookup'
                            ? 'Lookup'
                            : n.data('kind') === 'group'
                              ? 'Group'
                              : FACT_KINDS[n.data('fact')]?.label || 'Shared',
                label: String(n.data('label') || n.id()).replace(/\n/g, ' · '),
            }));
        const form = this.dialog(
            `Nodes on screen (${nodes.length})`,
            `<input type="search" name="filter" class="field field-sm w-full" placeholder="Filter by name or type" aria-label="Filter the nodes">
            <div data-node-list class="max-h-[55vh] overflow-y-auto custom-scrollbar -mx-2"></div>`,
            null
        );
        const list = form.querySelector('[data-node-list]');
        const draw = () => {
            const q = form.elements.filter.value.trim().toLowerCase();
            const shown = nodes.filter((n) => !q || `${n.kind} ${n.label}`.toLowerCase().includes(q)).slice(0, 500);
            list.innerHTML = shown.length
                ? shown
                      .map(
                          (
                              n
                          ) => `<button type="button" data-node-go="${attr(n.id)}" class="w-full flex items-baseline gap-2 px-2 py-1.5 rounded-md text-left text-sm hover:bg-gray-800">
                        <span class="text-xs text-gray-500 w-28 shrink-0 truncate">${esc(n.kind)}</span><span class="min-w-0 text-gray-200 break-all">${esc(n.label)}</span></button>`
                      )
                      .join('')
                : '<p class="px-2 py-1.5 text-sm text-gray-500">Nothing matches.</p>';
        };
        form.elements.filter.addEventListener('input', draw);
        list.addEventListener('click', (e) => {
            const go = e.target.closest('[data-node-go]');
            if (!go) return;
            form.querySelector('[data-dialog-close]').click();
            this.focusNode(go.dataset.nodeGo);
        });
        draw();
    },

    // The toolbar's "Saved" (state.js says when it changes); a failed save is tried again
    // on a click, a conflict loads the view the other tab saved
    showSaveStatus(status) {
        const el = this.root.querySelector('[data-save-status]');
        if (!el) return;
        const text = {
            saved: 'Saved',
            unsaved: 'Unsaved',
            saving: 'Saving…',
            failed: 'Not saved · retry',
            conflict: 'Changed in another tab',
        }[status];
        if (el.textContent !== text) el.textContent = text;
        const problem = status === 'failed' || status === 'conflict';
        el.classList.toggle('text-amber-300', problem);
        el.title = problem
            ? status === 'conflict'
                ? 'The view was saved in another tab since this one loaded it: click to load that view'
                : 'The view could not be saved: click to try again'
            : 'The view (what is open, moved, hidden, added) saves itself';
    },

    async saveStatus() {
        if (this.state.conflict) {
            const ok = await window.appConfirm(
                "The graph view was changed in another tab. Load that view? What you changed here since then isn't kept.",
                { title: 'Changed in another tab', confirmLabel: 'Load it' }
            );
            if (ok) await this.load();
        } else if (this.state.failed) await this.state.flush();
    },

    // -----------------------------------------------------------------------
    // Exports
    // -----------------------------------------------------------------------
    exportMenu(button) {
        // with noise and false positives when the filter shows them
        const noise = this.state.data.filters?.noise ? '&noise=1' : '';
        const base = `/api/investigations/${encodeURIComponent(this.investigationId)}/graph/export`;
        window.openContextMenu(
            button,
            [
                { label: 'Picture (PNG)', icon: 'fa-image', onClick: () => this.exportPng() },
                { label: 'Drawing (SVG)', icon: 'fa-bezier-curve', onClick: () => this.exportSvg() },
                { divider: true },
                { label: 'Whole graph (JSON)', icon: 'fa-file-code', href: `${base}?format=json${noise}` },
                {
                    label: 'Whole graph for Gephi (GEXF)',
                    icon: 'fa-project-diagram',
                    href: `${base}?format=gexf${noise}`,
                },
            ],
            'Export'
        );
    },

    // <case name>-graph.<ext>
    async fileName(ext) {
        if (this.caseName === undefined) {
            const info = await fetch(`/api/investigations/${encodeURIComponent(this.investigationId)}/info`)
                .then((r) => (r.ok ? r.json() : {}))
                .catch(() => ({}));
            this.caseName = info.investigation?.name || '';
        }
        const name = this.caseName
            .replace(/[^\p{L}\p{N}_-]+/gu, '-')
            .replace(/^-+|-+$/g, '')
            .slice(0, 60);
        return `${name || 'investigation'}-graph.${ext}`;
    },

    download(blob, name) {
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = name;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
    },

    // The graph as a picture: links, frames and cards; no hover or search dimming, no pictures
    // from other sites; for the report also nothing about other cases. At most ``side`` pixels
    // each way and 40 megapixels (a tall graph made pictures too large for the browser)
    async asPicture(wanted, side, { forReport = false } = {}) {
        const marks = '.hover, .lit, .picked, .match, .search-dim, .time-dim, .pulse';
        const marked = this.cy.elements(marks).map((e) => [e, e.classes().filter((c) => marks.includes(`.${c}`))]);
        const drawn = this.cy.elements().not(OFF);
        const b = this.withCase(drawn.boundingBox());
        const pad = 40;
        const area = { x1: b.x1 - pad, y1: b.y1 - pad, x2: b.x2 + pad, y2: b.y2 + pad };
        const w = area.x2 - area.x1;
        const h = area.y2 - area.y1;
        const scale = Math.min(wanted, side / w, side / h, Math.sqrt(40e6 / (w * h)));
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(w * scale));
        canvas.height = Math.max(1, Math.round(h * scale));
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#0e0f16';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        const pan = { x: -area.x1 * scale, y: -area.y1 * scale };
        if (this.decor) this.drawDecor(ctx, { decor: this.decor, zoom: scale, pan, view: area });
        // the links, as Cytoscape draws them (all of the graph: the picture starts at its corner)
        this.cy.batch(() => this.cy.elements(marks).removeClass(marks.replace(/[.,]/g, ' ')));
        try {
            const whole = this.cy.elements().boundingBox();
            const links = new Image();
            links.src = this.cy.png({ full: true, scale });
            await links.decode();
            ctx.drawImage(links, whole.x1 * scale + pan.x, whole.y1 * scale + pan.y);
        } finally {
            this.cy.batch(() => marked.forEach(([e, classes]) => e.addClass(classes.join(' '))));
        }
        ctx.save();
        ctx.translate(pan.x, pan.y);
        ctx.scale(scale, scale);
        this.drawTiles(ctx, scale, null, {
            plain: true,
            pictures: 'own',
            data: (n) => {
                const d = n.data();
                // (the same card without its "In 2 other cases")
                return forReport && d.shared ? { ...d, tile: tileOf({ ...d, shared: 0 }) } : d;
            },
        });
        ctx.restore();
        return new Promise((resolve, reject) =>
            canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('the picture is empty'))), 'image/png')
        );
    },

    async exportPng() {
        try {
            this.download(await this.asPicture(2, 12000), await this.fileName('png'));
        } catch (error) {
            window.showTemporaryNotification?.(`The picture could not be made (${error.message})`, 'error');
        }
    },

    // ``b`` (a bounding box) with the case's card in it
    withCase(b) {
        const card = this.decor?.case;
        if (!card) return b;
        const x1 = Math.min(b.x1, card.x1);
        const y1 = Math.min(b.y1, card.y1);
        const x2 = Math.max(b.x2, card.x2);
        const y2 = Math.max(b.y2, card.y2);
        return { x1, y1, x2, y2, w: x2 - x1, h: y2 - y1 };
    },

    // A drawing of what is on screen: links and cards
    exportSvg() {
        const drawn = this.cy.elements().not(OFF);
        const box = this.withCase(drawn.boundingBox({ includeLabels: true }));
        const pad = 40;
        const x0 = box.x1 - pad;
        const y0 = box.y1 - pad;
        const xml = (value) =>
            String(value ?? '')
                .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;');
        const pt = (p) => `${(p.x - x0).toFixed(1)},${(p.y - y0).toFixed(1)}`;
        const out = [];
        const at = this.decor?.case;
        const head = (from, to, color) => {
            const points = arrowHead(from, to).map(pt).join(' ');
            out.push(`<polygon points="${points}" fill="${color}"/>`);
        };
        if (at && this.caseTile) {
            for (const [from, to] of this.caseLinks(at)) {
                out.push(`<polyline points="${pt(from)} ${pt(to)}" fill="none" stroke="#4b4f68" stroke-width="1"/>`);
                head(from, to, '#4b4f68');
            }
            out.push(tileSvg(this.caseTile, at.x1 - x0, at.y1 - y0, xml));
        }
        drawn.edges().forEach((e) => {
            if (e.hasClass('aside')) return;
            const manual = e.data('kind') === 'manual';
            const points = [e.sourceEndpoint(), e.targetEndpoint()];
            out.push(
                `<polyline points="${points.map(pt).join(' ')}" fill="none" stroke="${manual ? '#c4b5fd' : LEVEL_LINES[e.data('level')]?.[0] || '#4b4f68'}" stroke-width="${manual ? 1.5 : LEVEL_LINES[e.data('level')]?.[1] || 1}"${manual ? ' stroke-dasharray="6 4"' : ''}/>`
            );
            head(points[0], points[1], manual ? '#c4b5fd' : LEVEL_LINES[e.data('level')]?.[0] || '#4b4f68');
            if (manual && e.data('label')) {
                const mid = e.midpoint();
                out.push(
                    `<text x="${(mid.x - x0).toFixed(1)}" y="${(mid.y - y0).toFixed(1)}" fill="#ddd6fe" font-size="9" text-anchor="middle">${xml(e.data('label'))}</text>`
                );
            }
        });
        drawn.nodes().forEach((n) => {
            const d = n.data();
            const p = n.position();
            out.push(tileSvg(d, p.x - d.w / 2 - x0, p.y - d.h / 2 - y0, xml));
        });
        const width = box.w + pad * 2;
        const height = box.h + pad * 2;
        const svg = `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="${width.toFixed(0)}" height="${height.toFixed(0)}" viewBox="0 0 ${width.toFixed(1)} ${height.toFixed(1)}" font-family="JetBrains Mono, ui-monospace, monospace">
<rect width="100%" height="100%" fill="#0e0f16"/>
${out.join('\n')}
</svg>`;
        this.fileName('svg').then((name) => this.download(new Blob([svg], { type: 'image/svg+xml' }), name));
    },

    // -----------------------------------------------------------------------
    // The picture in the case report: made a few seconds after the view changes
    // -----------------------------------------------------------------------
    scheduleSnapshot() {
        clearTimeout(this.snapshotTimer);
        // drawing the whole graph takes a while: when nothing else is waiting for the browser
        const idle = window.requestIdleCallback || ((run) => run());
        this.snapshotTimer = setTimeout(() => idle(() => this.saveSnapshot()), SNAPSHOT_DELAY);
    },

    async saveSnapshot() {
        if (!this.cy?.nodes().not(OFF).length || this.root.closest('.hidden')) return;
        const look = JSON.stringify([
            this.cy
                .nodes()
                .not(OFF)
                .map((n) => [n.id(), Math.round(n.position('x')), Math.round(n.position('y')), n.data('status')]),
            this.state.data.manual_edges.length,
        ]);
        if (look === this.snapshotLook) return;
        try {
            const blob = await this.asPicture(1, 2400, { forReport: true });
            const response = await fetch(
                `/api/investigations/${encodeURIComponent(this.investigationId)}/graph/image`,
                {
                    method: 'PUT',
                    headers: { 'Content-Type': 'image/png' },
                    body: blob,
                }
            );
            if (response.ok) this.snapshotLook = look;
        } catch {
            /* the report keeps the last picture */
        }
    },
};
