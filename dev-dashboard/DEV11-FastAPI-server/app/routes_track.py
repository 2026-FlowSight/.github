"""Trasa vozidla: ktoré kamery ho videli a kadiaľ medzi nimi išlo."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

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


def build_router(store: QdrantStore) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["Trasa"])
    graph = CameraGraph.load(load_cameras())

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
        sites = sightings_of(original_id)
        if not sites:
            raise HTTPException(404, f"Vozidlo {original_id} nie je v kolekcii "
                                     f"{settings.collection_reid}.")

        segs = []
        for a, b in zip(sites, sites[1:]):
            dt = b["ts"] - a["ts"]
            leg = graph.leg(a["camera"], b["camera"])
            if leg is None:
                segs.append({"from": a, "to": b, "dt_s": round(dt, 1), "distance_m": None,
                             "speed_kmh": None, "min_s": None, "expected_s": None,
                             "slack": None, "impossible": None, "geometry": None,
                             "note": "neznáma kamera alebo chýbajúce súradnice"})
                continue
            impossible = dt < leg.min_s
            segs.append({
                "from": a, "to": b,
                "dt_s": round(dt, 1),
                "distance_m": leg.distance_m,
                "speed_kmh": round(3.6 * leg.distance_m / dt, 1) if dt > 0 else None,
                "min_s": round(leg.min_s, 1),
                "expected_s": round(leg.free_flow_s, 1),
                "slack": round(dt / leg.min_s, 2) if leg.min_s else None,
                "impossible": impossible,
                # nemožnému prejazdu trasu nekreslíme – vedeli by sme, že klameme
                "geometry": (graph.route_geometry(a["camera"], b["camera"])
                             if route and not impossible else None),
            })

        return {
            "original_id": original_id,
            "source": "qdrant",
            "graph": graph.status(),
            "sightings": sites,
            "segments": segs,
            "summary": {
                "sightings": len(sites),
                "cameras": len({s["camera"] for s in sites if s["camera"]}),
                "first": sites[0]["time"],
                "last": sites[-1]["time"],
                "impossible": sum(1 for s in segs if s["impossible"]),
            },
        }

    return router
