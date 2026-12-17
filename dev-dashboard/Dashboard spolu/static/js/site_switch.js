const API = window.FlowSightAPI;
const GIS = window.PEZINOK_LAYERS ?? {};
const fmtTime = (d) => {
  d = d instanceof Date ? d : new Date(d);
  console.log("d",d, typeof(d));
  return d.toLocaleTimeString('sk-SK', { hour: '2-digit', minute: '2-digit' });;
}


const $ = (id) => document.getElementById(id);
let live = { cameras: true, parking: true };
let lastOk = null;
let parkingUpdatedAt = null;

/* ================= Lokality ================= */
// Pezinok = cieľová lokalita (API DEV11), roundabout = vývojový dataset RoundaboutHD.
// Voľba je v ?site= a v localStorage; prepnutie je reload, žiadny skrytý stav.
const SITES = {
    pezinok:    { label: 'Pezinok',      api: true,  parking: true,  boundary: true,  minZoom: 12, center: [48.2876, 17.2668] },
    roundabout: { label: 'RoundaboutHD', api: true,  parking: false, boundary: false, minZoom: 10, center: [39.9271, -86.0930] },
};

let SITE, SPEC;
let applySiteUi = () => {};

/* nech je localstorage zdroj pravdy */
function pickSite(site) {
  let to_change = site;
  console.log("sss", site);

  try {
    const s = localStorage.getItem('flowsight.site');

    if (!site && SITES[s]) {to_change = s;}

    if (s && site === s) {
      console.log("nejdem xd");
      return s;
    }

  } catch {
    to_change = 'pezinok';
  }

  document.documentElement.dataset.site = to_change;
  localStorage.setItem('flowsight.site', to_change);
  console.log("zmena na",to_change);
  SITE = to_change;
  SPEC = SITES[SITE];
  document.querySelector('.brand-text small').textContent = (site === "pezinok") ? 'FlowSight · Pezinok' : 'FlowSight · RoundaboutHD';
  applySiteUi();
  return to_change;
}

pickSite();

/* nastav init */
let active_site_switch = document.querySelector(`div[data-site="${SITE}"]`);
active_site_switch.setAttribute('aria-current', 'true');

const site_switcher = document.querySelector('.site-switch');
if (site_switcher) {
  site_switcher.addEventListener("click", (e) => {
    const target = e.target;

    /* turn off other switch */
    if (active_site_switch && active_site_switch.hasAttribute('aria-current')) {
      active_site_switch.setAttribute('aria-current', 'false');
    }

    /* nastav nový ako aktívny */
    target.setAttribute('aria-current', 'true');
    active_site_switch = target;
    pickSite(target.dataset.site);
  })
}

for (const a of document.querySelectorAll('.site-switch div')) a.setAttribute('aria-current', String(a.dataset.site === SITE));




let freshState = '';
async function setFresh() {
  const el = $('fresh');
  let state, text;

  const status = await API.getApiStatus();

  if (status) {
    if (status.live) {
      text = `Dáta aktuálne · ${fmtTime(new Date(Date.now()))}`;
      console.log("helooo");
      console.log(new Date(Date.now()));
      console.log(fmtTime(new Date(Date.now())));
      state = "ok";
    }
    else {
      text = 'Spojenie prerušené';
      state = "down";
    }
  }
  else {
    text = "unknown status";
    state = "unknown";
  }

  el.querySelector('span').textContent = text;
  el.setAttribute('aria-live', state === el.dataset.state ? 'polite' : 'off');
  el.dataset.state = state;
  el.title = !SPEC.api
    ? `RoundaboutHD – ${window.ROUNDABOUTHD?.cameras?.length ?? 0} kamery z datasetu (data/roundabouthd.js)`
    : live.cameras || live.parking
      ? `FlowSight API ${API.base}. Stav kamier a obsadenosť parkovísk sú zatiaľ ukážkové.`
      : `API ${API.base} nebeží – kamery a parkoviská sú priamo z config/*.yaml`;
}
setFresh();
setInterval(setFresh, 15_000);

function setApiStatus(value) {
  if (isDemo() || state.apiStatus === value) return;
  state.apiStatus = value;
}

window.FlowSightSite = (function () {
  const id = pickSite();/* pickSite() ako doteraz */
  let cache = null;

  // Polohy kamier: pre Pezinok API (config YAML), pre dataset statický súbor.
  // Obe stranky (mapa aj trasa) musia brat odtialto, inak sa body trasie rozidu s pinmi.
  async function cameras() {
    if (cache) return cache;
    const items = id === 'pezinok' && window.FlowSightAPI
      ? (await window.FlowSightAPI.cameras()).items
      : (window.FLOWSIGHT_CAMERAS_BY_SITE?.[id] ?? []);
    cache = { items, byId: new Map(items.map((c) => [c.id, c])) };
    return cache;
  }

  // Súradnice videnia: z payloadu, inak poloha kamery. Null, keď ani jedno nie je.
  function sightLL(s, byId) {
    if (Number.isFinite(s?.lat) && Number.isFinite(s?.lng)) return [s.lat, s.lng];
    const c = byId.get(s?.camera);
    return c && Number.isFinite(c.lat) ? [c.lat, c.lng] : null;
  }

  return { id, spec: null, cameras, sightLL };
})();
