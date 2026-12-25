// The graph's names, colours and icons per kind of node, and the Cytoscape stylesheet: links,
// and the nodes' sizes and opacity. The nodes themselves are drawn as cards by tiles.js.

import { faName } from '../lib/icons.js';
import { FA_ALIASES, FA_PATHS } from './fa_paths.js';

export const TYPE_COLORS = {
    username: '#a78bfa',
    email: '#38bdf8',
    phone: '#34d399',
    domain: '#fbbf24',
    ip: '#22d3ee',
    url: '#94a3b8',
    telegram_id: '#60a5fa',
    telegram_username: '#60a5fa',
    vk: '#818cf8',
    gaia_id: '#f87171',
    crypto_btc: '#fb923c',
    crypto_eth: '#fb923c',
    bssid: '#2dd4bf',
    name: '#f472b6',
    payment_link: '#4ade80',
    share_link: '#c084fc',
    site_id: '#e879f9',
    text: '#9ca3af',
};

// Font Awesome icon names (fa_paths.js has their shapes)
export const TYPE_ICONS = {
    username: 'user',
    email: 'envelope',
    phone: 'phone',
    domain: 'globe',
    ip: 'server',
    url: 'link',
    telegram_id: 'paper-plane',
    telegram_username: 'paper-plane',
    vk: 'user',
    gaia_id: 'key',
    crypto_btc: 'bitcoin',
    crypto_eth: 'coins',
    bssid: 'wifi',
    name: 'id-card',
    payment_link: 'credit-card',
    share_link: 'share-nodes',
    site_id: 'fingerprint',
    text: 'font',
};

// What the analyst adds besides identifiers
export const MANUAL_TYPES = {
    person: { label: 'Person', color: '#f472b6', icon: 'user' },
    organisation: { label: 'Organisation', color: '#c084fc', icon: 'building' },
    location: { label: 'Location', color: '#4ade80', icon: 'location-dot' },
    event: { label: 'Event', color: '#facc15', icon: 'calendar' },
    note: { label: 'Note', color: '#9ca3af', icon: 'note-sticky' },
    image: { label: 'Image', color: '#94a3b8', icon: 'image' },
};

// Cards: what a lookup said about one thing (services/investigations/cards.py)
export const CARD_KINDS = {
    account: { label: 'Account', plural: 'Accounts', color: '#a78bfa', icon: 'circle-user' },
    person: { label: 'Person', plural: 'People', color: '#f472b6', icon: 'users' },
    breach: { label: 'Breach', plural: 'Breaches', color: '#f87171', icon: 'shield' },
    registration: { label: 'Registration', plural: 'Registrations', color: '#fbbf24', icon: 'certificate' },
    network: { label: 'Network', plural: 'Networks', color: '#22d3ee', icon: 'network-wired' },
    place: { label: 'Place', plural: 'Places', color: '#4ade80', icon: 'location-dot' },
    mention: { label: 'Mention', plural: 'Mentions', color: '#94a3b8', icon: 'comment-dots' },
    document: { label: 'Document', plural: 'Documents', color: '#9ca3af', icon: 'file-lines' },
    record: { label: 'Record', plural: 'Records', color: '#9ca3af', icon: 'file-lines' },
};

// Facts two cards share: a node that links them
export const FACT_KINDS = {
    password: { label: 'Password', color: '#f87171', icon: 'key' },
    hash: { label: 'Password hash', color: '#fb923c', icon: 'hashtag' },
    address: { label: 'Address', color: '#4ade80', icon: 'house' },
    dob: { label: 'Birth date', color: '#f472b6', icon: 'cake-candles' },
    city: { label: 'City', color: '#4ade80', icon: 'building' },
    phone: { label: 'Phone', color: '#34d399', icon: 'phone' },
    email: { label: 'Email', color: '#60a5fa', icon: 'envelope' },
    card: { label: 'Bank card', color: '#fb923c', icon: 'credit-card' },
};

// What a card's badge says about a breach
export const FLAG_NAMES = {
    password: 'password',
    hash: 'password hash',
    address: 'address',
    dob: 'birth date',
    phone: 'phone',
    card: 'bank card',
    id: 'ID number',
    tor: 'Tor',
    admin: 'admin',
};

export const cardColor = (kind) => CARD_KINDS[kind]?.color || '#9ca3af';

// Not drawn: hidden or taken off by the analyst, left out by a filter, outside the focus
export const OFF = '.is-hidden, .filtered, .unfocused';

export const typeColor = (type) => TYPE_COLORS[type] || MANUAL_TYPES[type]?.color || '#9ca3af';

// ---------------------------------------------------------------------------
// An icon as an SVG image (the legend)
// ---------------------------------------------------------------------------
const uriCache = new Map();

function svgUri(svg) {
    return 'data:image/svg+xml;utf8,' + encodeURIComponent(svg);
}

// A Font Awesome icon drawn in the box x, y, size (centred: icons are not all square)
function faGlyph(name, x, y, size, color, opacity = 1) {
    const n = faName(name);
    const [w, h, d] = FA_PATHS[FA_ALIASES[n] || n] || FA_PATHS.circle;
    return `<svg x="${x}" y="${y}" width="${size}" height="${size}" viewBox="0 0 ${w} ${h}"><path fill="${color}" fill-opacity="${opacity}" d="${d}"/></svg>`;
}

export function iconUri(name, color = '#ffffff', opacity = 0.6) {
    const key = `icon:${name}:${color}:${opacity}`;
    if (!uriCache.has(key))
        uriCache.set(
            key,
            svgUri(
                `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">${faGlyph(name, 4, 4, 16, color, opacity)}</svg>`
            )
        );
    return uriCache.get(key);
}

// ---------------------------------------------------------------------------
// Stylesheet
// ---------------------------------------------------------------------------
const LINE = '#4b4f68';
// strong, fair and weak evidence: colour, width
export const LEVEL_LINES = { strong: ['#9a9db2', 2.8], fair: ['#6e7189', 1.6], weak: ['#34374a', 0.9] };
const LIT = '#c2c4d2';
const LILAC = '#c4b5fd';

export function stylesheet() {
    return [
        {
            // a card's place and size: it is drawn on the canvas over the graph (tiles.js)
            selector: 'node',
            style: {
                shape: 'round-rectangle',
                'corner-radius': 9,
                width: 'data(w)',
                height: 'data(h)',
                'background-opacity': 0,
                'border-width': 0,
                'overlay-opacity': 0,
            },
        },
        { selector: 'node[status = "false_positive"]', style: { opacity: 0.35 } },
        { selector: 'node[kind = "identifier"][lead = "dead_end"]', style: { opacity: 0.6 } },
        { selector: 'node.hover, node:selected', style: { opacity: 1 } },
        // thin straight links, with nothing written on them until the pointer is there
        {
            selector: 'edge',
            style: {
                width: 1.2,
                'line-color': LINE,
                'curve-style': 'straight',
                // the tree: from a card's right edge to the next one's left, in the gap between them
                'source-endpoint': '50% 0%',
                'target-endpoint': '-50% 0%',
                'target-arrow-shape': 'triangle',
                'target-arrow-color': LINE,
                'arrow-scale': 0.8,
                'overlay-opacity': 0,
            },
        },
        // links outside the tree (an identifier in two branches), and every link of the web
        {
            selector: 'edge.cross, edge.web, edge[kind = "manual"]',
            style: { 'source-endpoint': 'outside-to-node', 'target-endpoint': 'outside-to-node' },
        },
        { selector: 'edge.cross', style: { 'line-style': 'dashed', 'line-dash-pattern': [5, 5] } },
        // how much a link says about two records being one person's: thicker and lighter, or faint
        ...Object.entries(LEVEL_LINES).map(([level, [color, width]]) => ({
            selector: `edge[level = "${level}"]`,
            style: { width, 'line-color': color, 'target-arrow-color': color },
        })),
        // not the tree's (a later record that mentions an earlier value): shown with its ends
        { selector: 'edge.aside', style: { opacity: 0 } },
        // the links of the node under the pointer, with what they say ("in breach")
        {
            selector: 'edge.lit',
            style: { 'line-color': LIT, 'target-arrow-color': LIT, 'line-opacity': 1, width: 1.8 },
        },
        { selector: 'edge.aside.lit, edge.aside.picked', style: { opacity: 1 } },
        {
            selector: 'edge.lit[label], edge[kind = "manual"]',
            style: {
                label: 'data(label)',
                color: LIT,
                'font-family': 'JetBrains Mono, ui-monospace, monospace',
                'font-size': 10,
                'text-background-color': '#0e0f16',
                'text-background-padding': 3,
                'text-background-shape': 'roundrectangle',
                'text-background-opacity': 0.95,
                'min-zoomed-font-size': 7,
            },
        },
        {
            selector: 'edge[kind = "manual"]',
            style: {
                'line-style': 'dashed',
                'line-dash-pattern': [6, 4],
                'line-color': LILAC,
                'target-arrow-shape': 'triangle',
                'target-arrow-color': LILAC,
                'arrow-scale': 0.8,
                'line-opacity': 0.8,
                width: 1.5,
                color: '#ddd6fe',
            },
        },
        { selector: '.is-hidden, .filtered, .unfocused', style: { display: 'none' } },
        // search: what matches is framed (tiles.js), the rest steps back
        { selector: '.search-dim', style: { opacity: 0.18 } },
        // outside the period picked in the time bar
        { selector: '.time-dim', style: { opacity: 0.18 } },
        // on the way to what a filter shows, without matching it
        { selector: 'node.filter-dim', style: { opacity: 0.4 } },
        // a path between two nodes
        {
            selector: 'edge.on-path',
            style: { 'line-color': LILAC, 'target-arrow-color': LILAC, 'line-opacity': 1, width: 2.5 },
        },
        { selector: '.path-dim', style: { opacity: 0.15 } },
        { selector: 'edge.aside.search-dim, edge.aside.time-dim, edge.aside.path-dim', style: { opacity: 0 } },
        { selector: 'edge.aside.on-path', style: { opacity: 1 } },
    ];
}
