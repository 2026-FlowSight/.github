"""Naplní lokálnu Qdrant databázu ukážkovými prejazdmi, aby sa API dalo vyskúšať bez GPU a bez videa.

Zábery sú skutočné (data/frames – autá z RoundaboutHD, ktoré našla naša YOLO pipeline),
ale kamery a časy prejazdov sú vymyslené: ~1 200 prejazdov za deň, posledných 48 hodín,
rozložené podľa dennej doby (ranná a popoludňajšia špička).

Jeden bod = jeden pohľad na auto (1 až 3 na prejazd, slot 0..2), presne ako reálna pipeline.
Najlepší pohľad každého auta má is_best=True – z toho dashboard skladá galériu, takže
druhá kolekcia vehicles_dashboard už neexistuje. Vektory počíta placeholder embedder
(app/embedder.py), rovnaký ako pri vyhľadávaní cez API.

    python scripts/seed_qdrant.py            # vytvorí ./qdrant_data (prepíše existujúce dáta)
    python scripts/seed_qdrant.py --per-day 600
    python scripts/seed_qdrant.py --url http://localhost:6333   # Qdrant v Dockeri
"""
from __future__ import annotations

import argparse
import random
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image
from qdrant_client import QdrantClient, models

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import mock  # noqa: E402
from app.config import get_settings, load_cameras  # noqa: E402
from app.embedder import embedder  # noqa: E402

INDEXES = (("ts", "float"), ("camera", "keyword"), ("original_id", "keyword"),
           ("sighting_id", "keyword"), ("slot", "keyword"),
           ("quality_score", "float"), ("is_best", "bool"))


def best_of(views: list[dict]) -> dict:
    """Pravidlo z karty: max quality_score, pri zhode novší ts, pri zhode nižší slot."""
    return max(views, key=lambda p: (p["quality_score"], p["ts"], -int(p["slot"])))


def main() -> None:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=s.qdrant_url, help="Qdrant server (inak lokálny súbor z settings.yaml)")
    ap.add_argument("--path", default=str(s.qdrant_path) if s.qdrant_path else None)
    ap.add_argument("--per-day", type=int, default=1200, help="Približný počet prejazdov za deň")
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--end", help="Koniec dát (ISO čas), predvolene teraz. Napr. 2026-11-18T14:30")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    np_rng = np.random.default_rng(args.seed)

    frames = sorted((s.media_dir / "frames").glob("*.jpg"))
    if not frames:
        sys.exit(f"V {s.media_dir / 'frames'} nie sú žiadne zábery.")
    crops_dir = s.media_dir / "crops"
    print(f"Počítam vektory pre {len(frames)} áut ({embedder.name})...")
    vehicles = []
    for f in frames:
        vid = f.stem
        crop = crops_dir / f"{vid}.jpg"
        vehicles.append({
            "id": vid,
            "frame": f"frames/{f.name}",
            "crop": f"crops/{crop.name}" if crop.exists() else f"frames/{f.name}",
            "vec": embedder.embed_image(Image.open(f)),
            "weight": rng.choice([1, 1, 1, 2, 3, 6]),   # rezidenti jazdia častejšie
        })
    weights = [v["weight"] for v in vehicles]

    cams = [c for c in load_cameras() if mock.camera_status(c["id"])[0] != "offline"]
    if not cams:
        sys.exit("Všetky kamery sú offline – nie je kam ukladať prejazdy.")
    cam_weights = [3.0 if c.get("site") == "ulica" else 0.6 for c in cams]

    now = datetime.fromisoformat(args.end) if args.end else datetime.now(s.timezone)
    now = (now if now.tzinfo else now.replace(tzinfo=s.timezone)).replace(microsecond=0)
    start = now - timedelta(hours=args.hours)
    hours = [start + timedelta(hours=i) for i in range(args.hours + 1)]
    mean_curve = np.mean([mock.traffic_curve(h + 0.5) for h in range(24)])
    sightings = []
    for h in hours:
        n = np_rng.poisson(args.per_day / 24 * mock.traffic_curve(h.hour + 0.5) / mean_curve)
        for _ in range(n):
            t = h + timedelta(seconds=rng.randrange(3600))
            if t > now:
                continue
            sightings.append((t, rng.choices(vehicles, weights=weights)[0],
                              rng.choices(cams, weights=cam_weights)[0]))
    sightings.sort(key=lambda x: x[0])

    # --- body: jeden pohľad = jeden bod ---
    views: list[dict] = []
    per_vehicle: dict[str, list[dict]] = {}
    for t, v, cam in sightings:
        sighting_id = str(uuid.uuid4())
        n_views = rng.choices((1, 2, 3), weights=(2, 3, 2))[0]   # max 4 uhly podľa DEV01
        for slot in (str(i) for i in range(n_views)):
            vec = v["vec"] + np_rng.normal(0, 0.015, size=v["vec"].shape)   # iný uhol = iný vektor
            vec = (vec / np.linalg.norm(vec)).astype(np.float32)
            payload = {
                "schema": 2,
                "original_id": v["id"],
                "sighting_id": sighting_id,
                "camera": cam["id"],
                "slot": slot,
                "ts": t.timestamp(),
                "timestamp": t.isoformat(),
                "frame_path": v["frame"],
                "crop_path": v["crop"],
                "dash_path": None,          # API spadne na frame_path
                "area": cam.get("area"),
                "quality_score": round(rng.uniform(0.35, 0.95), 3),
                "embed_model": embedder.name,
                "is_best": False,
            }
            views.append({"id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{v['id']}|{sighting_id}|{slot}")),
                          "vector": vec.tolist(), "payload": payload})
            per_vehicle.setdefault(v["id"], []).append(payload)
    for pls in per_vehicle.values():
        best_of(pls)["is_best"] = True

    # --- kolekcia ---
    client = QdrantClient(url=args.url) if args.url else QdrantClient(path=args.path)
    name = s.collection_reid
    if client.collection_exists(name):
        client.delete_collection(name)
    client.create_collection(name, vectors_config=models.VectorParams(size=s.vector_size,
                                                                     distance=models.Distance.COSINE))
    for field, schema in INDEXES:
        client.create_payload_index(name, field, schema, wait=True)
    if client.collection_exists(s.collection_dashboard):
        client.delete_collection(s.collection_dashboard)
        print(f"Zmazaná stará kolekcia {s.collection_dashboard} – nový model má len {name}.")

    points = [models.PointStruct(id=v["id"], vector=v["vector"], payload=v["payload"]) for v in views]
    for i in range(0, len(points), 512):
        client.upsert(name, points[i:i + 512])

    # --- kontrola invariantu: práve jeden is_best na auto ---
    flt = models.Filter(must=[models.FieldCondition(key="is_best", match=models.MatchValue(value=True))])
    total = client.count(name, exact=True).count
    best = client.count(name, exact=True, count_filter=flt).count
    client.close()
    if best != len(per_vehicle):
        sys.exit(f"CHYBA: {best} bodov s is_best, očakávaných {len(per_vehicle)} (počet áut).")
    if total != len(points):
        sys.exit(f"CHYBA: v kolekcii {total} bodov, zapísaných {len(points)}.")

    today = sum(1 for t, _, _ in sightings if t.date() == now.date())
    print(f"Hotovo → {args.url or args.path}\n"
          f"  {name}: {total} pohľadov z {len(sightings)} prejazdov ({today} prejazdov dnes)\n"
          f"  áut: {len(per_vehicle)} (každé práve 1× is_best), priemer {total / len(per_vehicle):.1f} pohľadu/auto\n"
          f"  kamery: {len(cams)} (offline kamery bez dát)\n"
          f"Dáta končia {now:%d.%m. %H:%M} – pred prezentáciou spusti skript znova, nech je „dnes“ aktuálne.")


if __name__ == "__main__":
    main()
