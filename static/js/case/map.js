// Investigation page: the Map tab, the places the records name (GET .../places). Everything is on
// this computer: the outline (Natural Earth) and the list that says where a place is (GeoNames),
// so no map service learns what a case is about.

const mapState = { loaded: false, places: [], world: null, view: null, selected: null };
const MAP_WIDTH = 1000; // the world, in its own units (Mercator); the view is a part of it
const MAP_TOP = 78; // degrees: no land worth showing past it, and Mercator stretches it
const mapX = (lon) => ((lon + 180) / 360) * MAP_WIDTH;
const mapY = (lat) => {
    const l = (Math.max(-60, Math.min(MAP_TOP, lat)) * Math.PI) / 180;
    const top = (MAP_TOP * Math.PI) / 180;
    const y = (a) => Math.log(Math.tan(Math.PI / 4 + a / 2));
    return ((y(top) - y(l)) / (2 * Math.PI)) * MAP_WIDTH;
};
const MAP_HEIGHT = mapY(-60);
const MAP_CLOSEST = 12; // units across: about a small country

async function loadMap() {
    const box = document.getElementById('mapList');
    mapState.loaded = true;
    try {
        const [data, world] = await Promise.all([
            caseRequest('places'),
            mapState.world || fetch(document.getElementById('mapCanvas').dataset.world).then((r) => r.json()),
        ]);
        mapState.places = data.places;
        mapState.unplaced = data.unplaced;
        if (!mapState.world) {
            mapState.world = world;
            drawWorld(world);
        }
        renderPlaces();
        fitPlaces();
    } catch (error) {
        mapState.loaded = false;
        box.innerHTML = `<p class="text-red-400 text-sm">The map could not be loaded: ${escapeHtml(error.message)}</p>`;
    }
}

function drawWorld(world) {
    const svg = document.getElementById('mapCanvas');
    const paths = world.map((country) => {
        let d = '';
        country.rings.forEach((ring) => {
            for (let i = 0; i < ring.length; i += 2)
                d += `${i ? 'L' : 'M'}${mapX(ring[i] / 100).toFixed(2)} ${mapY(ring[i + 1] / 100).toFixed(2)}`;
            d += 'Z';
        });
        return `<path d="${d}"><title>${escapeHtml(country.name)}</title></path>`;
    });
    svg.innerHTML = `<g class="map-land">${paths.join('')}</g>`;
    let drag = null;
    svg.addEventListener('pointerdown', (e) => {
        drag = { x: e.clientX, y: e.clientY, view: { ...mapState.view } };
        svg.setPointerCapture(e.pointerId);
    });
    svg.addEventListener('pointermove', (e) => {
        if (!drag) return;
        const scale = drag.view.w / svg.parentElement.clientWidth;
        setMapView({
            ...drag.view,
            x: drag.view.x - (e.clientX - drag.x) * scale,
            y: drag.view.y - (e.clientY - drag.y) * scale,
        });
    });
    ['pointerup', 'pointercancel'].forEach((name) => svg.addEventListener(name, () => (drag = null)));
    svg.parentElement.addEventListener(
        'wheel',
        (e) => {
            e.preventDefault();
            const step = e.deltaMode ? e.deltaY * 16 : e.deltaY;
            zoomMap(Math.exp(Math.max(-1, Math.min(1, step * 0.0025))), e);
        },
        { passive: false }
    );
    new ResizeObserver(() => mapState.view && setMapView(mapState.view)).observe(svg);
}

function setMapView(view) {
    const svg = document.getElementById('mapCanvas');
    const shape = svg.parentElement.clientHeight / Math.max(1, svg.parentElement.clientWidth);
    const w = Math.max(MAP_CLOSEST, Math.min(MAP_WIDTH, view.w));
    const h = w * shape;
    const keep = (at, size, all) => (size >= all ? (all - size) / 2 : Math.max(0, Math.min(all - size, at)));
    mapState.view = { w, x: keep(view.x, w, MAP_WIDTH), y: keep(view.y, h, MAP_HEIGHT) };
    svg.setAttribute('viewBox', `${mapState.view.x} ${mapState.view.y} ${w} ${h}`);
    placeMarks();
}

function zoomMap(factor, at = null) {
    const svg = document.getElementById('mapCanvas');
    const box = svg.getBoundingClientRect();
    const [px, py] = at ? [(at.clientX - box.left) / box.width, (at.clientY - box.top) / box.height] : [0.5, 0.5];
    const { x, y, w } = mapState.view;
    const h = (w * box.height) / box.width;
    const size = Math.max(MAP_CLOSEST, Math.min(MAP_WIDTH, w * factor));
    // the place under the pointer stays under it
    setMapView({ w: size, x: x + px * (w - size), y: y + py * (h - (size * box.height) / box.width) });
}

function fitPlaces(places = mapState.places) {
    const svg = document.getElementById('mapCanvas');
    if (!places.length) return setMapView({ x: 0, y: 0, w: MAP_WIDTH });
    const xs = places.map((p) => mapX(p.lon));
    const ys = places.map((p) => mapY(p.lat));
    const [x1, x2, y1, y2] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const shape = svg.parentElement.clientWidth / Math.max(1, svg.parentElement.clientHeight);
    const w = Math.max((x2 - x1) * 1.3, (y2 - y1) * 1.4 * shape, 60);
    setMapView({ w, x: (x1 + x2 - w) / 2, y: (y1 + y2 - w / shape) / 2 });
}

// The marks are over the map, not in it, so they keep their size; ones that would cover each other are one
function placeMarks() {
    const svg = document.getElementById('mapCanvas');
    const layer = document.getElementById('mapMarks');
    const { x, y, w } = mapState.view;
    const scale = svg.parentElement.clientWidth / w;
    const groups = [];
    mapState.places.forEach((p, index) => {
        const at = { x: (mapX(p.lon) - x) * scale, y: (mapY(p.lat) - y) * scale };
        const near = groups.find((g) => Math.hypot(g.x - at.x, g.y - at.y) < 22);
        if (near) near.places.push(index);
        else groups.push({ ...at, places: [index] });
    });
    layer.innerHTML = groups
        .filter(
            (g) =>
                g.x > -20 &&
                g.y > -20 &&
                g.x < svg.parentElement.clientWidth + 20 &&
                g.y < svg.parentElement.clientHeight + 20
        )
        .map((g) => {
            const all = g.places.map((i) => mapState.places[i]);
            const count = all.reduce((n, p) => n + p.records.length, 0);
            const rough = all.every((p) => p.approximate);
            const selected = g.places.includes(mapState.selected);
            const title = all
                .slice(0, 6)
                .map((p) => `${p.name}${p.approximate ? ' (approximate)' : ''}`)
                .join('\n');
            return `<button type="button" data-click="pickMapMark" data-args="${clickArgs(g.places)}" class="map-mark ${rough ? 'is-rough' : ''} ${selected ? 'is-selected' : ''}" style="left:${g.x.toFixed(1)}px;top:${g.y.toFixed(1)}px" title="${escapeAttr(title)}" aria-label="${escapeAttr(title)}">${count > 1 ? count : ''}</button>`;
        })
        .join('');
}

function placeHtml(p, index) {
    const records = p.records
        .slice(0, 6)
        .map((r) => {
            const text = `${escapeHtml(r.title)}${r.subtitle ? ` <span class="text-gray-500">${escapeHtml(r.subtitle)}</span>` : ''}`;
            return `<li class="truncate" title="${escapeAttr(`Written as: ${r.said}`)}">${r.result_id ? `<a href="#result-${encodeURIComponent(r.result_id)}" class="text-gray-300 hover:text-purple-300">${text}</a>` : text}</li>`;
        })
        .join('');
    const how = p.network
        ? p.note
        : p.guess
          ? 'Several places have this name: the biggest is shown.'
          : p.precision === 'country'
            ? 'Only the country is known: the mark is in its middle.'
            : p.precision === 'region'
              ? 'Only the region is known: the mark is in its middle.'
              : '';
    const zoom = { point: 16, city: 11, region: 7, country: 5 }[p.precision];
    return `<div data-place="${index}" class="panel ${mapState.selected === index ? '!border-purple-500' : ''}">
        <div class="flex items-start justify-between gap-2">
            <button type="button" data-click="pickPlace" data-args="${clickArgs(index)}" class="text-left text-gray-100 hover:text-purple-300">${escapeHtml(p.name)}</button>
            <a href="https://www.openstreetmap.org/?mlat=${encodeURIComponent(p.lat)}&mlon=${encodeURIComponent(p.lon)}#map=${zoom}/${encodeURIComponent(p.lat)}/${encodeURIComponent(p.lon)}" target="_blank" rel="noopener noreferrer" class="text-gray-500 hover:text-white shrink-0" title="Open in OpenStreetMap"><i class="fas fa-arrow-up-right-from-square text-[10px]"></i></a>
        </div>
        ${p.approximate ? `<div class="text-xs text-amber-300 mt-0.5">Approximate. <span class="text-gray-500">${escapeHtml(how)}</span></div>` : ''}
        <ul class="text-xs mt-1.5 space-y-0.5">${records}${p.records.length > 6 ? `<li class="text-gray-500">and ${escapeHtml(p.records.length - 6)} more</li>` : ''}</ul>
    </div>`;
}

function renderPlaces() {
    const unplaced = mapState.unplaced || [];
    document.getElementById('mapList').innerHTML =
        (mapState.places.length
            ? mapState.places.map(placeHtml).join('')
            : '<p class="text-sm text-gray-400">No record names a place yet.</p>') +
        (unplaced.length
            ? `<div class="text-xs text-gray-500 pt-2"><div class="mb-1">Not on the map (no such place in the list):</div>${unplaced.map((t) => `<div class="truncate text-gray-400">${pivotInText(t)}</div>`).join('')}</div>`
            : '');
}

function selectPlace(index, move = true) {
    mapState.selected = index;
    const p = mapState.places[index];
    renderPlaces();
    if (move) {
        const svg = document.getElementById('mapCanvas');
        const w = Math.min(mapState.view.w, 90);
        setMapView({
            w,
            x: mapX(p.lon) - w / 2,
            y: mapY(p.lat) - (w * svg.parentElement.clientHeight) / svg.parentElement.clientWidth / 2,
        });
    } else placeMarks();
}

registerActions({
    zoomMapIn: () => zoomMap(0.6),
    zoomMapOut: () => zoomMap(1.7),
    fitMap() {
        mapState.selected = null;
        renderPlaces();
        fitPlaces();
    },
    pickPlace: (index) => selectPlace(index),
    pickMapMark(places) {
        const near = places.map((i) => mapState.places[i]);
        const spread = Math.max(
            ...near.map((p) => Math.hypot(mapX(p.lon) - mapX(near[0].lon), mapY(p.lat) - mapY(near[0].lat)))
        );
        // several in one mark: closer, until they come apart
        if (places.length > 1 && spread > 0.5 && mapState.view.w > MAP_CLOSEST * 1.5) return fitPlaces(near);
        selectPlace(places[0], false);
        document.querySelector(`[data-place="${places[0]}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    },
});
