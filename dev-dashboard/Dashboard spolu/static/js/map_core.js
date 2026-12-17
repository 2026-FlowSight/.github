'use strict';
/* Spoločné jadro mapy: dashboard (DEV12) aj trasa vozidla (DEV13) kreslia na tom istom podklade. */
(function () {
  const ATTR_DATA = SPEC.api ? 'Dáta: MsP a Mesto Pezinok' : 'Dáta: RoundaboutHD (Indianapolis, 86th St)';
  const STADIA = 'https://tiles.stadiamaps.com/tiles';
  const OSM = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';

  function create(el, { minZoom = 12, center, attribution = '' } = {}) {
    const map = L.map(el, { zoomControl: false, zoomSnap: 1, minZoom, maxZoom: 19 });
    map.attributionControl.setPrefix(false);
    L.control.scale({ position: 'bottomleft', imperial: false, maxWidth: 120 }).addTo(map);

    const bg = L.tileLayer(`${STADIA}/outdoors/{z}/{x}/{y}{r}.png`, {
      className: 'bm-bg', maxNativeZoom: 20, maxZoom: 19, keepBuffer: 4,
      attribution: `© <a href="https://stadiamaps.com/">Stadia Maps</a> © <a href="https://openmaptiles.org/">OpenMapTiles</a> ${OSM}${attribution ? ` · ${attribution}` : ''}`,
    }).addTo(map);

    let bad = 0, warned = false;
    bg.on('tileerror', (e) => {
      console.warn('[basemap]', e.tile?.src ?? e.coords);
      if (++bad >= 8 && !warned) { warned = true; window.dispatchEvent(new CustomEvent('basemap-error')); }
    });
    bg.on('tileload', () => { bad = 0; });

    for (const [name, z] of [['mask', 350], ['lots', 410], ['track', 430], ['badges', 590]]) map.createPane(name).style.zIndex = z;
    map.getContainer().dataset.basemap = 'bm-outdoors';
    map.createPane('trackArrows');
    Object.assign(map.getPane('trackArrows').style, { zIndex: 440, pointerEvents: 'none' });
    if (center) map.setView(center, minZoom + 2);
    return map;
  }

  // GeoJSON je [lng, lat] – zámena poradia je najčastejšia chyba pri trasách
  const toLL = (g) => (g ?? []).map((p) => (Array.isArray(p) ? [p[0], p[1]] : [p.lat, p.lng]));

  const PIN = '<svg viewBox="0 0 32 40"><path class="pin-shape" d="M16 38.5S3.5 25.8 3.5 15.5a12.5 12.5 0 0 1 25 0C28.5 25.8 16 38.5 16 38.5z"/></svg>';
  function pinIcon({ status = 'unknown', no = '', rough = false, selected = false } = {}) {
    return L.divIcon({
      className: ['pin', `is-${status}`, rough ? 'is-rough' : '', selected ? 'is-selected' : ''].filter(Boolean).join(' '),
      iconSize: [0, 0],
      html: `<span class="pin-body">${PIN}<svg class="pin-glyph"><use href="#i-camera"/></svg></span>${no ? `<span class="pin-no">${String(no).replace(/[<>&"]/g, '')}</span>` : ''}`,
    });
  }

  window.FlowSightMap = { create, toLL, pinIcon };
})();
