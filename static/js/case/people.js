// Investigation page: the People tab, which records are likely one person's and why
// (GET .../people). The analyst's answers are kept (PUT) and decide over the guess.

const peopleState = { loaded: false, data: null };
const PEOPLE_LEVELS = {
    likely: ['Likely the same person', 'text-emerald-300'],
    possible: ['Possibly the same person', 'text-amber-300'],
    unlikely: ['Little to go on', 'text-gray-400'],
};
const PEOPLE_SHOWN = 12;
const peopleOpen = new Set(); // lists opened whole, kept while the page is redrawn

async function loadPeople() {
    const box = document.getElementById('peopleList');
    peopleState.loaded = true;
    if (!box.innerHTML.trim())
        box.innerHTML =
            '<p class="text-gray-400"><i class="fas fa-spinner fa-spin mr-2"></i>Comparing the records…</p>';
    try {
        showPeople(await caseRequest('people'));
    } catch (error) {
        peopleState.loaded = false;
        box.innerHTML = `<p class="text-red-400 text-sm">The records could not be compared: ${escapeHtml(error.message)}</p>`;
    }
}

function peopleRecord(card) {
    const picture = card.picture && safeUrl(card.picture);
    const mark = picture
        ? `<img src="${escapeAttr(picture)}" alt="" loading="lazy" referrerpolicy="no-referrer" data-img-error="removeImage" class="w-8 h-8 rounded-full object-cover bg-gray-800 shrink-0">`
        : card.site
          ? `<img src="/api/oi/icon/${encodeURIComponent(card.site)}" alt="" data-img-error="siteIconFailed" class="w-5 h-5 rounded-sm shrink-0">`
          : `<i class="fas ${card.card === 'breach' ? 'fa-shield-halved' : 'fa-user'} text-gray-500 w-5 text-[13px] text-center shrink-0" aria-hidden="true"></i>`;
    return `<span class="flex items-center gap-2 min-w-0">${mark}<span class="min-w-0"><span class="block truncate text-gray-100">${escapeHtml(card.title)}${(card.flags || []).includes('password') ? ' <i class="fas fa-key text-red-400 text-[10px]" title="Leaked a password"></i>' : ''}</span>
        ${card.subtitle ? `<span class="block truncate text-xs text-gray-500">${escapeHtml(card.subtitle)}</span>` : ''}</span></span>`;
}

const peopleButton = (verdict, cards, person, label, title) =>
    `<button type="button" data-click="judgePeople" data-args="${clickArgs(verdict, cards, person)}" class="btn-secondary !py-1 !px-2.5 text-xs" title="${escapeAttr(title)}">${escapeHtml(label)}</button>`;

function couldBeHtml(row, person) {
    const [label, color] = PEOPLE_LEVELS[row.level];
    const reasons = (rows, sign, cls) =>
        rows
            .map(
                (r) =>
                    `<li class="flex gap-2"><span class="${cls} shrink-0" aria-hidden="true">${sign}</span><span>${pivotInText(r.text)}</span></li>`
            )
            .join('');
    return `<div class="py-3 first:pt-0 last:pb-0 grid md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_auto] gap-3 items-start text-sm">
        <div class="space-y-1.5 min-w-0">${row.cards.slice(0, 4).map(peopleRecord).join('')}${row.cards.length > 4 ? `<span class="text-xs text-gray-500">and ${escapeHtml(row.cards.length - 4)} more with it</span>` : ''}</div>
        <div class="min-w-0"><div class="text-xs ${color} mb-1">${label}</div>
            <ul class="text-xs text-gray-300 space-y-0.5">${reasons(row.for, '+', 'text-emerald-300')}${reasons(row.against, '−', 'text-red-300')}</ul></div>
        <div class="flex gap-2">${peopleButton(
            'same',
            row.cards.map((c) => c.id),
            person.id,
            'Same person',
            'Count these records as this person’s'
        )}
            ${peopleButton(
                'apart',
                row.cards.map((c) => c.id),
                person.id,
                'Not them',
                'Keep these records apart from this person'
            )}</div>
    </div>`;
}

function personHtml(p) {
    const photo = p.photo && safeUrl(p.photo);
    const why = p.why
        .map(
            (w) =>
                `<li>${pivotChip(w.type, w.value, w.display)} <span class="text-gray-400">${w.count > 1 ? `${escapeHtml(w.count)} records hold this ${escapeHtml(w.what)}` : `the ${escapeHtml(w.what)} looked up`}</span></li>`
        )
        .join('');
    const all = peopleOpen.has(`cards:${p.id}`);
    const cards = (all ? p.cards : p.cards.slice(0, PEOPLE_SHOWN))
        .map(
            (c) => `<div class="panel !p-2 flex items-center justify-between gap-2 text-sm group">${peopleRecord(c)}
                ${p.cards.length > 1 && c.id !== p.id ? `<button type="button" data-click="judgePeople" data-args="${clickArgs('apart', [c.id], p.id)}" class="text-gray-600 hover:text-white shrink-0" title="Not this person’s: take it out" aria-label="Not this person’s"><i class="fas fa-xmark text-[11px]"></i></button>` : ''}</div>`
        )
        .join('');
    const could = p.could_be.filter((c) => c.level !== 'unlikely');
    const little = p.could_be.filter((c) => c.level === 'unlikely');
    const list = (rows, key, limit) => {
        const open = peopleOpen.has(key);
        const shown = open ? rows : rows.slice(0, limit);
        return `<div class="divide-y divide-gray-800">${shown.map((c) => couldBeHtml(c, p)).join('')}</div>${rows.length > shown.length ? openListButton(key, `Show ${rows.length - shown.length} more`) : ''}`;
    };
    return `<section class="card">
        <div class="flex items-start gap-4">
            ${photo ? `<img src="${escapeAttr(photo)}" alt="" referrerpolicy="no-referrer" data-img-error="removeImage" class="w-16 h-16 rounded-lg object-cover bg-gray-800 shrink-0">` : ''}
            <div class="min-w-0 flex-1">
                <h2 class="text-lg font-semibold text-white break-words">${escapeHtml(p.name)}</h2>
                <ul class="text-sm mt-1.5 space-y-1">${why}${p.same_photo ? '<li class="text-gray-400"><i class="fas fa-image w-4 text-[12px] mr-1"></i>Accounts show the same profile photo</li>' : ''}${p.said.length ? '<li class="text-gray-400"><i class="fas fa-user-check w-4 text-[12px] mr-1"></i>Some records are here because you said so</li>' : ''}${!why && !p.same_photo && !p.said.length ? '<li class="text-gray-400">One record so far: the others below are compared with it.</li>' : ''}</ul>
                ${p.doubts.map((d) => `<p class="text-sm text-amber-300 mt-1.5"><i class="fas fa-triangle-exclamation mr-1.5 text-[12px]"></i>${escapeHtml(d)}. Check that these records belong together.</p>`).join('')}
            </div>
        </div>
        <div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-2 mt-4">${cards}</div>
        ${!all && p.cards.length > PEOPLE_SHOWN ? openListButton(`cards:${p.id}`, `Show all ${p.cards.length} records`) : ''}
        ${could.length ? `<h3 class="text-sm font-medium text-gray-300 mt-6 mb-3">Could be the same person</h3>${list(could, `could:${p.id}`, 8)}` : ''}
        ${little.length ? `<details class="mt-4" ${peopleOpen.has(`little:${p.id}`) ? 'open' : ''}><summary class="text-sm text-gray-400 cursor-pointer hover:text-white">${little.length} more with little to go on</summary><div class="mt-3">${list(little, `little:${p.id}`, 20)}</div></details>` : ''}
    </section>`;
}

const openListButton = (key, label) =>
    `<button type="button" data-click="openPeopleList" data-args="${clickArgs(key)}" class="text-sm text-purple-300 hover:text-white mt-3">${escapeHtml(label)}</button>`;

function showPeople(data) {
    peopleState.data = data;
    const waiting = data.photos.waiting;
    const button = document.getElementById('comparePhotos');
    button.classList.toggle('hidden', !waiting);
    button.innerHTML = `<i class="fas fa-image w-4 text-[13px] text-center" aria-hidden="true"></i>Compare ${escapeHtml(waiting)} profile photo${waiting === 1 ? '' : 's'}`;
    const alone = data.alone || [];
    const open = peopleOpen.has('alone');
    const html = [
        ...data.people.map(personHtml),
        alone.length
            ? `<section class="card"><h2 class="font-semibold text-white">Nothing in common with anyone</h2>
                <div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-2 mt-3">${(open ? alone : alone.slice(0, PEOPLE_SHOWN)).map((c) => `<div class="panel !p-2 text-sm">${peopleRecord(c)}</div>`).join('')}</div>
                ${!open && alone.length > PEOPLE_SHOWN ? openListButton('alone', `Show all ${alone.length}`) : ''}</section>`
            : '',
        (data.apart || []).length
            ? `<section class="card"><h2 class="font-semibold text-white mb-2">Kept apart by you</h2>${data.apart
                  .slice(0, 50)
                  .map(
                      (
                          a
                      ) => `<div class="flex items-center gap-3 py-1.5 text-sm">${peopleRecord(a.card)}<span class="text-gray-500 shrink-0">is not</span>${peopleRecord(a.from)}
                    <button type="button" data-click="judgePeople" data-args="${clickArgs(null, [a.card.id], a.from.id)}" class="ml-auto text-xs text-purple-300 hover:text-white shrink-0">Undo</button></div>`
                  )
                  .join('')}</section>`
            : '',
    ].join('');
    replaceKeepingImages(
        document.getElementById('peopleList'),
        html || '<p class="text-sm text-gray-400">No accounts or breaches to compare yet.</p>'
    );
}

// said on the graph: drawn again here when it was open
document.addEventListener('people:changed', (e) => {
    if (e.detail?.from === 'graph' && peopleState.loaded) loadPeople();
});

registerActions({
    openPeopleList(key) {
        peopleOpen.add(key);
        showPeople(peopleState.data);
    },
    async judgePeople(verdict, cards, person) {
        this.disabled = true;
        try {
            showPeople(await caseRequest('people', { method: 'PUT', body: { cards, person, verdict } }));
            document.dispatchEvent(new CustomEvent('people:changed', { detail: { from: 'tab' } }));
        } catch (error) {
            this.disabled = false;
            showTemporaryNotification(error.message, 'error');
        }
    },
    async comparePhotos() {
        this.disabled = true;
        this.innerHTML = '<i class="fas fa-spinner fa-spin w-4 text-[13px] text-center"></i>Comparing the photos…';
        try {
            const data = await caseRequest('people/photos', { method: 'POST' });
            showPeople(data);
            document.dispatchEvent(new CustomEvent('people:changed', { detail: { from: 'tab' } }));
            showTemporaryNotification(
                `${data.compared} photo${data.compared === 1 ? '' : 's'} compared${data.failed ? `, ${data.failed} didn't load` : ''}`,
                'success'
            );
        } catch (error) {
            showTemporaryNotification(error.message, 'error');
            loadPeople();
        } finally {
            this.disabled = false;
        }
    },
});
