"""Predpočíta vzdialenosti a časy medzi všetkými kamerami cez OSRM /table.

Spusti z priečinka DEV11-FastAPI-server:
    python scripts/build_graph.py
Výsledok: <repo>/data/graph.json (rovnaký priečinok ako frames/, mimo gitu).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings, load_cameras  # noqa: E402

OSRM = "http://127.0.0.1:5000"


def main() -> int:
    cams = [c for c in load_cameras() if c.get("lat") and c.get("lng")]
    if len(cams) < 2:
        print("málo kamier so súradnicami", file=sys.stderr)
        return 1
    coords = ";".join(f"{float(c['lng']):.6f},{float(c['lat']):.6f}" for c in cams)

    try:
        r = httpx.get(f"{OSRM}/table/v1/driving/{coords}",
                      params={"annotations": "duration,distance"}, timeout=180)
        r.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        print(f"OSRM neodpovedá na {OSRM}: {exc}", file=sys.stderr)
        return 1
    tab = r.json()
    if tab.get("code") != "Ok":
        print(f"OSRM vrátil chybu: {tab}", file=sys.stderr)
        return 1

    legs, missing = {}, []
    for i, a in enumerate(cams):
        for j, b in enumerate(cams):
            if i == j:
                continue
            d, dur = tab["distances"][i][j], tab["durations"][i][j]
            if d is None or dur is None:
                missing.append(f"{a['id']}>{b['id']}")
                continue
            legs[f"{a['id']}>{b['id']}"] = {"distance_m": round(d, 1),
                                            "free_flow_s": round(dur, 1)}

    out = Path(get_settings().media_dir) / "graph.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(legs, indent=1, ensure_ascii=False), encoding="utf-8")

    print(f"{len(cams)} kamier, {len(legs)} hrán, {len(missing)} nedostupných -> {out}")
    for m in missing[:10]:
        print(f"  nedostupné: {m}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
