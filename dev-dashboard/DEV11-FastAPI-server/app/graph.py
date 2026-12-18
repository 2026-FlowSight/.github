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
    def __init__(self, cameras: list[dict], legs: dict[str, Leg] | None = None,
                 path: Path | None = None):
        self.cams = {c["id"]: c for c in cameras}
        self.legs = legs or {}
        self.path = path
        self.without_coords = [c["id"] for c in cameras if not c.get("lat") or not c.get("lng")]

    @classmethod
    def load(cls, cameras: list[dict], path: Path | str | None = None) -> "CameraGraph":
        p = Path(path) if path else Path(get_settings().media_dir) / "graph.json"
        raw = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        legs = {k: Leg(float(v["distance_m"]), float(v["free_flow_s"])) for k, v in raw.items()}
        if not legs:
            log.warning("graph.json chýba (%s) – používam fallback vzdušná čiara ×%.2f",
                        p, FALLBACK_DETOUR)
        return cls(cameras, legs, p)

    def status(self) -> dict:
        return {
            "legs_total": len(self.legs),
            "cameras": len(self.cams),
            "cameras_without_coords": self.without_coords,
            "file": str(self.path) if self.path else None,
            "v_max_kmh": V_MAX_KMH,
            "t_maneuver_s": T_MANEUVER_S,
            "osrm": OSRM_URL,
        }

    def leg(self, a: str | None, b: str | None) -> Leg | None:
        if not a or not b or a not in self.cams or b not in self.cams:
            return None
        hit = self.legs.get(f"{a}>{b}")
        if hit is not None:
            return hit
        ca, cb = self.cams[a], self.cams[b]
        d = FALLBACK_DETOUR * haversine_m(ca["lat"], ca["lng"], cb["lat"], cb["lng"])
        return Leg(d, d / (FALLBACK_KMH / 3.6))

    @lru_cache(maxsize=4096)
    def route_geometry(self, a: str, b: str) -> list[list[float]] | None:
        """Polyline [lat, lon] pre Leaflet. None, keď OSRM neodpovie."""
        if a not in self.cams or b not in self.cams:
            return None
        ca, cb = self.cams[a], self.cams[b]
        url = f"{OSRM_URL}/route/v1/driving/{ca['lng']},{ca['lat']};{cb['lng']},{cb['lat']}"
        try:
            r = httpx.get(url, params={"overview": "full", "geometries": "geojson"}, timeout=5.0)
            r.raise_for_status()
            coords = r.json()["routes"][0]["geometry"]["coordinates"]
            return [[c[1], c[0]] for c in coords]      # GeoJSON je [lon, lat]
        except Exception as exc:  # noqa: BLE001
            log.info("OSRM route %s>%s zlyhalo: %s", a, b, exc)
            return None
