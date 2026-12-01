"""Road graph nad kamerami mesta.

Jediná externá závislosť: OSRM bežiaci lokálne (docker run -p 5000:5000 osrm/osrm-backend).
Nič sa nepočíta pri každom requeste, čo sa dá predpočítať (scripts/build_graph.py).
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import httpx

from .config import get_settings

log = logging.getLogger("flowsight.graph")

OSRM_URL = "http://127.0.0.1:5000"
V_MAX_KMH = 110.0        # fyzický limit s rezervou, nie bežná rýchlosť
T_MANEUVER_S = 6.0       # rozbeh z miesta / prejazd križovatkou
FALLBACK_DETOUR = 1.35   # koľkokrát je cesta dlhšia než vzdušná čiara
FALLBACK_KMH = 50.0


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


@dataclass(frozen=True)
class Leg:
    distance_m: float
    free_flow_s: float

    @property
    def min_s(self) -> float:
        """Dolná hranica času. Pod ňou je prejazd fyzicky nemožný."""
        return self.distance_m / (V_MAX_KMH / 3.6) + T_MANEUVER_S

    def window_s(self, k: float = 3.0) -> tuple[float, float]:
        """Okno kandidátov; neskôr sa nahradí naučeným rozdelením."""
        lo = self.min_s
        return lo, max(self.free_flow_s * k, lo + 60.0)


class CameraGraph:
    def __init__(self, cameras, legs=None, routes=None, path=None):
        self.cams = {c["id"]: c for c in cameras}
        self.legs = legs or {}
        self.routes = routes or {}          # "a>b" -> [[lat, lon], ...]
        self.path = path
        self.without_coords = [c["id"] for c in cameras if not c.get("lat") or not c.get("lng")]

    @classmethod
    def load(cls, cameras, path=None):
        base = Path(__file__).resolve().parent.parent
        gp = Path(path) if path else base / "data" / "graph.json"
        rp = base / "data" / "routes_cache.json"

        raw = json.loads(gp.read_text(encoding="utf-8")) if gp.exists() else {}
        legs = {k: Leg(float(v["distance_m"]), float(v["free_flow_s"])) for k, v in raw.items()}
        if not legs:
            log.warning("graph.json chýba (%s) – fallback vzdušná čiara ×%.2f", gp, FALLBACK_DETOUR)

        routes = {}
        if rp.exists():
            pairs = json.loads(rp.read_text(encoding="utf-8")).get("pairs", {})
            routes = {k: [[c[1], c[0]] for c in v["geometry"]]   # GeoJSON [lon,lat] -> Leaflet
                      for k, v in pairs.items() if v and v.get("geometry")}
            log.warning("routes_cache: %d geometrií z %d párov", len(routes), len(pairs))
        else:
            log.warning("routes_cache.json chýba (%s) – segmenty budú priamky", rp)

        return cls(cameras, legs, routes, gp)

    def route_geometry(self, a: str, b: str):
        if not a or not b or a == b:
            return None
        return self.routes.get(f"{a}>{b}")      # miss = None, žiadny HTTP

    def status(self) -> dict:
        return {
            "source": "cache" if self.legs else "fallback",
            "legs_total": len(self.legs),
            "routes_total": len(self.routes),
            "cameras": len(self.cams),
            "cameras_without_coords": self.without_coords,
            "file": str(self.path) if self.path else None,
            "v_max_kmh": V_MAX_KMH,
            "t_maneuver_s": T_MANEUVER_S,
        }
