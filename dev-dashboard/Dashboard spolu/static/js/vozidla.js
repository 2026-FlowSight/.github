/*const API = (() => {
  const q = new URLSearchParams(location.search).get('api');
  if (q) return q.replace(/\/+$/, '');
  if (location.pathname.startsWith('/dashboard')) return '';        // servíruje DEV11
  return localStorage.getItem('flowsight-api') || 'http://127.0.0.1:8000';
})();*/

const COLOR_HEX = {biela: '#f1f2f4', 'sivá': '#8a9199', 'čierna': '#1b1e23', 'červená': '#c62828',
                   'modrá': '#1f6feb', 'zelená': '#2e7d32', 'žltá': '#f2c200', 'hnedá': '#7a5230'};
const BODY_LABEL = {auto: 'Auto', nakladne: 'Nákladné', motorka: 'Motorka', autobus: 'Autobus',
                    dodavka: 'Dodávka', nakladné: 'Nákladné'};
const st = {page: 1, perPage: 24, total: 0, views: [], idx: 0, vehicle: null};

const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const bodyLabel = (v) => BODY_LABEL[v] || cap(v || '');
const iso = (d) => d.toISOString();

async function getJSON(url) {
  console.log("posielam query",url);
  const r = await fetch(url, {headers: {Accept: 'application/json'}});
  if (!r.ok) throw new Error(`${r.status} ${r.statusText} – ${url}`);
  return r.json();
}

/* ---------- čas ---------- */
function setQuick(kind) {
  const now = new Date(), from = new Date(now), to = new Date(now);
  if (kind === 'today') { from.setHours(0, 0, 0, 0); to.setHours(23, 59, 0, 0); }
  else if (kind === 'yesterday') {
    from.setDate(from.getDate() - 1); from.setHours(0, 0, 0, 0);
    to.setDate(to.getDate() - 1); to.setHours(23, 59, 0, 0);
  } else if (kind === '7d') { from.setDate(from.getDate() - 7); }
  else { from.setHours(from.getHours() - 24); }
  $('f-date').value = from.toISOString().slice(0, 10);
  $('f-time').value = from.toTimeString().slice(0, 5);
  $('t-date').value = to.toISOString().slice(0, 10);
  $('t-time').value = to.toTimeString().slice(0, 5);
}

function range() {
  const f = new Date(`${$('f-date').value}T${$('f-time').value || '00:00'}`);
  const t = new Date(`${$('t-date').value}T${$('t-time').value || '23:59'}`);
  return {from: isNaN(f) ? null : iso(f), to: isNaN(t) ? null : iso(t)};
}

/* ---------- filtre ---------- */
function selected(name) {
  return [...document.querySelectorAll(`input[name="${name}"]:checked`)].map((i) => i.value);
}

function buildQuery() {
  try {
    const q = new URLSearchParams();
    const {from, to} = range();
    if (from) q.set('from', from);
    if (to) q.set('to', to);
    selected('camera').forEach((c) => q.append('camera', c));
    selected('color').forEach((c) => q.append('color', c));
    selected('body').forEach((b) => q.append('body', b));
    q.set('page', st.page);
    q.set('per_page', st.perPage);
    q.set('sort', $('sort').value === 'quality' ? 'quality' : 'time');
    return q;
  }
  catch (e) {
    console.log("chybaaa", e);
    throw e;
  }
}

async function loadCameras() {
  try {
    const data = await getJSON(`/api/cameras`);
    const cams = data.cameras || [];
    $('cams').innerHTML = cams.map((c) => `
      <label class="check"><input type="checkbox" name="camera" value="${c.id}" checked>
      <span>${c.name}</span><em class="vcount" data-cam="${c.id}"></em></label>`).join('');
  } catch {
    $('cams').innerHTML = '<p class="hint">Kamery sa nepodarilo načítať (API nebeží).</p>';
  }
}

const BASE_COLORS = ['biela', 'sivá', 'čierna', 'červená', 'modrá', 'zelená', 'žltá', 'hnedá'];

async function loadFacets() {
  let counts = {};
  try {
    const f = await getJSON(`/api/vehicle-filters`);
    counts = f.color || {};
    const bodies = Object.entries(f.body_type || {});
    if (bodies.length) {
      $('sec-body').hidden = false;
      $('bodies').innerHTML = bodies.map(([n, c]) => `
        <label class="chip"><input type="checkbox" name="body" value="${n}">
        <span>${bodyLabel(n)} (${c})</span></label>`).join('');
    }
    for (const [cam, n] of Object.entries(f.camera || {})) {
      const el = document.querySelector(`.vcount[data-cam="${cam}"]`);
      if (el) el.textContent = n;
    }
  } catch { /* farby ukážeme aj tak, len bez počtov */ }

  $('sec-color').hidden = false;
  $('colors').innerHTML = BASE_COLORS.map((name) => `
    <label class="swatch" title="${cap(name)}">
      <input type="checkbox" name="color" value="${name}">
      <span class="dot" style="--c:${COLOR_HEX[name]}"></span>
      <span style="text-align: center;">${cap(name)} (${counts[name] ?? 0})</span></label>`).join('');
}

/* ---------- galéria ---------- */
const fmt = (ts) => {
  const d = new Date(ts);
  return `${d.toLocaleDateString('sk-SK', {day: 'numeric', month: 'numeric', year: 'numeric'})}`;
};

function card(v) {
  const color = v.color ? `<i class="cdot" style="--c:${COLOR_HEX[v.color] || '#ccc'}"></i>` : '';
  return `
  <article class="vcard" tabindex="0" role="button" data-id="${v.original_id}"
           aria-label="Vozidlo ${v.original_id}, ${v.camera_name || v.camera}, ${fmt(v.timestamp)}">
    <div class="vmedia">${v.image_url ? `<img src="${v.image_url}" alt="" loading="lazy">` : '<span class="vnoimg">bez záberu</span>'}
      <span class="emb">emb.</span></div>
    <div class="vmeta">
      <span class="vwhen">${fmtTime(v.timestamp)}</span>
      <span class="vcam">${v.camera_name || v.camera || '—'}</span>
      <span class="vtype">${color}${bodyLabel(v.body_type) || 'Vozidlo'}${v.color ? ` · ${cap(v.color)}` : ''}</span>
    </div>
  </article>`;
}

function pager(total) {
  const pages = Math.max(1, Math.ceil(total / st.perPage));
  if (st.page > pages) { st.page = pages; return load(); }
  const btn = (p, label, on) => `<button type="button" class="pg${on ? ' is-on' : ''}" data-page="${p}"${on ? ' aria-current="page"' : ''}>${label}</button>`;
  const out = [];
  if (st.page > 1) out.push(btn(st.page - 1, '‹'));
  for (let p = 1; p <= pages; p++) {
    if (pages > 7 && Math.abs(p - st.page) > 2 && p !== 1 && p !== pages) {
      if (p === 2 || p === pages - 1) out.push('<span class="pgdots">…</span>');
      continue;
    }
    out.push(btn(p, p, p === st.page));
  }
  if (st.page < pages) out.push(btn(st.page + 1, '›'));
  $('pager').innerHTML = pages > 1 ? out.join('') : '';
  $('shown').textContent = total ? `Zobrazené: ${(st.page - 1) * st.perPage + 1}–${Math.min(st.page * st.perPage, total)} z ${total}` : '';
}

async function load() {
  $('grid').setAttribute('aria-busy', 'true');
  try {
    console.log("tryna load cars brother");
    const data = await getJSON(`/api/vehicles?${buildQuery()}`);
    console.log(data);

    st.total = data.total;
    $('count').textContent = `Nájdených: ${data.total} vozidiel`;
    st.views = data.vehicles;
    $('grid').innerHTML = st.views.map(card).join('');
    $('empty').hidden = data.vehicles.length > 0;
    pager(data.total);
  } catch (err) {
    $('grid').innerHTML = '';
    $('empty').hidden = false;
    $('empty').textContent = `API neodpovedá: ${err.message}`;
    console.log(err);
    $('count').textContent = 'Nájdených: —';
    pager(0);
  } finally {
    $('grid').setAttribute('aria-busy', 'false');
  }
}

/* ---------- detail: carousel + prejazdy ---------- */
async function openDetail(originalId) {
  const dlg = $('detail');
  $('d-title').textContent = 'Načítavam…';
  $('d-img').removeAttribute('src');
  $('d-thumbs').innerHTML = '';
  dlg.showModal();
  try {
    const v = await getJSON(`/api/vehicles/${originalId}`);
    st.vehicle = v;
    st.idx = Math.max(0, v.views.findIndex((w) => w.is_best));
    const cams = v.cameras.map((c) => c.name).join(' · ');
    $('d-title').textContent = `Vozidlo ${originalId.slice(0, 8)}…`;
    /*$('#d-sub').textContent = `${v.views.length} uhlov · ${v.views_total} pohľadov · ` +
      `${v.sightings_total} prejazdov · ${v.cameras.map((c) => c.name).join(' · ')}`;*/
    $('d-thumbs').innerHTML = v.views.map((w, i) =>
      `<button type="button" class="vthumb" data-i="${i}" aria-label="${w.camera_name}, uhol ${w.slot}">
        <img src="${w.image_url}" alt=""><span>${w.slot}${w.is_best ? ' ★' : ''}</span></button>`).join('');
    showView(st.idx);
  } catch (err) {
    $('d-cap').textContent = `uhol ${w.slot} · ${w.camera_name || w.camera} · ${new Date(w.timestamp).toLocaleString('sk-SK')}` +
        (w.is_best ? ' · najlepší' : '') + (w.quality_score != null ? ` · kvalita ${Number(w.quality_score).toFixed(2)}` : '');
  }
}


function showView(i) {
  const v = st.vehicle;
  if (!v || !v.views.length) return;
  st.idx = (i + v.views.length) % v.views.length;
  const w = v.views[st.idx];
  $('d-img').src = `${w.image_url}`;
  $('d-cap').textContent = `${fmtTime(w.timestamp)} · ${w.camera_name || w.camera} · slot ${w.slot}` +
    (w.is_best ? ' · najlepší pohľad' : '') +
    (w.quality_score != null ? ` · kvalita ${Number(w.quality_score).toFixed(2)}` : '');
  document.querySelectorAll('.vthumb').forEach((b, n) => b.setAttribute('aria-pressed', String(n === st.idx)));
}

/* ---------- udalosti ---------- */
document.addEventListener('click', (e) => {
  const card = e.target.closest('.vcard');
  if (card) return openDetail(card.dataset.id);
  const pg = e.target.closest('.pg');
  if (pg) { st.page = Number(pg.dataset.page); load(); return; }
  const thumb = e.target.closest('.vthumb');
  if (thumb) return showView(Number(thumb.dataset.i));
  const nav = e.target.closest('.vnav');
  if (nav) return showView(st.idx + Number(nav.dataset.dir));
  if (e.target.id === 'd-close') return $('detail').close();
});
$('detail').addEventListener('keydown', (e) => {
  if (e.key === 'ArrowLeft') showView(st.idx - 1);
  if (e.key === 'ArrowRight') showView(st.idx + 1);
});
$('filters').addEventListener('submit', (e) => { e.preventDefault(); st.page = 1; load(); });
$('filters').addEventListener('reset', () => {
  setTimeout(() => { $('quick input[value="24h"]').checked = true; setQuick('24h'); st.page = 1; load(); }, 0);
});
$('quick').addEventListener('change', (e) => { setQuick(e.target.value); st.page = 1; load(); });
$('f-date').addEventListener('change', () => { $('quick input').forEach((i) => (i.checked = false)); });
$('sort').addEventListener('change', () => { st.page = 1; load(); });
$('cams-all').addEventListener('click', () => {
  document.querySelectorAll('input[name="camera"]').forEach((i) => (i.checked = true));
});
$('cams-none').addEventListener('click', () => {
  document.querySelectorAll('input[name="camera"]').forEach((i) => (i.checked = false));
});

setQuick('7d');
Promise.all([loadCameras(), loadFacets()]).then(load);
