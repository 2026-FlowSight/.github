"""Tvary JSON odpovedí – z nich sa generuje aj Swagger dokumentácia (/docs)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Source = Literal["postgres", "qdrant", "config", "mock"]

class Camera(BaseModel):
    id: str = Field(examples=["msp-12"])
    no: str = Field(description="Číslo kamery podľa MsP Pezinok", examples=["12"])
    name: str = Field(examples=["Kamera 12 – Moyzesova"])
    area: str | None = Field(None, description="Časť mesta", examples=["Centrum"])
    street: str | None = None
    type: str | None = Field(None, description="otočná (PTZ) / statická")
    mount: str | None = None
    site: str | None = Field(None, description="ulica = verejný priestor, areál = škola, dvor...")
    lat: float = Field(examples=[48.2876])
    lng: float = Field(examples=[17.2668])
    precision: str | None = Field(None, description="Ako presne je poloha určená (križovatka / adresa / budova / približne)")
    status: Literal["online", "warning", "offline"] = Field(description="online / warning (podozrivé) / offline")
    status_note: str | None = None
    vehicles_today: int = Field(0, description="Prejazdy áut dnes (z Qdrantu)")


class CamerasResponse(BaseModel):
    count: int
    summary: dict[str, int] = Field(description="Počet kamier podľa stavu")
    source: dict[str, Source] = Field(description="Odkiaľ je ktorá časť dát")
    cameras: list[Camera]


class ParkingLot(BaseModel):
    id: str = Field(examples=["p-7"])
    name: str = Field(examples=["Parkovisko Za hradbami"])
    street: str | None = None
    kind: str | None = Field(None, description="Typ parkoviska (verejné, obchodné centrum, P+R...)")
    capacity: int
    capacity_source: str | None = Field(None, description="Odkiaľ je kapacita (OSM, tlačová správa, odhad z plochy)")
    occupied: int
    free: int
    ratio: float = Field(description="Obsadenosť 0–1")
    level: Literal["free", "busy", "full"] = Field(description="free < 60 %, busy < 85 %, full ≥ 85 %")
    lat: float
    lng: float
    cameras: list[str] = Field(default_factory=list)
    area_m2: int | None = None
    polygon: list[list[float]] = Field(default_factory=list, description="[[lat, lng], ...]")


class ParkingResponse(BaseModel):
    updated_at: str
    source: dict[str, Source]
    summary: dict
    parking: list[ParkingLot]


class HourBucket(BaseModel):
    start: str
    label: str = Field(examples=["14:00"])
    count: int


class CameraCount(BaseModel):
    camera: str
    name: str
    count: int


class StatsResponse(BaseModel):
    as_of: str = Field(description="Ku ktorému času sú čísla")
    source: Source
    today: dict = Field(description="Čísla pre kartičky dashboardu")
    hourly: list[HourBucket] = Field(description="Prejazdy za posledných 24 hodín po hodinách")
    by_camera: list[CameraCount]
    cameras: dict[str, int]
    parking: dict


class SearchPayload(BaseModel):
    model_config = {"extra": "allow"}
    original_id: str | None = None
    sighting_id: str | None = None
    slot: str | None = Field(None, description="0-3 alebo exit")
    camera: str | None = None
    timestamp: str | None = None
    quality_score: float | None = None
    is_best: bool | None = Field(None, description="Najlepší pohľad auta (dashboard)")


class SearchResult(BaseModel):
    id: str
    score: float = Field(description="Kosínusová podobnosť 0–1")
    image_url: str | None = Field(None, description="URL záberu, servíruje ho toto API")
    camera_name: str | None = None
    payload: SearchPayload


class SearchResponse(BaseModel):
    results: list[SearchResult]
    count: int
    took_ms: float
    embedder: str
    collection: str
    filters: dict

class CameraRef(BaseModel):
    id: str
    name: str | None = None

class VehicleCard(BaseModel):
    """Karta auta (galéria / panel na mape): 1 karta = 1 auto, najlepší pohľad."""
    model_config = {"extra": "allow"}  # _card a _card_from_point nemajú rovnaké kľúče
    original_id: str
    camera: str | None = None
    camera_name: str | None = None
    timestamp: str
    best_view_at: str | None = None
    ts: float
    last_seen: str | None = None
    color: str | None = None
    body_type: str | None = None
    quality_score: float | None = None
    image_url: str | None = None

class VehicleListResponse(BaseModel):
    source: Literal["postgres", "qdrant"]
    total: int
    page: int
    per_page: int
    count: int
    sort: Literal["time", "quality"]
    vehicles: list[VehicleCard]

class RecentVehiclesResponse(BaseModel):
    count: int
    source: Literal["postgres", "qdrant"]
    vehicles: list[VehicleCard]

class VehicleView(BaseModel):
    id: str
    slot: str | None = None
    camera: str | None = None
    camera_name: str | None = None
    timestamp: str
    quality_score: float | None = None
    is_best: bool
    image_url: str | None = None

class VehicleDetailResponse(BaseModel):
    original_id: str
    source: Literal["postgres"]
    views_total: int
    sightings_total: int
    best_view_id: str | None = None
    cameras: list[CameraRef]
    views: list[VehicleView]

class VehicleFiltersResponse(BaseModel):
    """Hodnota → počet výskytov (facet z Qdrantu)."""
    source: Literal["qdrant"]
    color: dict[str, int]
    body_type: dict[str, int]
    camera: dict[str, int]

class HealthResponse(BaseModel):
    status: str
    time: str
    qdrant: dict = Field(description="store.status(): ok, target, collections, error")
    config: dict[str, int] = Field(description="Počty z config/*.yaml: cameras, parking")
    embedder: str
