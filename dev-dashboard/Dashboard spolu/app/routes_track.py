"""Trasa vozidla: ktoré kamery ho videli a kadiaľ medzi nimi išlo."""
from __future__ import annotations

from .graph import CameraGraph
from datetime import datetime
from pathlib import Path
import time
import threading
from fastapi import APIRouter, HTTPException, Query
from qdrant_client import models

from .config import get_settings, load_cameras
from .graph import CameraGraph
from .store import QdrantStore, StoreUnavailable, point_ts

settings = get_settings()



def media_url(path: str | None) -> str | None:
    if not path:
        return None
    if path.startswith(("http://", "https://", "/")):
        return path
    return f"/media/{Path(path).as_posix().lstrip('./')}"


def _ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000.0


def build_router(store: QdrantStore) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["Trasa"])
    graph: CameraGraph = CameraGraph.load(load_cameras(), path=None)

    def sightings_of(original_id: str) -> list[dict]:
        try:
            c = store.client()
        except StoreUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        flt = models.Filter(must=[models.FieldCondition(
            key="original_id", match=models.MatchValue(value=original_id))])
        pts, _ = c.scroll(settings.collection_reid, limit=1000, scroll_filter=flt,
                          with_payload=True, with_vectors=False)
        out = []
        for p in pts:
            pl = p.payload or {}
            ts = point_ts(pl, settings.timezone)
            if ts is None:
                continue
            out.append({
                "id": str(p.id),
                "camera": pl.get("camera"),
                "ts": ts,
                "time": datetime.fromtimestamp(ts, settings.timezone).isoformat(timespec="seconds"),
                "view": pl.get("slot"),
                "image_url": media_url(pl.get("reid_crop_path") or pl.get("frame_path")),
            })
        out.sort(key=lambda s: s["ts"])
        return out

    @router.get("/graph/status", summary="Stav road graphu")
    def graph_status():
        return graph.status()

    @router.get("/vehicles/{original_id}/track",
                summary="Všetky výskyty auta a odvodená trasa medzi nimi")
    def vehicle_track(
        original_id: str,
        route: bool = Query(True, description="Načítať geometriu trasy z OSRM"),
    ):
        T0 = time.perf_counter()
        tag = f"[track {original_id[:8]} {threading.current_thread().name}]"
        print(f"{tag} START route={route}", flush=True)

        t = time.perf_counter()
        sites = sightings_of(original_id)
        print(f"{tag} sightings_of        {_ms(t):8.1f} ms  n={len(sites)}", flush=True)

        if not sites:
            raise HTTPException(404, f"Vozidlo {original_id} nie je v kolekcii "
                                     f"{settings.collection_reid}.")

        segs = []
        n_leg = n_route = n_unknown = n_impossible = 0
        t_leg = t_route = t_geom = 0.0
        t_loop = time.perf_counter()

        for i, (a, b) in enumerate(zip(sites, sites[1:])):
            dt = b["ts"] - a["ts"]

            t = time.perf_counter()
            #print(graph.legs)
            camera_a, camera_b = a["camera"], b["camera"]
            if camera_a == camera_b:
                print("Nemôžeš mať cestu do rovnakej kamery", camera_a)
                continue

            try:
                s = f'{camera_a}>{camera_b}'
                leg = graph.legs[s]
            except(KeyError):
                print("Nemáme takýto záznam:", s)

            d_leg = _ms(t)
            t_leg += d_leg
            n_leg += 1
            if d_leg > 50:
                print(f"{tag}   leg #{i} {a['camera']}->{b['camera']}  {d_leg:8.1f} ms  "
                      f"leg={'None' if leg is None else 'ok'}", flush=True)

            if leg is None:
                n_unknown += 1
                segs.append({"from": a, "to": b, "dt_s": round(dt, 1), "distance_m": None,
                             "speed_kmh": None, "min_s": None, "expected_s": None,
                             "slack": None, "impossible": None, "geometry": None,
                             "note": "neznáma kamera alebo chýbajúce súradnice"})
                continue

            impossible = dt < leg.min_s
            n_impossible += int(impossible)

            geometry = None
            if route and not impossible:
                t = time.perf_counter()
                geometry = graph.route_geometry(a["camera"], b["camera"])
                d = _ms(t)
                t_route += d
                n_route += 1
                t_geom = time.perf_counter()
                pts = len(geometry or [])
                t_geom = _ms(t_geom)
                print(f"{tag}   geometry #{i} {a['camera']}->{b['camera']}  {d:8.1f} ms  "
                      f"body={pts}", flush=True)

            segs.append({
                "from": a, "to": b,
                "dt_s": round(dt, 1),
                "distance_m": leg.distance_m,
                "speed_kmh": round(3.6 * leg.distance_m / dt, 1) if dt > 0 else None,
                "min_s": round(leg.min_s, 1),
                "expected_s": round(leg.free_flow_s, 1),
                "slack": round(dt / leg.min_s, 2) if leg.min_s else None,
                "impossible": impossible,
                "geometry": geometry,
            })

        print(f"{tag} loop legs           {_ms(t_loop):8.1f} ms  "
              f"legs={n_leg} (graph.leg {t_leg:.0f} ms)  "
              f"osrm={n_route} ({t_route:.0f} ms)  unknown={n_unknown} impossible={n_impossible}",
              flush=True)

        t = time.perf_counter()
        gstatus = graph.status()
        dist = sum(s["distance_m"] for s in segs if s["distance_m"] is not None)
        payload = {
            "original_id": original_id,
            "source": "qdrant",
            "graph": gstatus,
            "sightings": sites,
            "segments": segs,
            "summary": {
                "sightings": len(sites),
                "cameras": len({s["camera"] for s in sites if s["camera"]}),
                "first": sites[0]["time"],
                "last": sites[-1]["time"],
                "duration_s": round(sites[-1]["ts"] - sites[0]["ts"], 1),
                "distance_m": round(dist, 1),
                "distance_missing": sum(1 for s in segs if s["distance_m"] is None),
                "impossible": sum(1 for s in segs if s["impossible"]),
            },
        }
        print(f"{tag} graph.status+payload {_ms(t):7.1f} ms", flush=True)
        print(f"{tag} TOTAL              {_ms(T0):8.1f} ms", flush=True)
        return payload

    return router
