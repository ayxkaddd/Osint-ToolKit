// Where the graph is looked at from: the room the panels leave, fitting, zooming, the wheel.
// Mixed into GraphView (view.js).
import { box } from './layout.js';
import { motion } from './view.js';

export const viewing = {
    // The part of the canvas, in pixels, that no panel covers: the summary on the left,
    // a node's panel on the right
    viewArea() {
        const width = this.canvas.clientWidth;
        const x1 = this.summaryOpen() ? this.summary.offsetLeft + this.summary.offsetWidth + 12 : 0;
        const x2 = this.panel.classList.contains('hidden') ? width : width - this.panel.offsetWidth;
        const y2 = this.canvas.clientHeight - this.timesHeight();
        return x2 - x1 < 200 ? { x1: 0, x2: width, y1: 0, y2 } : { x1, x2, y1: 0, y2 };
    },

    // The zoom and pan that show ``eles`` in that part, ``padding`` pixels from its edges
    fitView(eles, padding = 64, maxZoom = this.cy.maxZoom()) {
        // (the case's card is not one of the elements: chrome.js withCase)
        const b = this.withCase(eles.boundingBox());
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
    },

    // A node in the middle of that part
    centerOn(node, { zoom = this.cy.zoom(), duration = motion(300) } = {}) {
        this.stopZoom();
        this.cy.stop();
        this.moved = true;
        const area = this.viewArea();
        const p = node.position();
        const pan = { x: (area.x1 + area.x2) / 2 - p.x * zoom, y: (area.y1 + area.y2) / 2 - p.y * zoom };
        this.cy.animate({ zoom, pan }, { duration, easing: 'ease-in-out-cubic' });
    },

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
    },

    zoomIn() {
        this.zoomBy(1.4, this.center());
    },

    zoomOut() {
        this.zoomBy(1 / 1.4, this.center());
    },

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
    },

    // a zoom still easing stops (fit, focus and moving to new nodes take the view over)
    stopZoom() {
        if (this.zooming?.frame) cancelAnimationFrame(this.zooming.frame);
        this.zooming = null;
    },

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
    },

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
    },
};
