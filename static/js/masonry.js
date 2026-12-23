// Packed "masonry" columns, laid out in JS. CSS columns re-flow every card
// whenever one is added or grows (streamed results, late-loading images), so
// cards jumped between columns while scrolling. Here each card is placed once,
// in the currently shortest column, and keeps it; only a breakpoint change
// (window resize) re-flows, preserving the original card order. The column
// count follows the container's width, so cards also fit narrow places
// (result snapshots in the notes sidebar).
const masonryState = new WeakMap();
// A card's height when it was last on screen (a re-flow places it again by it)
const masonryCardHeights = new WeakMap();
let masonryOrder = 0;
// What is packed: result cards, or anything else marked as one
const MASONRY_CARDS = '.username-result-card, [data-masonry-item]';

function masonryColumnCount(container) {
    const width = container && container.clientWidth;
    if (!width) return window.innerWidth >= 1100 ? 3 : window.innerWidth >= 640 ? 2 : 1;
    return width >= 900 ? 3 : width >= 520 ? 2 : 1;
}

function masonryLayout(container, cards = []) {
    const count = masonryColumnCount(container);
    // cards on screen are placed again by their height (read together: one layout)
    cards.forEach((card) => card.isConnected && card.offsetHeight && masonryCardHeights.set(card, card.offsetHeight));
    container.innerHTML = '';
    const columns = Array.from({ length: count }, () => {
        const column = document.createElement('div');
        column.className = 'username-masonry-col';
        container.appendChild(column);
        return column;
    });
    const state = { count, columns, heights: null, guess: 160 };
    masonryState.set(container, state);
    cards.forEach((card) => masonryAppend(container, card));
    return state;
}

// The columns' heights, measured once per frame: reading offsetHeight after each new
// card made the browser lay out the page again for every card (most of the time a
// 3000-site username search spent). Cards added in the same frame count with their
// last known height, or the average card's, until the next frame measures again.
function masonryHeights(state) {
    if (state.heights) return state.heights;
    const heights = state.columns.map((column) => column.offsetHeight);
    const cards = state.columns.reduce((n, column) => n + column.childElementCount, 0);
    if (heights.some((h) => h > 0)) {
        if (cards) state.guess = heights.reduce((a, b) => a + b, 0) / cards;
        state.heights = heights;
        state.byCount = false;
    } else {
        // Hidden containers report 0 height everywhere: fall back to card counts
        state.heights = state.columns.map((column) => column.childElementCount);
        state.byCount = true;
    }
    requestAnimationFrame(() => (state.heights = null));
    return state.heights;
}

function masonryAppend(container, card) {
    let state = masonryState.get(container);
    if (!state || state.columns[0].parentNode !== container) {
        state = masonryLayout(container);
    }
    if (!card.dataset.order) card.dataset.order = String(masonryOrder++);
    const heights = masonryHeights(state);
    const target = heights.indexOf(Math.min(...heights));
    state.columns[target].appendChild(card);
    heights[target] += state.byCount ? 1 : masonryCardHeights.get(card) || state.guess;
}

function masonryReflowAll() {
    document.querySelectorAll('.username-masonry, .username-category-results').forEach((container) => {
        const state = masonryState.get(container);
        if (!state || state.count === masonryColumnCount(container)) return;
        const cards = Array.from(container.querySelectorAll(MASONRY_CARDS)).sort(
            (a, b) => Number(a.dataset.order) - Number(b.dataset.order)
        );
        masonryLayout(container, cards);
    });
}

let masonryResizeTimer = null;
window.addEventListener('resize', () => {
    clearTimeout(masonryResizeTimer);
    masonryResizeTimer = setTimeout(masonryReflowAll, 150);
});

// Lays out cards that were rendered as plain HTML into [data-masonry-pack] containers
function masonryPackAll(root = document) {
    root.querySelectorAll('[data-masonry-pack]').forEach((container) => {
        masonryLayout(container, Array.from(container.querySelectorAll(MASONRY_CARDS)));
    });
}
