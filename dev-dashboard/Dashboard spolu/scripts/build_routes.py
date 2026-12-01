# scripts/build_routes.py
"""Predpočíta vzdialenosti + geometriu medzi kamerami cez verejné OSRM demo.

    py scripts\build_routes.py matrix     # 1 request, -> data/graph.json
    py scripts\build_routes.py routes     # ~1640 requestov, resumable -> data/routes_cache.json
"""
from __future__ import annotations

import itertools
import json
import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import load_cameras  # noqa: E402

BASE = os.getenv("OSRM_URL", "https://router.project-osrm.org")
DATA = Path(__file__).resolve().parents[1] / "data"
UA = {"User-Agent": "FlowSight-DEV11/1.0 (timak projekt, one-time graph build)"}
SLEEP = float(os.getenv("OSRM_SLEEP", "1.2"))
ONLY = os.getenv("OSRM_PAIRS", "")          # "msp-6>msp-4,msp-4>msp-25" = len tieto

cams = {c["id"]: (round(float(c["lng"]), 6), round(float(c["lat"]), 6))
        for c in load_cameras() if c.get("lat") and c.get("lng")}


def get(client: httpx.Client, path: str, params: dict) -> dict | None:
    delay = 2.0
    for _ in range(6):
        try:
            r = client.get(f"{BASE}{path}", params=params, headers=UA, timeout=30)
        except httpx.HTTPError as exc:
            print(f"  sieť: {exc}", file=sys.stderr)
            time.sleep(delay); delay = min(delay * 2, 60); continue
        if r.status_code == 200:
            return r.json()
        if r.status_code in (429, 502, 503, 504):
            print(f"  {r.status_code}, spím {delay:.0f}s", file=sys.stderr)
            time.sleep(delay); delay = min(delay * 2, 60); continue
        print(f"  HTTP {r.status_code}: {r.text[:160]}", file=sys.stderr)
        return None
    print("  vzdávam sa po 6 pokusoch", file=sys.stderr)
    return None


def build_matrix() -> int:
    ids = list(cams)
    coords = ";".join(f"{cams[i][0]},{cams[i][1]}" for i in ids)
    with httpx.Client() as c:
        tab = get(c, f"/table/v1/driving/{coords}",
                  {"annotations": "duration,distance"})
    if not tab or tab.get("code") != "Ok":
        print(f"table zlyhalo: {tab}", file=sys.stderr)
        return 1

    legs, missing = {}, 0
    for i, a in enumerate(ids):
        for j, b in enumerate(ids):
            if i == j:
                continue
            d, dur = tab["distances"][i][j], tab["durations"][i][j]
            if d is None or dur is None:
                missing += 1
                continue
            legs[f"{a}>{b}"] = {"distance_m": round(d, 1), "free_flow_s": round(dur, 1)}

    out = DATA / "graph.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(legs, separators=(",", ":")), "utf-8")
    print(f"{len(ids)} kamier, {len(legs)} hrán, {missing} nedostupných -> {out}")
    return 0


def build_routes() -> int:
    out = DATA / "routes_cache.json"
    pairs: dict[str, list] = {}
    if out.exists():
        pairs = json.loads(out.read_text("utf-8")).get("pairs", {})
        print(f"resume: {len(pairs)} párov už v cache")

    wanted = ([p for p in ONLY.split(",") if p] if ONLY
              else [f"{a}>{b}" for a, b in itertools.permutations(cams, 2)])
    todo = [p for p in wanted if p not in pairs]
    print(f"na stiahnutie: {len(todo)} (odhad {len(todo) * (SLEEP + 0.3) / 60:.0f} min)")

    t0 = time.perf_counter()
    with httpx.Client() as c:
        for n, key in enumerate(todo, 1):
            a, b = key.split(">")
            j = get(c, f"/route/v1/driving/{cams[a][0]},{cams[a][1]};{cams[b][0]},{cams[b][1]}",
                    {"geometries": "geojson", "overview": "simplified", "steps": "false"})
            if j and j.get("code") == "Ok":
                rt = j["routes"][0]
                pairs[key] = {"distance_m": round(rt["distance"], 1),
                              "duration_s": round(rt["duration"], 1),
                              "geometry": rt["geometry"]["coordinates"]}
            else:
                pairs[key] = None                      # zapamätaj si, že nešlo
            if n % 25 == 0 or n == len(todo):
                tmp = out.with_suffix(".tmp")
                tmp.write_text(json.dumps({"osrm": BASE, "pairs": pairs},
                                          separators=(",", ":")), "utf-8")
                tmp.replace(out)
                eta = (time.perf_counter() - t0) / n * (len(todo) - n) / 60
                print(f"  {n}/{len(todo)}  hotovo za {eta:.0f} min")
            time.sleep(SLEEP)
    print(f"{len(pairs)} párov -> {out}")
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "matrix"
    raise SystemExit(build_matrix() if mode == "matrix" else build_routes())
