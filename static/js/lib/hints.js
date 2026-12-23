// Phone hints ("+33*****6612", "******12", "ends in 12"): what each site shows of a number,
// and the ones that can only be the same number put together into one.

const MIN_LENGTH = 8; // a whole number with its country code: E.164, 8 to 15 digits
const MAX_LENGTH = 15;
const SHARED_MIN = 2; // digits two hints must have in common to be called the same number

// What a hint says: `cells[i]` is the digit i places from the end, `length` the digits of the whole
// number when the hint tells (it starts with + and masks digit by digit), `prefix` the digits after
// the + when it doesn't. Null when there is no digit in it.
export function parsePhoneHint(text) {
    const raw = String(text ?? '').trim();
    const chars = raw
        .replace(/\s*\(\+?[a-z\d]{1,3}\)$/i, '') // Samsung's "010-****-1234 (82)"
        .replace(/[a-z]*[a-wyz][a-z]*/gi, ' ') // words; x alone is a mask
        .replace(/\.{3}|…/g, '*')
        .replace(/[x•●∗]/gi, '*');
    const marks = chars.replace(/[^\d*]/g, '');
    if (!/\d/.test(marks)) return null;
    const plus = /^[\s(]*\+/.test(chars);
    const masked = marks.includes('*');
    const hint = { raw, length: null, prefix: '', cells: [] };
    const placed = [...marks].reverse();
    const keep = (digits) => digits.forEach((c, i) => c !== '*' && (hint.cells[i] = c));
    const tail = [...(/\d*$/.exec(marks)[0] || '')].reverse();
    if (plus && marks.length >= MIN_LENGTH && marks.length <= MAX_LENGTH) {
        hint.length = marks.length;
        keep(placed);
    } else if (plus) {
        // too short or long to be masked digit by digit: only both ends can be trusted
        hint.prefix = /^\d*/.exec(marks)[0];
        if (masked) keep(tail);
    } else if (!masked || (marks.length >= 7 && marks.length <= MAX_LENGTH)) {
        // a national number: its leading 0 is not part of the international one
        if (marks.length >= 7) while (placed.at(-1) === '0') placed.pop();
        keep(placed);
    } else keep(tail);
    return hint;
}

const digitFromLeft = (hint, i) => (hint.length ? hint.cells[hint.length - 1 - i] : hint.prefix[i]);

// How many digits two hints share, or -1 when they can't be the same number. The first three
// don't count: a country code is shared by millions.
export function sharedDigits(a, b) {
    if (a.length && b.length && a.length !== b.length) return -1;
    const length = a.length || b.length;
    if (length && Math.max(a.cells.length, b.cells.length) > length) return -1;
    let shared = 0;
    for (let i = 0; i < Math.min(a.cells.length, b.cells.length); i++) {
        if (a.cells[i] === undefined || b.cells[i] === undefined) continue;
        if (a.cells[i] !== b.cells[i]) return -1;
        if (!length || i < length - 3) shared += 1;
    }
    for (let i = 0; i < Math.max(a.prefix.length, b.prefix.length); i++) {
        const [left, right] = [digitFromLeft(a, i), digitFromLeft(b, i)];
        if (left !== undefined && right !== undefined && left !== right) return -1;
    }
    return shared;
}

const samePhone = (a, b) => sharedDigits(a, b) >= SHARED_MIN;

// Whether a hint can be of this number (known in full)
export function hintFitsPhone(text, phone) {
    const [hint, number] = [parsePhoneHint(text), parsePhoneHint(phone)];
    return Boolean(hint && number && samePhone(hint, number));
}

function combine(hints) {
    const all = { length: null, prefix: '', cells: [] };
    hints.forEach((hint) => {
        all.length = all.length || hint.length;
        if (hint.prefix.length > all.prefix.length) all.prefix = hint.prefix;
        hint.cells.forEach((c, i) => c !== undefined && (all.cells[i] = c));
    });
    if (all.length) {
        [...all.prefix].forEach((c, i) => (all.cells[all.length - 1 - i] = c));
        all.prefix = '';
    }
    return all;
}

function phoneText(hint) {
    const size = hint.length || hint.cells.length;
    const digits = Array.from({ length: size }, (_, i) => hint.cells[size - 1 - i] ?? '*').join('');
    if (hint.length) return `+${digits}`;
    return `${hint.prefix ? `+${hint.prefix}` : ''}…${digits}`;
}

// [{text, source}] -> the numbers behind them, the best known first: {text, parts: [{text, sources}],
// known, length, full}. Hints are put together when they agree on every digit both show and
// share at least two; one that fits two numbers that can't be the same stays by itself.
export function mergePhoneHints(entries) {
    const hints = new Map();
    entries.forEach(({ text, source }) => {
        const hint = parsePhoneHint(text);
        if (!hint) return;
        const key = JSON.stringify([hint.length, hint.prefix, Array.from(hint.cells, (c) => c ?? '*')]);
        if (!hints.has(key)) hints.set(key, { ...hint, sources: [] });
        const { sources } = hints.get(key);
        if (source && !sources.includes(source)) sources.push(source);
    });
    const list = [...hints.values()];
    const partners = list.map((a) => list.filter((b) => b !== a && samePhone(a, b)));
    const unsure = new Set(
        list.filter((_, i) => partners[i].some((p) => partners[i].some((q) => p !== q && sharedDigits(p, q) < 0)))
    );
    const groups = [];
    const seen = new Set();
    list.forEach((start) => {
        if (seen.has(start)) return;
        seen.add(start);
        const group = [start];
        for (let i = 0; i < group.length && !unsure.has(start); i++) {
            partners[list.indexOf(group[i])].forEach((next) => {
                // agrees with every one already in, not only with the one that led to it
                if (seen.has(next) || unsure.has(next) || group.some((h) => sharedDigits(h, next) < 0)) return;
                seen.add(next);
                group.push(next);
            });
        }
        groups.push(group);
    });
    return groups
        .map((group) => {
            const number = combine(group);
            const known = number.cells.filter((c) => c !== undefined).length + number.prefix.length;
            return {
                text: group.length > 1 ? phoneText(number) : group[0].raw,
                parts: group.map((h) => ({ text: h.raw, sources: h.sources })),
                known,
                length: number.length,
                full: Boolean(number.length && known === number.length),
            };
        })
        .sort((a, b) => b.known - a.known || b.parts.length - a.parts.length);
}

// Whether a masked address ("j***@gmail.com") can be this one
export function hintFitsEmail(hint, email) {
    const pattern = String(hint)
        .trim()
        .split(/[*•●…]+/)
        .map((part) => part.replace(/[.+?^${}()|[\]\\]/g, '\\$&'))
        .join('.*');
    return new RegExp(`^${pattern}$`, 'i').test(String(email).trim());
}
