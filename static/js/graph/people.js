// Whose record it is (GET .../people, services/investigations/people.py): the records that are
// likely one person's have one frame, a dashed line goes to a person from a record that could be
// theirs too, and the panel says why and asks. The answer is the People tab's (PUT .../people).
// Methods of GraphView (view.js).
import { OFF } from './style.js';
import { FONT } from './tiles.js';
import { esc } from './view.js';

// not purple (the selection), amber (leads) or red (a leaked password)
const COLORS = [
    { line: '#3f8f89', fill: '#111b1f' },
    { line: '#4c74b0', fill: '#121826' },
    { line: '#a0597a', fill: '#1c131d' },
    { line: '#5f8f4d', fill: '#141b18' },
    { line: '#7b87a6', fill: '#161924' },
];
const PAD = 13; // cards nearer than twice this share one frame
const LINES_MAX = 12;
const PLAIN = { section: (title, inner) => title + inner, nodeRow: (x) => x.id };
const NEAR = 0.2; // zoomed further out the trees are summed up instead (lanes.js)

export const peopling = {
    buildPeople() {
        this.peopleData = null;
        this.peopleOn = true;
        try {
            this.peopleOn = localStorage.getItem('graphPeople') !== 'off';
        } catch {
            /* on */
        }
        this.showPeopleButton();
        document.addEventListener('people:changed', (e) => e.detail?.from !== 'graph' && this.loadPeople());
        this.panel.addEventListener('click', (e) => {
            const button = e.target.closest('[data-person-verdict]');
            if (button) this.judgePerson(button);
        });
    },

    showPeopleButton() {
        const button = this.root.querySelector('[data-people-button]');
        button.setAttribute('aria-pressed', String(this.peopleOn));
        button.classList.toggle('!text-purple-300', this.peopleOn);
    },

    togglePeople() {
        this.peopleOn = !this.peopleOn;
        try {
            localStorage.setItem('graphPeople', this.peopleOn ? 'on' : 'off');
        } catch {
            /* for this page only */
        }
        this.showPeopleButton();
        this.scheduleLanes();
        if (this.peopleOn && this.peopleData && !this.peopleWorthDrawing())
            window.showTemporaryNotification?.(
                'Nothing to frame: every record here belongs to one person, or none can be told apart yet',
                'info'
            );
    },

    async loadPeople() {
        const request = (this.peopleRequest = (this.peopleRequest || 0) + 1);
        try {
            const data = await this.api('people');
            if (request === this.peopleRequest) this.setPeople(data);
        } catch {
            /* the graph is drawn without them */
        }
    },

    setPeople(data) {
        const whose = () => (this.panelNode && this.personOf ? this.personBlock(this.panelNode, PLAIN) : '');
        const before = whose();
        this.peopleData = data;
        this.personOf = new Map(); // node id -> the person
        this.couldBe = new Map(); // card id -> [{ person, row }]
        data.people.forEach((person, i) => {
            person.color = COLORS[i % COLORS.length];
            person.nodes = [
                ...person.why.filter((w) => w.searched).map((w) => `e:${w.key}`),
                ...person.cards.map((c) => c.id),
            ];
            person.nodes.forEach((id) => this.personOf.has(id) || this.personOf.set(id, person));
            for (const row of person.could_be) {
                if (row.level === 'unlikely') continue;
                for (const c of row.cards) this.couldBe.set(c.id, [...(this.couldBe.get(c.id) || []), { person, row }]);
            }
        });
        this.scheduleLanes();
        // the open panel says whose the record is
        const details = this.panelDetails;
        if (details && details.node.id === this.panelNode && whose() !== before)
            this.panel.innerHTML = this.panelFrame(details.node, this.panelBody(details));
    },

    // One person and nobody else: a frame around everything says nothing
    peopleWorthDrawing() {
        const d = this.peopleData;
        return !!d?.people.length && (d.people.length > 1 || d.alone.length > 0 || d.people[0].could_be.length > 0);
    },

    // A person's nodes on the graph now, with the folded lists of accounts found for them
    drawnOf(person) {
        const out = [];
        for (const id of person.nodes) {
            const n = this.cy.getElementById(id);
            if (!n.length || n.is(OFF)) continue;
            out.push(n);
            if (/^e:(email|phone|telegram_id|gaia_id|vk):/.test(id))
                n.outgoers('node[kind = "group"][card]')
                    .not(OFF)
                    .forEach((g) => out.push(g));
        }
        return out;
    },

    drawPeople(ctx, { zoom, pan, view }) {
        if (!this.peopleOn || zoom < NEAR || !this.peopleWorthDrawing()) return;
        const sx = (x) => x * zoom + pan.x;
        const sy = (y) => y * zoom + pan.y;
        const drawn = new Map();
        for (const person of this.peopleData.people) {
            const boxes = this.drawnOf(person).map((n) => {
                const p = n.position();
                const [w, h] = [n.data('w') / 2, n.data('h') / 2];
                return { x: p.x, y: p.y, x1: p.x - w - PAD, x2: p.x + w + PAD, y1: p.y - h - PAD, y2: p.y + h + PAD };
            });
            if (!boxes.length) continue;
            drawn.set(person, boxes);
            const seen = boxes.filter((b) => b.x2 >= view.x1 && b.x1 <= view.x2 && b.y2 >= view.y1 && b.y1 <= view.y2);
            // every outline first, then every inside: what is left of the outlines is around them all
            ctx.beginPath();
            for (const b of seen) {
                const [x, y] = [sx(b.x1), sy(b.y1)];
                // (moveTo: a rounded rectangle is its own shape)
                ctx.moveTo(x, y);
                ctx.roundRect(x, y, (b.x2 - b.x1) * zoom, (b.y2 - b.y1) * zoom, 16 * zoom);
            }
            ctx.strokeStyle = person.color.line;
            ctx.lineWidth = Math.max(2, 3 * zoom);
            ctx.stroke();
            ctx.fillStyle = person.color.fill;
            ctx.fill();
        }
        // their names, over the leftmost node (what was looked up)
        const size = 12 * zoom;
        ctx.textBaseline = 'middle';
        if (size >= 6)
            for (const [person, boxes] of drawn) {
                const at = boxes.reduce((a, b) => (b.x1 < a.x1 || (b.x1 === a.x1 && b.y1 < a.y1) ? b : a));
                const name = person.name.length > 32 ? `${person.name.slice(0, 31)}…` : person.name;
                ctx.font = `600 ${size}px ${FONT}`;
                ctx.fillStyle = person.color.line;
                ctx.fillText(name, sx(at.x1 + 6), sy(at.y1 - 10));
            }
        this.drawCouldBe(ctx, drawn, { sx, sy, zoom });
    },

    // "Same person?": from a record to the nearest of the person's, the likeliest first
    drawCouldBe(ctx, drawn, { sx, sy, zoom }) {
        const rows = [];
        for (const person of drawn.keys())
            for (const row of person.could_be) if (row.level !== 'unlikely') rows.push({ person, row });
        rows.sort((a, b) => b.row.score - a.row.score);
        let left = LINES_MAX;
        for (const { person, row } of rows) {
            if (!left) break;
            const node = row.cards.map((c) => this.cy.getElementById(c.id)).find((n) => n.length && !n.is(OFF));
            if (!node) continue;
            left -= 1;
            const from = node.position();
            const far = (b) => (b.x - from.x) ** 2 + (b.y - from.y) ** 2;
            const to = drawn.get(person).reduce((a, b) => (far(b) < far(a) ? b : a));
            const likely = row.level === 'likely';
            ctx.beginPath();
            ctx.moveTo(sx(from.x), sy(from.y));
            ctx.lineTo(sx(to.x), sy(to.y));
            ctx.setLineDash([3 * zoom + 1, 5 * zoom + 1]);
            ctx.strokeStyle = person.color.line;
            ctx.globalAlpha = likely ? 1 : 0.6;
            ctx.lineWidth = Math.max(1, (likely ? 2.4 : 1.4) * zoom);
            ctx.stroke();
            ctx.setLineDash([]);
            const size = 10.5 * zoom;
            if (size >= 6) {
                const text = likely ? 'Likely the same person' : 'Same person?';
                ctx.font = `${size}px ${FONT}`;
                const w = ctx.measureText(text).width;
                const [x, y] = [sx((from.x + to.x) / 2), sy((from.y + to.y) / 2)];
                ctx.fillStyle = '#0e0f16';
                ctx.fillRect(x - w / 2 - 4, y - size, w + 8, size * 2);
                ctx.fillStyle = '#c2c4d2';
                ctx.fillText(text, x - w / 2, y);
            }
            ctx.globalAlpha = 1;
        }
    },

    // The panel's part: whose it is, or whose it could be, with why
    personBlock(id, { section, nodeRow }) {
        const data = this.peopleData;
        if (!data) return '';
        const attr = window.escapeAttr;
        const button = (verdict, cards, person, label) =>
            `<button type="button" class="btn-secondary !px-2.5 !py-1 !text-xs" data-person-verdict="${attr(verdict)}" data-person="${attr(person)}" data-person-cards="${attr(JSON.stringify(cards))}">${esc(label)}</button>`;
        const said = data.apart
            .filter((a) => a.card.id === id || a.from.id === id)
            .map((a) => {
                const other = a.card.id === id ? a.from : a.card;
                return `<div class="flex items-center justify-between gap-2 text-xs py-1"><span class="text-gray-400">You said it is not the same person as ${esc(other.title || other.id)}</span>${button('', [a.card.id], a.from.id, 'Undo')}</div>`;
            })
            .join('');
        const person = this.personOf.get(id);
        if (person) {
            const more = person.could_be.filter((r) => r.level !== 'unlikely');
            const theirs = id.startsWith('c:');
            if (!theirs && !more.length) return said;
            const mark = person.said.includes(id)
                ? button(
                      '',
                      person.said.filter((c) => c !== id),
                      id,
                      'Undo “same person”'
                  )
                : '';
            return (
                section(
                    'Person',
                    `<div class="flex items-center justify-between gap-2"><span class="min-w-0"><span class="block truncate text-gray-200">${esc(person.name)}</span><span class="block text-xs text-gray-500">${esc(person.cards.length)} record${person.cards.length === 1 ? '' : 's'}</span></span>${mark || (theirs && id !== person.id ? button('apart', [id], person.id, 'Not theirs') : '')}</div>${said}`
                ) +
                (theirs
                    ? ''
                    : section(
                          'Could be theirs too',
                          more
                              .slice(0, 8)
                              .map((r) => nodeRow(r.cards[0]))
                              .join('')
                      ))
            );
        }
        const reason = (r, sign, color) =>
            `<div class="flex gap-2 text-xs"><span class="${color} w-2 shrink-0">${sign}</span><span class="text-gray-300 break-words min-w-0">${esc(r.text)}</span></div>`;
        const could = (this.couldBe.get(id) || [])
            .map(({ person: p, row }) => {
                const cards = row.cards.map((c) => c.id);
                return `<div class="panel !p-3 space-y-2">
                    <div class="text-gray-200">${row.level === 'likely' ? 'Likely' : 'Maybe'} ${esc(p.name)}</div>
                    <div class="space-y-1">${row.for.map((r) => reason(r, '+', 'text-green-400')).join('')}${row.against.map((r) => reason(r, '−', 'text-amber-300')).join('')}</div>
                    <div class="flex gap-2">${button('same', cards, p.id, 'Same person')}${button('apart', cards, p.id, 'Not the same')}</div>
                </div>`;
            })
            .join('');
        return could || said ? section('Whose it is', could + said) : '';
    },

    async judgePerson(button) {
        const { personVerdict, person, personCards } = button.dataset;
        button.disabled = true;
        try {
            const response = await fetch(`/api/investigations/${this.investigationId}/people`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ cards: JSON.parse(personCards), person, verdict: personVerdict || null }),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
            this.peopleRequest = (this.peopleRequest || 0) + 1; // an older answer on its way is out of date
            this.setPeople(data);
            document.dispatchEvent(new CustomEvent('people:changed', { detail: { from: 'graph' } }));
        } catch (error) {
            button.disabled = false;
            window.showTemporaryNotification?.(`Not saved (${error.message})`, 'error');
        }
    },
};
