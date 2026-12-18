"""Naplní Postgres (pravdu) ukážkovými prejazdmi a pohľadmi; Qdrant sa potom stavia z nich (outbox).

Jeden prejazd = 1 až 3 pohľady (slot 0..2), tak ako reálna pipeline. Vektory sa tu neukladajú,
tie vzniknú až pri prenose do Qdrantu (Qdrant = odvodený index z PG + cropov).

    python scripts/seed_pg.py --reset
"""
from __future__ import annotations

import argparse
import random
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
import subprocess
import os

import numpy as np
from PIL import Image
import psycopg
from psycopg.types.json import Jsonb
from psycopg.conninfo import conninfo_to_dict, make_conninfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import mock  # noqa: E402
from app.config import get_settings, load_cameras  # noqa: E402
from app.embedder import embedder  # noqa: E402

NS = uuid.NAMESPACE_DNS

def ensure_db(dsn: str) -> None:
    """Vytvorí chýbajúcu databázu aj schému; existujúce nechá tak."""
    p = conninfo_to_dict(dsn)
    db = p.get("dbname") or "postgres"
    try:
        psycopg.connect(dsn).close()
    except psycopg.OperationalError as e:
        if e.sqlstate != "3D000":          # invalid_catalog_name = databáza neexistuje
            sys.exit(f"Postgres nedostupný ({e}).\nSkontroluj FLOWSIGHT_PG_DSN a či server beží.")
        with psycopg.connect(make_conninfo(**{**p, "dbname": "postgres"}), autocommit=True) as c:
            c.execute(f'create database "{db}"')
        print(f"Vytvorená databáza {db}")
    with psycopg.connect(dsn, autocommit=True) as c:
        if c.execute("select to_regclass('public.vehicle')").fetchone()[0] is None:
            c.execute((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"))
            print("Schéma vytvorená zo scripts/schema.sql")

def estimate_color(img: Image.Image) -> str:
    """Hrubý odhad dominantnej farby karosérie (stred záberu). Náhrada za DEV04."""
    w, h = img.size
    r, g, b = img.crop((w * .25, h * .25, w * .75, h * .75)).resize((1, 1), Image.BOX).getpixel((0, 0))[:3]
    refs = {"biela": (235, 235, 235), "sivá": (130, 130, 130), "čierna": (35, 35, 35),
            "červená": (180, 40, 40), "modrá": (40, 80, 160), "zelená": (50, 120, 70),
            "žltá": (220, 190, 60), "hnedá": (110, 80, 50)}
    return min(refs, key=lambda k: sum((c - refs[k][i]) ** 2 for i, c in enumerate((r, g, b))))

def main() -> None:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=s.pg_dsn)
    ap.add_argument("--per-day", type=int, default=1200)
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--end")
    ap.add_argument("--reset", action="store_true", help="Vyprázdni tabuľky pred naplnením")
    ap.add_argument("--no-sync", action="store_true", help="Nespúšťať sync_qdrant.py po naplnení")
    args = ap.parse_args()
    if not args.no_sync:
        subprocess.run([sys.executable, str(Path(__file__).with_name("sync_qdrant.py"))],
                        check=True, env={**os.environ, "FLOWSIGHT_PG_DSN": args.dsn})

    if not args.dsn:
        sys.exit("Chýba DSN – nastav postgres.dsn v config/settings.yaml alebo FLOWSIGHT_PG_DSN.")
    rng = random.Random(args.seed)
    np_rng = np.random.default_rng(args.seed)
    counters: dict[str, int] = {}

    frames = sorted((s.media_dir / "frames").glob("*.jpg"))
    if not frames:
        sys.exit(f"V {s.media_dir / 'frames'} nie sú žiadne zábery.")
    crops = s.media_dir / "crops"
    vehicles = [{"id": str(uuid.uuid5(NS, f.stem)), "label": f.stem,
                     "frame": f"frames/{f.name}",
                     "crop": f"crops/{f.stem}.jpg" if (crops / f"{f.stem}.jpg").exists() else f"frames/{f.name}",
                     "color": estimate_color(Image.open(f)),
                     "weight": rng.choice([1, 1, 1, 2, 3, 6])} for f in frames]
    weights = [v["weight"] for v in vehicles]

    cams = [c for c in load_cameras() if mock.camera_status(c["id"])[0] != "offline"]
    cam_weights = [3.0 if c.get("site") == "ulica" else 0.6 for c in cams]

    now = datetime.fromisoformat(args.end) if args.end else datetime.now(s.timezone)
    now = (now if now.tzinfo else now.replace(tzinfo=s.timezone)).replace(microsecond=0)
    start = now - timedelta(hours=args.hours)
    mean_curve = np.mean([mock.traffic_curve(h + 0.5) for h in range(24)])

    run_id = str(uuid.uuid4())
    tracklets, sightings, views = [], [], []
    first_seen: dict[str, datetime] = {}
    last_seen: dict[str, datetime] = {}

    for i in range(args.hours + 1):
        h = start + timedelta(hours=i)
        n = np_rng.poisson(args.per_day / 24 * mock.traffic_curve(h.hour + 0.5) / mean_curve)
        for _ in range(n):
            t = h + timedelta(seconds=rng.randrange(3600))
            if t > now:
                continue
            v = rng.choices(vehicles, weights=weights)[0]
            cam = rng.choices(cams, weights=cam_weights)[0]
            counters[cam["id"]] = counters.get(cam["id"], 0) + 1
            tracklet_id, sighting_id = str(uuid.uuid4()), str(uuid.uuid4())
            tracklets.append((tracklet_id, cam["id"], counters[cam["id"]], t,
                                t + timedelta(seconds=8), run_id, v["id"]))
            sightings.append((sighting_id, v["id"], tracklet_id, cam["id"], t,
                                t + timedelta(seconds=8), run_id, round(rng.uniform(0.55, 0.95), 3)))
            for slot in (str(x) for x in range(rng.choices((1, 2, 3), weights=(2, 3, 2))[0])):
                views.append((str(uuid.uuid5(NS, f"{sighting_id}|{slot}")), sighting_id, v["id"],
                                cam["id"], slot, t, v["frame"], v["crop"],
                                round(rng.uniform(0.35, 0.95), 3), embedder.name, s.vector_size))
            first_seen[v["id"]] = min(first_seen.get(v["id"], t), t)
            last_seen[v["id"]] = max(last_seen.get(v["id"], t), t)

    with psycopg.connect(args.dsn) as conn, conn.cursor() as cur:
        if args.reset:
            cur.execute("truncate vehicle_view, vehicle_sighting, tracklet, vehicle, cluster_run cascade")
        cur.execute("""insert into cluster_run (id, finished_at, win_start, win_end, params)
                       values (%s, %s, %s, %s, %s)""",
                    (run_id, now, start, now, Jsonb({"seed_pg": True, "per_day": args.per_day})))
        cur.executemany("insert into vehicle (id, color, first_seen, last_seen) values (%s, %s, %s, %s) "
                                "on conflict (id) do nothing",
                                [(v["id"], v["color"], first_seen.get(v["id"]), last_seen.get(v["id"]))
                                 for v in vehicles if v["id"] in first_seen])
        cur.executemany("insert into tracklet (id, camera, track_id, t_in, t_out, cluster_run_id, vehicle_id) "
                        "values (%s, %s, %s, %s, %s, %s, %s)", tracklets)
        cur.executemany("""insert into vehicle_sighting
                           (id, vehicle_id, tracklet_id, camera, t_in, t_out, cluster_run_id, score, evidence)
                           values (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        [(*r, Jsonb({"score": r[7]})) for r in sightings])
        cur.executemany("""insert into vehicle_view
                           (id, sighting_id, vehicle_id, camera, slot, ts, frame_path, crop_path,
                            dash_path, quality_score, embed_model, embed_dim)
                           values (%s, %s, %s, %s, %s, %s, %s, %s, NULL, %s, %s, %s)""", views)

        cur.execute("select refresh_best_views()")
        cur.execute("select count(*) from vehicle_view")
        n_views = cur.fetchone()[0]
        cur.execute("select count(*) from vehicle where best_view_id is null")
        n_no_best = cur.fetchone()[0]
        conn.commit()

    if n_no_best:
        sys.exit(f"CHYBA: {n_no_best} áut bez best_view_id.")
    print(f"Postgres naplnený → {len(sightings)} prejazdov, {n_views} pohľadov, "
          f"{len(vehicles)} áut (každé má best_view_id)\nQdrant zatiaľ prázdny: spusti scripts/sync_qdrant.py")


if __name__ == "__main__":
    main()
