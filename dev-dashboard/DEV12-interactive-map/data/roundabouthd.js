'use strict';
/* Kamery datasetu RoundaboutHD – Indianapolis, 86th Street.
   4 statické zábery, 1 min HD záznam; súradnice sú v DMS v zadaní, tu už desatinné. */
window.ROUNDABOUTHD = {
  id: 'roundabout',
  label: 'RoundaboutHD',
  source: 'dataset',
  cameras: [
    { id: 'rbh-1', no: '1', name: 'Kamera 1 – 86th St, západný vjazd', street: '86th Street', area: 'RoundaboutHD',
      lat: 39.926972, lng: -86.106194, type: 'statická', status: 'online' },
    { id: 'rbh-2', no: '2', name: 'Kamera 2 – 86th St, stred-západ', street: '86th Street', area: 'RoundaboutHD',
      lat: 39.927000, lng: -86.098944, type: 'statická', status: 'online' },
    { id: 'rbh-3', no: '3', name: 'Kamera 3 – 86th St, stred-východ', street: '86th Street', area: 'RoundaboutHD',
      lat: 39.927389, lng: -86.088917, type: 'statická', status: 'online' },
    { id: 'rbh-4', no: '4', name: 'Kamera 4 – 86th St, východný vjazd', street: '86th Street', area: 'RoundaboutHD',
      lat: 39.926889, lng: -86.079972, type: 'statická', status: 'online' },
  ],
};
