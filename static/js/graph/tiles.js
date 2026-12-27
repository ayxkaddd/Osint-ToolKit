// The graph's nodes, drawn as cards on the canvas over it: a type, a title, a photo, the few
// facts that say something, and the identifiers the record holds as chips to click. Cytoscape
// has the nodes' places, sizes, links and clicks and draws nothing for them itself, so nothing
// is restyled when the zoom changes: zoomed out, a card is drawn as its icon (or photo) and
// its title in letters that stay readable.
// ``tileOf`` lays a node's card out (pure: sizes and parts); ``painting`` draws them, and is
// mixed into GraphView (view.js).
import { faName } from '../lib/icons.js';
import { FA_ALIASES, FA_PATHS } from './fa_paths.js';
import { CARD_KINDS, FACT_KINDS, MANUAL_TYPES, TYPE_ICONS } from './style.js';

export const TILE = 272; // a card's width; smaller nodes are as wide as their text
export const FAR = 0.5; // under this zoom: icon and title only
const PAD = 12;
const CHIPS_MAX = 6;
export const FONT = "'JetBrains Mono', ui-monospace, monospace";

const INK = { title: '#f7f7fa', text: '#dfe0e8', soft: '#c2c4d2', dim: '#9a9db2', label: '#6e7189' };
const FACE = '#14151f';
const EDGE = '#24283b';
const PURPLE = '#a855f7';
const LILAC = '#c4b5fd';
const AMBER = '#fbbf24';
const RED = '#f87171';

// ---------------------------------------------------------------------------
// Text: the font has one width for every letter (0.6 of its size), so nothing is measured
// ---------------------------------------------------------------------------
const wide = (ch) => {
    const c = ch.codePointAt(0);
    return c >= 0x1100 && !(c >= 0x1e00 && c < 0x2c00); // accented Latin and Greek, … • →
};
export const textWidth = (text, size) => {
    let w = 0;
    for (const ch of String(text)) w += wide(ch) ? 1.1 : 0.6;
    return w * size;
};

export function fitText(text, size, width) {
    const s = String(text ?? '')
        .replace(/\s+/g, ' ')
        .trim();
    if (textWidth(s, size) <= width) return s;
    let out = '';
    let w = 0.6 * size; // the …
    for (const ch of s) {
        w += (wide(ch) ? 1.1 : 0.6) * size;
        if (w > width) break;
        out += ch;
    }
    return `${out.trimEnd()}…`;
}

// Up to ``max`` lines, broken between words, or inside one that is longer than a line
export function wrapText(text, size, width, max) {
    const lines = [];
    let rest = String(text ?? '')
        .replace(/\s+/g, ' ')
        .trim();
    while (rest && lines.length < max - 1 && textWidth(rest, size) > width) {
        let cut = 0;
        let space = 0;
        let w = 0;
        for (const ch of rest) {
            w += (wide(ch) ? 1.1 : 0.6) * size;
            if (w > width) break;
            cut += ch.length;
            if (ch === ' ') space = cut;
        }
        const at = space > cut * 0.4 ? space : Math.max(cut, 1);
        lines.push(rest.slice(0, at).trimEnd());
        rest = rest.slice(at).trimStart();
    }
    if (rest) lines.push(fitText(rest, size, width));
    return lines;
}

// "12 emails", "34 accounts · social", "3 IP addresses"
export function countOf(count, label, plural = false) {
    let s = String(label || 'Items');
    if (!plural && count !== 1) s = s.endsWith('s') ? `${s}es` : s.endsWith('@username') ? `${s}s` : `${s}s`;
    if (/^[A-ZА-Я][a-zа-я]/.test(s) && !/^(Telegram|Google|Bitcoin|Ethereum|Wi-Fi)/.test(s))
        s = s[0].toLowerCase() + s.slice(1);
    return `${count} ${s}`;
}

// ---------------------------------------------------------------------------
// A node's card: {w, h, parts, chips}; places are from its top left corner, a text's ``y``
// is the middle of its line
// ---------------------------------------------------------------------------
export function iconOf(d) {
    if (d.kind === 'case') return 'folder-open';
    if (d.kind === 'card') return CARD_KINDS[d.card]?.icon || 'file-lines';
    if (d.kind === 'fact') return FACT_KINDS[d.fact]?.icon || 'link';
    if (d.kind === 'manual') return MANUAL_TYPES[d.type]?.icon || TYPE_ICONS[d.type] || 'circle';
    if (d.kind === 'group')
        return d.card ? CARD_KINDS[d.card]?.icon || 'layer-group' : TYPE_ICONS[d.type] || 'layer-group';
    if (d.kind === 'lookup') return d.icon || 'terminal';
    if (d.kind === 'pending') return d.status === 'failed' ? 'triangle-exclamation' : 'magnifying-glass';
    if (d.kind === 'more') return 'ellipsis';
    return TYPE_ICONS[d.type] || 'circle';
}

// What a node is called in a few words (zoomed out, and in the exported drawing)
export function titleOf(d) {
    if (d.kind === 'card') return d.title || d.subtitle || '';
    if (d.kind === 'group') return d.section ? `${d.label} · ${d.count}` : countOf(d.count, d.what, !!d.card);
    if (d.kind === 'identifier') return d.shown || String(d.display || d.value || '');
    if (d.kind === 'more') return `Show ${d.count} more`;
    return String(d.label || '').split('\n')[0];
}

const leaked = (d) => d.kind === 'card' && !!d.flags?.includes('password');

export function tileOf(d) {
    const parts = [];
    const chips = [];
    const text = (x, y, value, size, color, weight = 400) =>
        parts.push({ t: 'text', x, y, text: value, size, color, weight });
    const icon = (x, y, name, size, color) => parts.push({ t: 'icon', x, y, name, size, color });
    const lines = (x, y, rows, size, step, color, weight) => {
        rows.forEach((row, i) => text(x, y + step / 2 + i * step, row, size, color, weight));
        return y + rows.length * step;
    };
    const name = iconOf(d);

    // one line of an opened list
    if (d.row || d.kind === 'more') {
        const h = 40;
        if (d.kind === 'more') {
            text(PAD, h / 2, titleOf(d), 12.5, LILAC);
            return { w: TILE, h, parts, chips };
        }
        if (d.picture) parts.push({ t: 'picture', x: 8, y: 8, w: 24, h: 24, r: 5, url: d.picture, name });
        else icon(13, 13, name, 14, INK.dim);
        let right = TILE - PAD;
        if (d.chips?.length) {
            const n = String(d.chips.length);
            right -= textWidth(n, 11);
            text(right, h / 2, n, 11, LILAC);
            right -= 8;
        }
        if (leaked(d)) {
            icon(right - 11, h / 2 - 5.5, 'key', 11, RED);
            right -= 19;
        }
        const title = fitText(titleOf(d), 12.5, right - 40);
        text(40, h / 2, title, 12.5, INK.text);
        const room = right - 40 - textWidth(title, 12.5) - 10;
        const second = d.kind === 'card' ? d.second || d.date : '';
        if (second && room > 40) text(right - room, h / 2, fitText(second, 11, room), 11, INK.label);
        return { w: TILE, h, parts, chips };
    }

    const card = d.kind === 'card';
    // the header: what it is, and on the right a date or what the analyst (or a lead) says
    const marks = [];
    if (d.status === 'confirmed') marks.push(['circle-check', PURPLE]);
    if (d.status === 'important') marks.push(['star', AMBER]);
    if (d.kind === 'manual') marks.push(['pencil', INK.label]);
    if (d.kind === 'identifier' && d.lead === 'dead_end') marks.push(['ban', INK.dim]);
    else if (d.kind === 'identifier' && d.lead === 'done' && d.lead_auto === 'open') marks.push(['check', INK.dim]);
    const next = d.kind === 'identifier' && d.lead === 'open' && d.lead_top;
    const says = card ? String(d.date || '').slice(0, 10) : next ? 'Look up next' : '';
    const aside = (says ? textWidth(says, 10.5) + 8 : 0) + marks.length * 18;

    const title = titleOf(d);
    const face = d.picture && !['group', 'lookup', 'pending', 'fact'].includes(d.kind);
    // a picture that is the thing itself (added by hand) is as wide as the card
    const large = face && (d.kind === 'manual' ? d.type === 'image' : d.card === 'document');
    const photo = !face || large ? 0 : card || d.kind === 'case' ? 80 : 40;
    const thumbs = d.kind === 'group' ? (d.pictures || []).slice(0, 3) : [];
    const size = card || d.kind === 'group' ? 14 : 13;
    // as wide as it needs, up to a card's width
    const second = d.kind === 'lookup' || d.kind === 'pending' ? String(d.label || '').split('\n')[1] || '' : '';
    const w =
        card || d.type === 'image'
            ? TILE
            : Math.min(
                  TILE,
                  Math.max(
                      144,
                      Math.ceil(
                          PAD * 2 +
                              (photo ? photo + 10 : 0) +
                              thumbs.length * 32 +
                              Math.max(
                                  textWidth(title, size) + 2,
                                  textWidth(d.head, 10.5) + 18 + aside,
                                  textWidth(second, 11) + 2
                              )
                      )
                  )
              );
    const left = PAD + (photo ? photo + 10 : 0);
    const room = w - left - PAD;
    let y = 10;
    icon(left, y + 1.5, name, 11, INK.dim);
    text(left + 17, y + 7, fitText(d.head, 10.5, room - 17 - aside), 10.5, INK.dim);
    let right = w - PAD;
    for (const [mark, color] of marks) {
        icon(right - 12, y + 1, mark, 12, color);
        right -= 18;
    }
    if (says) text(right - textWidth(says, 10.5), y + 7, says, 10.5, next ? AMBER : INK.label);
    y += 19;

    if (large) {
        parts.push({ t: 'picture', x: PAD, y, w: w - PAD * 2, h: 150, r: 6, url: d.picture, name });
        y += 158;
    }
    const top = y;
    y = lines(
        left,
        y,
        wrapText(title, size, room - thumbs.length * 32, d.kind === 'manual' ? 3 : 2),
        size,
        18,
        INK.title,
        600
    );
    thumbs.forEach((url, i) =>
        parts.push({ t: 'picture', x: w - PAD - (thumbs.length - i) * 32 + 4, y: 14, w: 28, h: 28, r: 5, url, name })
    );
    if (second) y = lines(left, y, [fitText(second, 11, room)], 11, 16, INK.dim);
    if (card && d.second && d.second !== d.title) y = lines(left, y, wrapText(d.second, 12, room, 2), 12, 16, INK.soft);
    if (photo) {
        parts.push({ t: 'picture', x: PAD, y: 12, w: photo, h: photo, r: 7, url: d.picture, name });
        y = Math.max(y, 12 + photo);
    } else y = Math.max(y, top + 18);

    if (leaked(d)) {
        y += 6;
        icon(PAD, y + 2, 'key', 11, RED);
        text(PAD + 18, y + 8, 'Password leaked', 11.5, RED);
        y += 16;
    }
    if (card && d.facts?.length) {
        y += 8;
        const column = Math.min(92, Math.max(...d.facts.map(([label]) => textWidth(label, 10.5))) + 10);
        for (const [label, value] of d.facts) {
            const rows = wrapText(value, 11.5, w - PAD * 2 - column, 2);
            text(PAD, y + 8, fitText(label, 10.5, column - 8), 10.5, INK.label);
            y = lines(PAD + column, y, rows, 11.5, 16, INK.text) + 2;
        }
        y -= 2;
    }
    if (d.kind === 'identifier' && d.shared) {
        y += 3;
        icon(left, y + 3, 'link', 10, INK.dim);
        text(
            left + 16,
            y + 8,
            fitText(`In ${d.shared} other case${d.shared > 1 ? 's' : ''}`, 10.5, room - 16),
            10.5,
            INK.dim
        );
        y += 16;
    }
    if (card && d.chips?.length) {
        y += 9;
        let x = PAD;
        const some = d.chips.length > CHIPS_MAX ? d.chips.slice(0, CHIPS_MAX - 1) : d.chips;
        const more = d.chips.length - some.length;
        const put = (chip, label, cw) => {
            if (x > PAD && x + cw > w - PAD) {
                x = PAD;
                y += 26;
            }
            chips.push({ ...chip, x, y, w: cw, h: 21, label });
            x += cw + 5;
        };
        for (const chip of some) {
            const label = fitText(shortValue(chip.type, chip.display || chip.value), 11, w - PAD * 2 - 32);
            put(chip, label, textWidth(label, 11) + 32);
        }
        if (more) put({ more: true }, `${more} more`, textWidth(`${more} more`, 11) + 14);
        y += 21;
    }
    return { w, h: Math.ceil((y + 11) / 2) * 2, parts, chips };
}

// a link reads better without https://www.
export const shortValue = (type, value) =>
    type === 'url'
        ? String(value ?? '')
              .replace(/^https?:\/\/(www\.)?/i, '')
              .replace(/\/$/, '')
        : String(value ?? '');

// The +N / − at a node's right edge: what a click opens or folds
export function badgeText(d) {
    if (d.kind === 'group') return d.open ? '−' : '+';
    if (!['identifier', 'card', 'lookup'].includes(d.kind)) return '';
    if (!d.open && d.hidden) return `+${d.hidden}`;
    return d.open && d.foldable ? '−' : '';
}

export function badgeOf(d) {
    const text = badgeText(d);
    if (!text) return null;
    const w = Math.max(20, 10 + textWidth(text, 11));
    return { text, x: d.w - w / 2, y: d.h / 2 - 10, w, h: 20 };
}

// ---------------------------------------------------------------------------
// Drawing
// ---------------------------------------------------------------------------
const paths = new Map();
function glyph(name) {
    const n = faName(name);
    const [w, h, d] = FA_PATHS[FA_ALIASES[n] || n] || FA_PATHS.circle;
    if (!paths.has(d)) paths.set(d, new Path2D(d));
    return { w, h, path: paths.get(d) };
}

function drawIcon(ctx, name, x, y, size, color) {
    const g = glyph(name);
    const s = size / Math.max(g.w, g.h);
    ctx.save();
    ctx.translate(x + (size - g.w * s) / 2, y + (size - g.h * s) / 2);
    ctx.scale(s, s);
    ctx.fillStyle = color;
    ctx.fill(g.path);
    ctx.restore();
}

function box(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, Math.min(r, w / 2, h / 2));
}

// A picture from another site can't go into an exported image (the browser forbids reading a
// canvas that drew it)
export const sameSite = (url) => !url || (url.startsWith('/') && !url.startsWith('//')) || url.startsWith('data:');

const pictures = new Map(); // url -> {img, state: 'loading' | 'ready' | 'failed'}
const waiting = new Set(); // who to tell when one is there
function pictureFor(url) {
    let entry = pictures.get(url);
    if (!entry) {
        const img = new Image();
        entry = { img, state: 'loading' };
        pictures.set(url, entry);
        img.referrerPolicy = 'no-referrer';
        img.decoding = 'async';
        const done = (state) => () => {
            entry.state = state;
            waiting.forEach((tell) => tell());
        };
        img.onload = done('ready');
        img.onerror = done('failed');
        img.src = url;
    }
    return entry.state === 'ready' ? entry.img : null;
}

// Fills the box (cut, not stretched); the kind's icon until it is there, or when it can't be
function drawPicture(ctx, part, x, y, w, h, r, { pictures: which = 'all' } = {}) {
    const img = which === 'own' && !sameSite(part.url) ? null : pictureFor(part.url);
    ctx.save();
    box(ctx, x, y, w, h, r);
    ctx.fillStyle = EDGE;
    ctx.fill();
    if (img && img.naturalWidth) {
        ctx.clip();
        const s = Math.max(w / img.naturalWidth, h / img.naturalHeight);
        const sw = w / s;
        const sh = h / s;
        // a tall picture from its upper part: that is where faces are
        ctx.drawImage(img, (img.naturalWidth - sw) / 2, (img.naturalHeight - sh) * 0.25, sw, sh, x, y, w, h);
    } else {
        const size = Math.min(w, h) * 0.42;
        drawIcon(ctx, part.name, x + (w - size) / 2, y + (h - size) / 2, size, INK.label);
    }
    ctx.restore();
}

function drawText(ctx, text, x, y, size, color, weight = 400) {
    ctx.font = `${weight} ${size}px ${FONT}`;
    ctx.fillStyle = color;
    ctx.fillText(text, x, y);
}

// One node's card with its top left corner at (0, 0). ``look``: {border, width, dash, tint}
export function drawTile(ctx, d, { zoom = 1, look = {}, hover = false, chip = null, options = {} } = {}) {
    const tile = d.tile;
    const far = zoom < FAR;
    box(ctx, 0, 0, d.w, d.h, 9);
    ctx.fillStyle = FACE;
    ctx.fill();
    if (look.tint) {
        ctx.fillStyle = look.tint;
        ctx.fill();
    }
    ctx.textBaseline = 'middle';
    if (far) drawFar(ctx, d, zoom, options);
    else {
        for (const p of tile.parts) {
            if (p.t === 'text') drawText(ctx, p.text, p.x, p.y, p.size, p.color, p.weight);
            else if (p.t === 'icon') drawIcon(ctx, p.name, p.x, p.y, p.size, p.color);
            else drawPicture(ctx, p, p.x, p.y, p.w, p.h, p.r, options);
        }
        for (const c of tile.chips) {
            const lit = chip && chip === c.id;
            box(ctx, c.x, c.y, c.w, c.h, 5);
            ctx.fillStyle = c.more ? EDGE : lit ? 'rgba(168, 85, 247, 0.4)' : 'rgba(168, 85, 247, 0.16)';
            ctx.fill();
            if (!c.more) drawIcon(ctx, TYPE_ICONS[c.type] || 'circle', c.x + 7, c.y + 5.5, 10, LILAC);
            drawText(ctx, c.label, c.x + (c.more ? 7 : 23), c.y + c.h / 2 + 0.5, 11, c.more ? INK.soft : LILAC);
        }
    }
    box(ctx, 0, 0, d.w, d.h, 9);
    ctx.lineWidth = Math.max(look.width || 1, (look.width || 1) / Math.min(1, zoom * 1.5));
    ctx.strokeStyle = look.border || (hover ? '#4b4f68' : EDGE);
    if (look.dash) {
        ctx.setLineDash(look.dash);
        ctx.lineDashOffset = look.offset || 0;
    }
    ctx.stroke();
    ctx.setLineDash([]);

    // +N always (something is folded there); − only while the pointer is on the node
    const badge = options.plain ? null : badgeOf(d);
    if (badge && !far && (badge.text !== '−' || hover)) {
        const opens = badge.text !== '−';
        box(ctx, badge.x, badge.y, badge.w, badge.h, 10);
        ctx.fillStyle = opens ? '#6d28d9' : '#33374d';
        ctx.fill();
        ctx.textAlign = 'center';
        drawText(ctx, badge.text, badge.x + badge.w / 2, badge.y + badge.h / 2 + 0.5, 11, '#ffffff', 600);
        ctx.textAlign = 'left';
    }
}

// The title's letters and lines for a card drawn far out: which size fits it best. Kept on
// the card for the zoom it was worked out for, as it costs far more than painting it
function farTitle(d, title, size, pad, zoom) {
    const kept = d.tile.far;
    if (kept?.zoom === zoom) return kept;
    // smaller letters and more lines before the title is cut: it says who this is
    // (nor is a word broken when it fits whole in smaller ones)
    const words = new Set(title.split(/\s+/));
    let best = null;
    for (const px of [11.5, 10.5, 9.5, 8.5]) {
        const letters = Math.min(size, px / zoom);
        const mark = Math.min(letters * 1.1, d.h - pad);
        const x = pad + mark + pad * 0.8;
        const most = Math.max(1, Math.min(3, Math.floor((d.h - 2 / zoom) / (letters * 1.2))));
        const rows = wrapText(title, letters, d.w - x - pad * 0.6, most);
        const cut = !!rows[rows.length - 1]?.endsWith('…');
        const broken = !rows.every((row) => row.split(' ').every((word) => words.has(word)));
        const cost = cut ? 2 : broken ? 1 : 0;
        // when it is cut whatever the size, the smallest shows the most of it
        if (!best || cost < best.cost || (cut && best.cost === 2)) best = { zoom, letters, mark, x, rows, cost };
        if (!cost) break;
    }
    return (d.tile.far = best);
}

// Zoomed out: the photo (or icon) and the title, its letters 11.5 px on screen however far
function drawFar(ctx, d, zoom, options) {
    const title = titleOf(d);
    const size = Math.min(11.5 / zoom, d.h * 0.55);
    const line = size * 1.25;
    const pad = Math.min(6 / zoom, d.h * 0.18);
    if (size * zoom < 5) return;
    if (d.picture && d.h > 70 && d.kind === 'card') {
        const strip = line + pad;
        drawPicture(ctx, { url: d.picture, name: iconOf(d) }, 0, 0, d.w, d.h, 9, options);
        ctx.save();
        box(ctx, 0, 0, d.w, d.h, 9);
        ctx.clip();
        ctx.fillStyle = 'rgba(20, 21, 31, 0.86)';
        ctx.fillRect(0, d.h - strip, d.w, strip);
        ctx.restore();
        drawText(ctx, fitText(title, size, d.w - pad * 2), pad, d.h - strip / 2, size, INK.title, 600);
        return;
    }
    const { letters, mark, x, rows } = farTitle(d, title, size, pad, zoom);
    const step = letters * 1.2;
    const y = d.h / 2 - ((rows.length - 1) * step) / 2;
    const color = leaked(d) ? RED : d.kind === 'identifier' && d.lead === 'open' && d.lead_top ? AMBER : INK.dim;
    drawIcon(ctx, iconOf(d), pad, y - mark / 2, mark, color);
    rows.forEach((row, i) => drawText(ctx, row, x, y + i * step, letters, INK.title, 600));
}

// ---------------------------------------------------------------------------
// The same card as SVG (the exported drawing); no pictures from other sites
// ---------------------------------------------------------------------------
export function tileSvg(d, x, y, xml, look = {}) {
    const n = (v) => Number(v).toFixed(1);
    const out = [
        `<g transform="translate(${n(x)} ${n(y)})"><rect width="${n(d.w)}" height="${n(d.h)}" rx="9" fill="${FACE}" stroke="${xml(look.border || EDGE)}" stroke-width="${look.width || 1}"/>`,
    ];
    const symbol = (name, ix, iy, size, color) => {
        const key = faName(name);
        const [w, h, path] = FA_PATHS[FA_ALIASES[key] || key] || FA_PATHS.circle;
        return `<svg x="${n(ix)}" y="${n(iy)}" width="${n(size)}" height="${n(size)}" viewBox="0 0 ${w} ${h}"><path fill="${color}" d="${path}"/></svg>`;
    };
    const words = (value, tx, ty, size, color, weight) =>
        `<text x="${n(tx)}" y="${n(ty + size * 0.35)}" font-size="${size}" fill="${color}"${weight > 400 ? ` font-weight="${weight}"` : ''}>${xml(value)}</text>`;
    for (const p of d.tile.parts) {
        if (p.t === 'text') out.push(words(p.text, p.x, p.y, p.size, p.color, p.weight));
        else if (p.t === 'icon') out.push(symbol(p.name, p.x, p.y, p.size, p.color));
        else {
            const s = Math.min(p.w, p.h) * 0.42;
            out.push(
                `<rect x="${n(p.x)}" y="${n(p.y)}" width="${n(p.w)}" height="${n(p.h)}" rx="${p.r}" fill="${EDGE}"/>`
            );
            out.push(symbol(p.name, p.x + (p.w - s) / 2, p.y + (p.h - s) / 2, s, INK.label));
        }
    }
    for (const c of d.tile.chips) {
        out.push(
            `<rect x="${n(c.x)}" y="${n(c.y)}" width="${n(c.w)}" height="${c.h}" rx="5" fill="${c.more ? EDGE : '#2a2140'}"/>`
        );
        if (!c.more) out.push(symbol(TYPE_ICONS[c.type] || 'circle', c.x + 7, c.y + 5.5, 10, LILAC));
        out.push(words(c.label, c.x + (c.more ? 7 : 23), c.y + c.h / 2, 11, c.more ? INK.soft : LILAC));
    }
    return `${out.join('')}</g>`;
}

// ---------------------------------------------------------------------------
// Methods of GraphView
// ---------------------------------------------------------------------------
export const painting = {
    watchTiles() {
        const cy = this.cy;
        const again = () => this.scheduleLanes();
        waiting.add(again);
        cy.on('class data select unselect', 'node', again);
        document.fonts?.load(`600 13px ${FONT}`).then(again, () => {});
        document.fonts?.load(`400 13px ${FONT}`).then(again, () => {});
    },

    // How a node's frame looks now: selected, found by a search, on a path, assessed...
    lookOf(n) {
        const d = n.data();
        if (d.kind === 'pending')
            return d.status === 'failed'
                ? { border: RED, width: 1.5 }
                : { border: PURPLE, width: 1.5, dash: [26, 14], offset: -(this.spinOffset || 0) };
        if (n.selected()) return { border: PURPLE, width: 2 };
        if (n.hasClass('link-from')) return { border: LILAC, width: 2, dash: [6, 4] };
        if (n.hasClass('match') || n.hasClass('pulse'))
            return { border: PURPLE, width: 2, tint: 'rgba(168, 85, 247, 0.12)' };
        if (n.hasClass('on-path')) return { border: LILAC, width: 2 };
        // what was looked up stands out a little from what was found
        if (d.root && d.kind === 'identifier') return { border: '#4b4f68', width: 1.5 };
        return {};
    },

    // Every card in ``view`` (the graph's coordinates), on a context already in them. The
    // selected one and the one under the pointer last, over their neighbours
    drawTiles(ctx, zoom, view = null, options = {}) {
        const last = [];
        const draw = (n) => {
            const d = options.data ? options.data(n) : n.data();
            const p = n.position();
            // growing (a node just added): drawn at its size now
            const s = options.plain ? 1 : n.width() / d.w;
            const o = options.plain ? 1 : n.effectiveOpacity();
            if (!d.tile || o < 0.02 || !(s > 0)) return;
            ctx.save();
            ctx.globalAlpha = o;
            ctx.translate(p.x - (d.w / 2) * s, p.y - (d.h / 2) * s);
            if (Math.abs(s - 1) > 0.001) ctx.scale(s, s);
            drawTile(ctx, d, {
                zoom,
                look: options.plain ? {} : this.lookOf(n),
                hover: !options.plain && n.hasClass('hover'),
                chip: this.chipOver && this.chipOver.card === d.id ? this.chipOver.id : null,
                options,
            });
            ctx.restore();
        };
        this.cy.nodes().forEach((n) => {
            if (n.hasClass('is-hidden') || n.hasClass('filtered') || n.hasClass('unfocused')) return;
            if (view) {
                const d = n.data();
                const p = n.position();
                const w = d.w / 2 + 24;
                const h = d.h / 2 + 12;
                if (p.x + w < view.x1 || p.x - w > view.x2 || p.y + h < view.y1 || p.y - h > view.y2) return;
            }
            if (!options.plain && (n.selected() || n.hasClass('hover') || n.grabbed())) last.push(n);
            else draw(n);
        });
        last.forEach(draw);
    },

    // The chip of a card at ``at`` (the graph's coordinates)
    chipAt(node, at) {
        const d = node?.data();
        if (d?.kind !== 'card' || !d.tile || !at || this.cy.zoom() < FAR) return null;
        const x = at.x - node.position('x') + d.w / 2;
        const y = at.y - node.position('y') + d.h / 2;
        return d.tile.chips.find((c) => x >= c.x && x <= c.x + c.w && y >= c.y && y <= c.y + c.h) || null;
    },
};
