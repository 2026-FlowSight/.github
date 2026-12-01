"""Prístup ku Qdrantu: pripojenie, vyhľadávanie, dáta pre štatistiky.

Formát bodov je rovnaký ako v pipeline rd-research/02-multi-view-reid (Ján):
  vehicles_reid      – jeden bod = jeden pohľad na auto
                       payload: original_id, slot, frame_path, reid_crop_path, timestamp, camera, area
  vehicles_dashboard – jeden bod = jedno auto s najlepším záberom (best_frame_path, views)
Navyše API vie využiť `ts` (unix čas). Ak chýba, dopočíta sa z `timestamp`
(ISO dátum a čas, alebo iba „HH:MM:SS“ ako v pipeline – vtedy sa berie dnešný deň).
"""
from __future__ import annotations

import logging
from qdrant_client.http.models.models import FieldCondition
import threading
from dataclasses import dataclass
from datetime import datetime, time as dtime

import numpy as np
from qdrant_client import QdrantClient, models
import psycopg
from psycopg.rows import dict_row
from .config import Settings

log = logging.getLogger("flowsight.store")
BEST = models.FieldCondition(key="is_best", match=models.MatchValue(value=True))

class StoreUnavailable(RuntimeError):
    pass


@dataclass
class Sighting:
    ts: float
    camera: str | None
    original_id: str | None


def point_ts(payload: dict, tz) -> float | None:
    if isinstance(payload.get("ts"), (int, float)):
        return float(payload["ts"])
    raw = payload.get("timestamp")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        try:
            t = dtime.fromisoformat(raw)
        except ValueError:
            return None
        dt = datetime.combine(datetime.now(tz).date(), t)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.timestamp()


class QdrantStore:
    def __init__(self, settings: Settings):
        self.s = settings
        self._client: QdrantClient | None = None
        self._error: str | None = None
        self._lock = threading.Lock()


    def ensure_collection(self, c, name):
        if not c.collection_exists(name):
            c.create_collection(name, vectors_config=models.VectorParams(
                size=512, distance=models.Distance.COSINE, on_disk=True))
        for field, schema in (("original_id", "keyword"), ("sighting_id", "keyword"),
                              ("camera", "keyword"), ("slot", "keyword"),
                              ("ts", "float"), ("quality_score", "float"), ("is_best", "bool")):
            c.create_payload_index(name, field, schema, wait=True)


    # ---------- pripojenie ----------
    @property
    def target(self) -> str:
        return self.s.qdrant_url or f"lokálny súbor {self.s.qdrant_path}"

    def client(self) -> QdrantClient:
        with self._lock:
            if self._client is not None:
                return self._client
            try:
                if self.s.qdrant_url:
                    c = QdrantClient(url=self.s.qdrant_url, timeout=5)
                elif self.s.qdrant_path and self.s.qdrant_path.exists():
                    c = QdrantClient(path=str(self.s.qdrant_path))
                else:
                    raise StoreUnavailable(
                        f"Qdrant databáza neexistuje ({self.s.qdrant_path}). Spusti `python scripts/seed_qdrant.py` "
                        "alebo nastav qdrant.url v config/settings.yaml.")
                c.get_collections()  # overí spojenie
            except StoreUnavailable as exc:
                self._error = str(exc)
                raise
            except Exception as exc:  # noqa: BLE001
                self._error = f"Qdrant ({self.target}) nie je dostupný: {exc}"
                raise StoreUnavailable(self._error) from exc
            self._client, self._error = c, None
            return c

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                self._client.close()
                self._client = None

    def status(self) -> dict:
        try:
            c = self.client()
        except StoreUnavailable as exc:
            return {"ok": False, "target": self.target, "error": str(exc), "collections": {}}
        cols = {}
        for name in (self.s.collection_reid, self.s.collection_dashboard):
            cols[name] = c.count(name, exact=True).count if c.collection_exists(name) else None
        return {"ok": True, "target": self.target, "error": None, "collections": cols}

    def available(self) -> bool:
        try:
            c = self.client()
            return c.collection_exists(self.s.collection_reid)
        except StoreUnavailable:
            return False


    def sync_pending(self, c, dsn, batch=256):
        with psycopg.connect(dsn) as conn:
            rows = conn.execute("""
                select vw.id, vw.sighting_id, vw.vehicle_id, vw.camera, vw.slot, vw.ts,
                       vw.frame_path, vw.crop_path, vw.dash_path, vw.quality_score, vw.embed_model,
                       (v.best_view_id = vw.id) as is_best
                from vehicle_view vw join vehicle v on v.id = vw.vehicle_id
                where vw.qdrant_synced_at is null order by vw.ts
                limit %s for update skip locked""", (batch,)).fetchall()
            if not rows:
                return 0
            c.upsert("vehicles_reid", points=[
                models.PointStruct(id=str(r.id), vector=embed(load_crop(r.crop_path)).tolist(),
                                   payload={"schema": 2, "original_id": str(r.vehicle_id),
                                            "sighting_id": str(r.sighting_id), "camera": r.camera,
                                            "slot": r.slot, "ts": r.ts.timestamp(),
                                            "timestamp": r.ts.isoformat(), "frame_path": r.frame_path,
                                            "crop_path": r.crop_path, "dash_path": r.dash_path,
                                            "quality_score": r.quality_score, "embed_model": r.embed_model,
                                            "is_best": r.is_best})
                for r in rows], wait=True)
            conn.execute("update vehicle_view set qdrant_synced_at = now() where id = any(%s)",
                         ([r.id for r in rows],))
            return len(rows)

    # ---------- vyhľadávanie ----------
    def search(self, vector: np.ndarray, top_k: int, cameras: list[str] | None, since: float | None,
               exclude_vehicle: str | None = None) -> list[models.ScoredPoint]:
        c = self.client()
        must: list = []
        if cameras:
            must.append(models.FieldCondition(key="camera", match=models.MatchAny(any=cameras)))
        if since is not None:
            must.append(models.FieldCondition(key="ts", range=models.Range(gte=since)))
        must_not = [models.FieldCondition(key="original_id", match=models.MatchValue(value=exclude_vehicle))] if exclude_vehicle else []
        flt = models.Filter(must=must or None, must_not=must_not or None) if (must or must_not) else None
        # Jedno auto má v kolekcii veľa pohľadov/prejazdov – zoskupíme podľa original_id a z každého auta
        # vrátime iba najpodobnejší pohľad, aby Top-3 boli 3 rôzne autá.
        res = c.query_points_groups(self.s.collection_reid, query=vector.tolist(), group_by="original_id",
                                    limit=top_k, group_size=1, query_filter=flt, with_payload=True)
        return [g.hits[0] for g in res.groups if g.hits]

    def _id_filter(self, original_id: str, *extra) -> models.Filter:
        return models.Filter(must=[models.FieldCondition(key="original_id",
                              match=models.MatchValue(value=original_id)), *extra])

    def vector_of_vehicle(self, original_id: str) -> tuple[np.ndarray, dict]:
        pts, _ = self.client().scroll(self.s.collection_reid, limit=1, with_vectors=True,
                                      with_payload=True, scroll_filter=self._id_filter(original_id, BEST))
        if not pts:
            raise LookupError(f"{original_id} nemá is_best bod – pokazený invariant alebo chýbajúci backfill")
        return np.asarray(pts[0].vector, dtype=np.float32), pts[0].payload

    def views(self, original_id: str) -> list:
        c, out, off = self.client(), [], None
        while True:
            batch, off = c.scroll(self.s.collection_reid, limit=256, offset=off, with_payload=True,
                                  with_vectors=False, scroll_filter=self._id_filter(original_id))
            out += batch
            if off is None:
                return sorted(out, key=lambda p: p.payload.get("ts") or 0.0)

    # ---------- štatistiky ----------
    def sightings(self, since: float) -> list[Sighting]:
        """Všetky prejazdy od `since`. Pri veľkej DB by sa to nahradilo `count` dotazmi s indexom na ts."""
        c = self.client()
        out: list[Sighting] = []
        offset = None
        flt = models.Filter(should=[
            models.FieldCondition(key="ts", range=models.Range(gte=since)),
            # body z pôvodnej pipeline nemajú ts – tie berieme všetky a filtrujeme v Pythone
            models.IsEmptyCondition(is_empty=models.PayloadField(key="ts")),
        ])
        while True:
            pts, offset = c.scroll(self.s.collection_reid, limit=1000, offset=offset, scroll_filter=flt,
                                   with_payload=["ts", "timestamp", "camera", "original_id"], with_vectors=False)
            for p in pts:
                ts = point_ts(p.payload, self.s.timezone)
                if ts is not None and ts >= since:
                    out.append(Sighting(ts, p.payload.get("camera"), p.payload.get("original_id")))
            if offset is None:
                break
        return out

    def recent(self, limit: int, cameras: list[str] | None = None, until: float | None = None) -> list:
        """Posledné autá, 1 bod = 1 auto (invariant: práve jeden is_best na original_id).

        Filter je v Qdrante, nie v Pythone – inak by si musel čítať naslepo a dedupovať ručne.
        """
        c = self.client()
        must = [BEST]
        if cameras:
            must.append(models.FieldCondition(key="camera", match=models.MatchAny(any=cameras)))
        if until is not None:
            must.append(models.FieldCondition(key="ts", range=models.Range(lte=until)))
        pts, _ = c.scroll(self.s.collection_reid, limit=limit, with_payload=True,
                            scroll_filter=models.Filter(must=must),
                            order_by=models.OrderBy(key="ts", direction=models.Direction.DESC))
        return pts

    def latest_ts(self) -> float | None:
        c = self.client()
        try:
            res = c.scroll(self.s.collection_reid, limit=1, with_payload=["ts"],
                           order_by=models.OrderBy(key="ts", direction=models.Direction.DESC))[0]
            if res:
                return float(res[0].payload["ts"])
        except Exception:  # noqa: BLE001 – order_by vyžaduje index; pri pipeline bez ts nemusí ísť
            pass
        return None

    #dashboard
    def browse(self, *, cameras=None, since=None, until=None, colors=None, bodies=None,
               per_page: int = 24, page: int = 1, sort: str = "time", ascending: bool = False):
        c = self.client()
        must = [BEST]
        for key, values in (("camera", cameras), ("color", colors), ("body_type", bodies)):
            if values:
                must.append(models.FieldCondition(key=key, match=models.MatchAny(any=list(values))))
        if since is not None or until is not None:
            must.append(models.FieldCondition(key="ts", range=models.Range(gte=since, lte=until)))
        flt = models.Filter(must=must)
        order = models.OrderBy(key="quality_score" if sort == "quality" else "ts",
                                       direction = models.Direction.DESC if sort == "quality" else models.Direction.ASC)
        total = c.count(self.s.collection_reid, exact=True, count_filter=flt).count
        pts, _ = c.scroll(self.s.collection_reid, limit=page * per_page, scroll_filter=flt,
                          order_by=order, with_payload=True)
        return pts[(page - 1) * per_page: page * per_page], total

    def facets(self, key: str, limit: int = 50) -> dict[str, int]:
        """Počty hodnôt v payloade (farba, typ) – z toho frontend skladá filtre."""
        res = self.client().facet(self.s.collection_reid, key=key, limit=limit, exact=True)
        return {str(h.value): h.count for h in res.hits}





class PgStore:
    """Čítanie zoznamov z Postgresu (pravda). Jedno spojenie + zámok: dotazy sú milisekundové.

    Pri viacerých používateľoch nahraď `self._conn` za psycopg_pool.ConnectionPool,
    zvyšok triedy ostane.
    """

    COLS = """v.id::text as original_id, v.last_seen, v.color, v.vclass as body_type,
              vw.camera, vw.slot, vw.ts, vw.quality_score,
              vw.frame_path, vw.crop_path, vw.dash_path"""
    BASE = "from vehicle v join vehicle_view vw on vw.id = v.best_view_id"
    WHERE = """where v.best_view_id is not null
      and (%(since)s::timestamptz is null or v.last_seen >= %(since)s)
      and (%(until)s::timestamptz is null or v.last_seen <= %(until)s)
      and (%(cams)s::text[] is null or vw.camera = any(%(cams)s::text[]))
      and (%(colors)s::text[] is null or v.color = any(%(colors)s::text[]))
      and (%(bodies)s::text[] is null or v.vclass = any(%(bodies)s::text[]))"""
    ORDER = {"time": "v.last_seen desc nulls last, v.id",
                "quality": "vw.quality_score desc, v.id"}

    def __init__(self, settings: Settings):
        self.s = settings
        self._conn: psycopg.Connection | None = None
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return bool(self.s.pg_dsn)

    def _c(self) -> psycopg.Connection:
        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(self.s.pg_dsn, autocommit=True, row_factory=dict_row)
        return self._conn

    def _rows(self, sql: str, params: dict) -> list[dict]:
        with self._lock:
            with self._c().cursor() as cur:
                return cur.execute(sql, params).fetchall()

    def _one(self, sql: str, params: dict) -> dict:
        return self._rows(sql, params)[0]

    def close(self) -> None:
        with self._lock:
            if self._conn is not None and not self._conn.closed:
                self._conn.close()
            self._conn = None

    def _dt(self, ts: float | None) -> datetime | None:
        return None if ts is None else datetime.fromtimestamp(ts, self.s.timezone)

    def list_vehicles(self, *, since=None, until=None, cameras=None, colors=None, bodies=None,
                      page: int = 1, per_page: int = 24, sort: str = "time"):
        """Index scan na (last_seen desc) + limit → Postgres sa zastaví po limit+offset riadkoch."""
        p = {"since": self._dt(since), "until": self._dt(until), "cams": cameras, "colors": colors,
             "bodies": bodies, "limit": per_page, "offset": (page - 1) * per_page}
        rows = self._rows(f"select {self.COLS} {self.BASE} {self.WHERE} "
                          f"order by {self.ORDER.get(sort, self.ORDER['time'])} "
                          "limit %(limit)s offset %(offset)s", p)
        total = self._one(f"select count(*) as n {self.BASE} {self.WHERE}", p)["n"]
        return rows, total

    def recent(self, *, limit: int = 6, camera: str | None = None) -> list[dict]:
        return self._rows(f"select {self.COLS} {self.BASE} where v.best_view_id is not null "
                          "and (%(cam)s::text is null or vw.camera = %(cam)s) "
                          "order by v.last_seen desc nulls last limit %(limit)s",
                          {"cam": camera, "limit": limit})

    def vehicle_detail(self, original_id: str, angles: bool = True):
        """Jeden najkrajší záber na uhol (distinct on slot) namiesto všetkých pohľadov."""
        if angles:
            sql = """select distinct on (vw.slot)
                     vw.id::text as id, vw.camera, vw.slot, vw.ts, vw.quality_score,
                     vw.frame_path, vw.crop_path, vw.dash_path, (v.best_view_id = vw.id) as is_best
                     from vehicle_view vw join vehicle v on v.id = vw.vehicle_id
                     where vw.vehicle_id = %(vid)s
                     order by vw.slot, vw.quality_score desc, vw.ts desc"""
        else:
            sql = """select id::text as id, camera, slot, ts, quality_score, frame_path, crop_path,
                     dash_path, false as is_best
                     from vehicle_view where vehicle_id = %(vid)s order by ts"""
        views = self._rows(sql, {"vid": original_id})
        stat = self._one("select count(*) as views, count(distinct sighting_id) as sightings, "
                         "count(distinct camera) as cameras "
                         "from vehicle_view where vehicle_id = %(vid)s", {"vid": original_id})
        return views, stat
