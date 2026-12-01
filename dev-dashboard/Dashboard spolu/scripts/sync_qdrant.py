"""Prenesie pohľady z Postgresu do Qdrantu (outbox) a označí ich qdrant_synced_at.

Vektor sa počíta z crop_path – Postgres embeddingy neuchováva, Qdrant je odvodený index.
Opakované spustenie je bezpečné: id bodu je uuid5 z PG, upsert prepíše ten istý bod.
Pri zlyhaní zostáva qdrant_synced_at NULL, takže ďalší beh to doberie.

    python scripts/sync_qdrant.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg
from PIL import Image
from psycopg.rows import dict_row
from qdrant_client import QdrantClient, models

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings, load_cameras  # noqa: E402
from app.embedder import embedder  # noqa: E402

INDEXES = (("ts", "float"), ("camera", "keyword"), ("original_id", "keyword"),
           ("sighting_id", "keyword"), ("slot", "keyword"), ("color", "keyword"),
           ("body_type", "keyword"), ("quality_score", "float"), ("is_best", "bool"))

SQL = """
select vw.id, vw.sighting_id, vw.vehicle_id::text as vehicle_id, vw.camera, vw.slot, vw.ts,
       vw.frame_path, vw.crop_path, vw.dash_path, vw.quality_score, vw.embed_model,
       v.color, v.vclass, (v.best_view_id = vw.id) as is_best
from vehicle_view vw join vehicle v on v.id = vw.vehicle_id
where vw.qdrant_synced_at is null
order by vw.ts
limit %s for update of vw skip locked
"""


def ensure_collection(q: QdrantClient, name: str, dim: int) -> None:
    if not q.collection_exists(name):
        q.create_collection(name, vectors_config=models.VectorParams(size=dim,
                                                                   distance=models.Distance.COSINE))
    for field, schema in INDEXES:
        q.create_payload_index(name, field, schema, wait=True)


def to_point(s, r: dict, area: dict) -> models.PointStruct:
    path = s.media_dir / r["crop_path"]
    if not path.exists():
        sys.exit(f"Chýba crop {path} – bez neho sa vektor nedá vypočítať (pohľad {r['id']}).")
    return models.PointStruct(
        id=str(r["id"]),
        vector=embedder.embed_image(Image.open(path)).tolist(),
        payload={
            "schema": 2,
            "original_id": r["vehicle_id"],
            "sighting_id": str(r["sighting_id"]),
            "camera": r["camera"],
            "slot": r["slot"],
            "ts": r["ts"].timestamp(),
            "timestamp": r["ts"].isoformat(),
            "frame_path": r["frame_path"],
            "crop_path": r["crop_path"],
            "dash_path": r["dash_path"],
            "quality_score": r["quality_score"],
            "embed_model": r["embed_model"],
            "color": r["color"],
            "body_type": r["vclass"],
            "is_best": r["is_best"],
            "area": area.get(r["camera"]),
        },
    )


def main(batch: int = 256) -> None:
    s = get_settings()
    if not s.pg_dsn:
        sys.exit("Chýba postgres.dsn v config/settings.yaml alebo FLOWSIGHT_PG_DSN.")
    q = QdrantClient(url=s.qdrant_url) if s.qdrant_url else QdrantClient(path=str(s.qdrant_path))
    name = s.collection_reid
    ensure_collection(q, name, s.vector_size)
    area = {c["id"]: c.get("area") for c in load_cameras()}

    total = 0
    with psycopg.connect(s.pg_dsn, row_factory=dict_row) as conn:
        while True:
            with conn.cursor() as cur:
                rows = cur.execute(SQL, (batch,)).fetchall()
            if not rows:
                break
            points = [to_point(s, r, area) for r in rows]
            q.upsert(name, points=points, wait=True)
            with conn.cursor() as cur:
                cur.execute("update vehicle_view set qdrant_synced_at = now() where id = any(%s)",
                            ([r["id"] for r in rows],))
            conn.commit()
            total += len(points)
            print(f"  {total} pohľadov…")
        with conn.cursor() as cur:
            left = cur.execute("select count(*) from vehicle_view where qdrant_synced_at is null").fetchone()
    q.close()
    print(f"Hotovo: {total} pohľadov v {name}." + (" Nič nové – všetko už bolo synchronizované." if not total else ""))
    if left and left["count"]:
        sys.exit(f"CHYBA: {left['count']} pohľadov zostalo nesynchronizovaných.")


if __name__ == "__main__":
    main()
