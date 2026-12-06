// The graph on the investigation page (Graph tab) and on its full-screen page.
// Drawn the first time it is shown; the tab says when with a "graph:show" event.
// On the investigation page the libraries (Cytoscape, fcose: about 1 MB) and the
// graph's own modules load only then, so the rest of the page doesn't wait on them.
const root = document.getElementById('graphRoot');
let view = null;
let opening = null;

// On the investigation page the graph takes the height left under the tabs, so the
// whole of it is on screen (the page can't always scroll the tabs to the top)
function fitHeight() {
    if (!root || root.dataset.fullscreen === 'true' || root.closest('.hidden')) return;
    root.style.height = `${Math.max(420, window.innerHeight - root.getBoundingClientRect().top - 16)}px`;
}

// The page's list of library scripts (investigation_results.html), run in order;
// none on the full-screen page, which loads them itself
function loadLibraries() {
    if (window.cytoscape) return Promise.resolve();
    const sources = window.pageData('graphLibraries') || [];
    return Promise.all(
        sources.map(
            (src) =>
                new Promise((resolve, reject) => {
                    const script = document.createElement('script');
                    script.src = src;
                    script.async = false; // in order: fcose needs cose-base, which needs layout-base
                    script.onload = resolve;
                    script.onerror = () => reject(new Error(`${src} could not be loaded`));
                    document.head.appendChild(script);
                })
        )
    );
}

async function open() {
    const waiting = document.createElement('p');
    waiting.className = 'p-4 text-sm text-gray-500';
    waiting.textContent = 'Loading the graph…';
    root.replaceChildren(waiting);
    try {
        const [{ GraphView }] = await Promise.all([import('./view.js'), loadLibraries()]);
        waiting.remove();
        view = new GraphView(root, window.pageData('investigationId'), {
            fullscreen: root.dataset.fullscreen === 'true',
        });
        root.graphView = view; // for the browser console and browser tests
    } catch (error) {
        console.error('The graph could not be loaded:', error);
        waiting.textContent = 'The graph could not be loaded. Reload the page to try again.';
        opening = null;
    }
}

function show() {
    if (!root) return;
    fitHeight();
    if (view) view.cy?.resize();
    else opening ||= open();
}

document.addEventListener('graph:show', show);
window.addEventListener('resize', fitHeight);
// the case's header is drawn after the page loads and moves the graph down
const above = document.querySelector('.page');
if (root && above && root.dataset.fullscreen !== 'true') new ResizeObserver(fitHeight).observe(above);
if (root && (root.dataset.fullscreen === 'true' || !root.closest('.hidden'))) show();
