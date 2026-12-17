'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const API = window.FlowSightAPI;
  const { create, toLL, pinIcon } = window.FlowSightMap;
  const SITE = window.FlowSightSite?.id ?? 'pezinok';
  const map = create('map', {
    minZoom: 11,
    attribution: SITE === 'pezinok' ? 'Dáta: MsP a Mesto Pezinok' : 'Dáta: RoundaboutHD',
  });
  const LAYER = L.layerGroup().addTo(map);
  const VID = new URLSearchParams(location.search).get('vid');
  const PAD = { paddingTopLeft: [40, 56], paddingBottomRight: [64, 24] };

  const line = (dashed) => ({ pane: 'track', color: '#1d6fe5', weight: 3, opacity: 0.75, dashArray: dashed ? '6 8' : null, interactive: false });
  const ts = (s) => Number(s.ts) || Date.parse(s.timestamp) || 0;
  const esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const fmt = (ms) => (ms ? new Date(ms).toLocaleString('sk-SK', { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' }) : '–');

  let shown = [];      // placed + unplaced, rovnaké poradie ako v paneli
  let placed = [];     // body, ktoré vieme nakresliť
  let runToken = 0;

  let camById = new Map();
  const shortName = (c) => String(c?.name ?? '').replace(/^Kamera\s+\S+\s*[–-]\s*/, '');

  // namiesto pôvodného: const nameOf = (s) => s.camera_name ?? s.camera;
  const nameOf = (s) => {
    const c = camById.get(s.camera);
    return c ? shortName(c) || c.name : (s.camera_name ?? s.camera ?? '–');
  };

  /* ---------- ovládanie ---------- */
  $('zoom-in')?.addEventListener('click', () => map.zoomIn());
  $('zoom-out')?.addEventListener('click', () => map.zoomOut());
  $('fit')?.addEventListener('click', () => fitAll());
  $('banner')?.addEventListener('click', (e) => { if (e.target.closest('[data-retry]')) location.reload(); });
  document.querySelector('[data-close-track]')?.addEventListener('click', () => { $('track-panel').hidden = true; });

  function fitAll() {
    const b = L.latLngBounds(placed.map((s) => [s.lat, s.lng]));
    if (b.isValid()) map.fitBounds(b, { ...PAD });
  }

  /* ---------- cestné úseky ---------- */
  const routeCache = new Map();
  /** Cesta medzi dvoma bodmi z OSRM (demo). null = nevieme, kreslíme priamku. */
  function roadGeometry(a, b) {
    const key = `${a.lat.toFixed(5)},${a.lng.toFixed(5)};${b.lat.toFixed(5)},${b.lng.toFixed(5)}`;
    if (!routeCache.has(key)) {
      routeCache.set(key, fetch(
        `https://router.project-osrm.org/route/v1/driving/${a.lng},${a.lat};${b.lng},${b.lat}?geometries=geojson&overview=full`,
      ).then((r) => r.json())
       .then((j) => (j.code === 'Ok' ? j.routes[0].geometry.coordinates : null))
       .catch(() => null));
    }
    return routeCache.get(key);
  }

  /* ---------- kreslenie ---------- */
  const PIN_SVG = '<svg viewBox="0 0 32 40"><path class="pin-shape" '
      + 'd="M16 38.5S3.5 25.8 3.5 15.5a12.5 12.5 0 0 1 25 0C28.5 25.8 16 38.5 16 38.5z"/></svg>';

  const sightIcon = (n) => L.divIcon({
    className: 'pin is-track',
    iconSize: [0, 0],
    html: `<span class="pin-body">${PIN_SVG}<span class="pin-num">${n}</span></span>`,
  });

  const markerBy = new Map();
  function drawMarkers() {
    markerBy.clear();
    placed.forEach((s, i) => {
      const m = L.marker([s.lat, s.lng], {
        pane: 'badges', keyboard: true,
        icon: sightIcon(i + 1),
      })
        .bindTooltip(`${i + 1}. ${esc(nameOf(s))}`, { className: 'tip', direction: 'top', offset: [0, -44] })
        .on('click', () => focusSighting(i))
        .addTo(LAYER);
      markerBy.set(i, m);
    });
  }

  const bearing = (a, b) => {
    const f1 = a[0] * Math.PI / 180, f2 = b[0] * Math.PI / 180, dl = (b[1] - a[1]) * Math.PI / 180;
    const y = Math.sin(dl) * Math.cos(f2);
    const x = Math.cos(f1) * Math.sin(f2) - Math.sin(f1) * Math.cos(f2) * Math.cos(dl);
    return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
  };

  const arrowIcon = (color, deg) => L.divIcon({
    className: 'seg-arrow',
    html: `<svg viewBox="0 0 14 14" style="transform:rotate(${Math.round(deg)}deg)">` +
          `<path d="M7 1.5 12.4 12.6 7 9.9 1.6 12.6Z" fill="${color}"/></svg>`,
    iconSize: [14, 14], iconAnchor: [7, 7],
  });

  function arrowAnchor(pts) {                       // dva body okolo stredu, ďaleko od seba
    const mid = Math.floor(pts.length / 2);
    for (let k = 1; k < pts.length; k++) {
      const a = pts[(mid + k - 1) % pts.length], b = pts[(mid + k) % pts.length];
      if (map.distance(a, b) >= 25) return [a, b];
    }
    return [pts[0], pts[pts.length - 1]];
  }

  function drawTrack(t) {
    const byKey = new Map(placed.map((p) => [keyOf(p), p]));
    const legs = (t.segments ?? []).filter((s) => !s.impossible);
    const n = Math.max(1, legs.length - 1);

    legs.forEach((s, i) => {
      const a = byKey.get(keyOf(s.from)), b = byKey.get(keyOf(s.to));
      if (!a || !b || !Number.isFinite(a.lat) || !Number.isFinite(b.lat)) return;

      const geo = Array.isArray(s.geometry) && s.geometry.length > 1 ? s.geometry : null;
      const pts = geo ? toLL(geo) : [[a.lat, a.lng], [b.lat, b.lng]];
      const color = '#1d6fe5';;

      console.log("ptss", pts);

      L.polyline(pts, {
        pane: 'track', color,
        weight: 2.5 + 1.2 * (i / n),
        opacity: 0.55 + 0.4 * (i / n),
        dashArray: geo ? null : '6 8',
        interactive: false,
      }).addTo(LAYER);

      const [p, q] = arrowAnchor(pts);
      if (map.distance(p, q) >= 25) {
        L.marker(p, { pane: 'trackArrows', interactive: false, keyboard: false,
                      icon: arrowIcon(color, bearing(p, q)) }).addTo(LAYER);
      }
    });
    return legs.length;
  }

  function render(t, token) {
    LAYER.clearLayers();

    // 1) segmenty s geometriou po cestnej sieti (keď ich API posiela)
    let drawn = 0;
    for (const s of t.segments ?? []) {
      if (s.impossible || !s.geometry?.length) continue;
      L.polyline(toLL(s.geometry), line(false)).addTo(LAYER);
      drawn++;
    }

    // 2) piny hneď, nech mapa nečaká na sieť
    drawMarkers();
    drawTrack(t);
    renderPanel(t, drawn);
    fitAll();
  }

  const REDUCED = matchMedia('(prefers-reduced-motion: reduce)');
  const FOCUS_ZOOM = 17;
  let focused = -1;

  /* fokus na sighting */
  const FOCUS_PAD = [80, 80];
  function focusSighting(i) {
    const s = shown[i];
    if (!Number.isFinite(s?.lat)) return;

    map.panInside(L.latLng(s.lat, s.lng), { padding: FOCUS_PAD });   // hýbe sa len keď treba

    if (focused === i) return;
    focused = i;
    markerBy.forEach((m, idx) => m.getElement()?.classList.toggle('is-selected', idx === i));

    const list = $('track-list');
    list.querySelector('.sight.is-selected')?.classList.remove('is-selected');
    const row = list.querySelector(`[data-sight="${i}"]`);
    row?.classList.add('is-selected');
    row?.scrollIntoView({ block: 'nearest' });                        // bez smooth, nech to nesúperí s panom
  }

  $('track-list').addEventListener("click", (e) => {
    console.log(e.target);
    const b = e.target.closest('[data-sight]');
    if (b) focusSighting(Number(b.dataset.sight));
  });

  const keyOf = (s) => `${s.camera}|${ts(s)}`;
  const km = (m) => (m == null ? null : `${(m / 1000).toFixed(m < 10000 ? 1 : 0)} km`);
  const dur = (s) => (s == null ? null : s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);

  function sightRow(s, i) {
    const can = Number.isFinite(s.lat);
    const no = can ? placed.indexOf(s) + 1 : '–';
    const score = s.score != null ? Math.round(s.score * 100) : null;
    return `<li><button class="sight" data-sight="${i}"${can ? '' : ' disabled'}>
      <span class="sight-no${can && no === 1 ? ' is-first' : ''}">${no}</span>
      <span class="sight-main">
        <span class="sight-cam">${esc(nameOf(s))}</span>
        <span class="sight-time">${can ? fmt(ts(s)) : 'poloha neznáma'}</span>
      </span>
      ${score == null ? '' : `<span class="sight-score" title="${score} % zhoda"><i style="width:${score}%"></i></span>`}
    </button></li>`;
  }

  function legRow(seg) {
    if (seg.impossible) {
      return `<li class="sight-leg is-impossible"><span class="leg-bar"></span>
        <span>prejazd nemožný · ${esc(km(seg.distance_m) ?? '?')} za ${esc(dur(seg.dt_s) ?? '?')}</span></li>`;
    }
    const bits = [km(seg.distance_m), dur(seg.dt_s),
                  seg.speed_kmh != null ? `${Math.round(seg.speed_kmh)} km/h` : null,
                  seg.geometry ? null : 'bez čiary'].filter(Boolean);
    return `<li class="sight-leg"><span> -- ${esc(bits.join(' · '))} -- </span></li>`;
  }

  function renderPanel(t, drawn) {
    const sum = t.summary ?? {};
    console.log(sum);
    const stats = [
      [shown.length, 'na mape'],
      [sum.distance_m ? (sum.distance_m / 1000).toFixed(1) : '–', 'km spolu'],
      [sum.duration_s ? Math.round(sum.duration_s / 60) : '–', 'minút'],
    ];
    $('track-stats').innerHTML = stats
      .map(([v, l]) => `<div><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join('');

    const segs = new Map((t.segments ?? []).map((s) => [`${keyOf(s.from)}>${keyOf(s.to)}`, s]));
    const rows = [];
    shown.forEach((s, i) => {
      const prev = shown[i - 1];
      if (prev && Number.isFinite(prev.lat) && Number.isFinite(s.lat)) {
        const seg = segs.get(`${keyOf(prev)}>${keyOf(s)}`);
        if (seg) rows.push(legRow(seg));
      }
      rows.push(sightRow(s, i));
    });
    $('track-list').innerHTML = rows.join('');

    $('track-list').onclick = (e) => {
      const b = e.target.closest('[data-sight]');
      const p = b && shown[b.dataset.sight];
      if (p && Number.isFinite(p.lat)) map.panInside([p.lat, p.lng], { padding: [80, 80] });
    };
    $('track-panel').hidden = false;
  }

  /* ---------- dáta ---------- */
  async function load() {
    const token = ++runToken;
    if (!VID) {
      $('banner').textContent = 'Chýba parameter vid – otvorte trasu z výsledku hľadania.';
      $('banner').hidden = false;
      return;
    }
    try {
      const [t, cams] = await Promise.all([
        API.getJson(`/api/vehicles/${encodeURIComponent(VID)}/track`),
        window.FlowSightSite.cameras(),
      ]);
      if (token !== runToken) return;

      const byId = cams?.byId instanceof Map ? cams.byId : new Map(Object.entries(cams?.byId ?? {}));
      camById = byId;

      const raw = [...(t.sightings ?? [])].sort((a, b) => ts(a) - ts(b));
      // poloha videnia = poloha kamery; payload súradnice nemá
      const withPos = raw.map((s) => {
        const ll = window.FlowSightSite.sightLL(s, cams.byId);
        return ll ? { ...s, lat: ll[0], lng: ll[1] } : s;
      });
      placed = withPos.filter((s) => Number.isFinite(s.lat));
      shown = [...placed, ...withPos.filter((s) => !Number.isFinite(s.lat))];

      console.log(token, runToken, shown);

      render(t, token);
    } catch (err) {
      if (token !== runToken) return;
      if (err?.name === 'AbortError') {          // niekto to zrušil, nie porucha API
        console.info('[track] zrušené, ignorujem');
        return;
      }
      if (err?.name === 'TimeoutError') {
        $('banner').innerHTML = 'API neodpovedá (timeout). <button class="link" data-retry>Skúsiť znova</button>';
        $('banner').hidden = false;
        return;
      }
      console.error('[track]', err);
      $('banner').innerHTML = 'Trasu sa nepodarilo načítať (beží API?). <button class="link" data-retry>Skúsiť znova</button>';
      $('banner').hidden = false;
    }
  }

  load();
})();
