# FlowSight – architektúra (Task 13)

**Verzia:** 0.3 · **Dátum:** 6. 12. 2026 · podľa stavu repa po commite `92ca155`

Dva blokové diagramy. Prvý ukazuje FlowSight zvonka, druhý hlavné časti systému. Zámerne nie sú detailné, otvorené otázky sú v tabuľke nižšie.

Plná šípka znamená tok dát, ktorý už ide (zatiaľ z nahratých videí). Prerušovaná šípka je napojenie, ktoré príde neskôr.

## 1. Kontext

![Kontext](context.png)

FlowSight stojí medzi kamerami mesta a operátormi. Teraz vyvíjame a testujeme na verejných datasetoch (RoundaboutHD, CityFlowV2). Záznamy a živé video z mestských kamier cez Milestone a udalosti ŠPZ z kamier Axis prídu neskôr. Mapu a cestnú sieť berieme z OpenStreetMap / OSRM. Vývoj beží v škole, nasadenie bude lokálne u mesta.

## 2. High-level architektúra

![High-level architektúra](high_level.png)

<!-- MAIN-DIAGRAM-START -->
```mermaid
flowchart LR
    files["`**Video záznamy**
    RoundaboutHD, CityFlowV2
    (.mp4 / .avi)`"]
    cameras["`**IP / PTZ kamery mesta**
    cez existujúci Milestone NVR`"]
    axis["`**Kamery Axis LPR**
    samy rozpoznávajú ŠPZ`"]
    osm["`**OpenStreetMap / OSRM**
    mapa, cestná sieť, parkoviská`"]
    subgraph hardware ["`Výpočtový server s GPU u mesta
    (Jetson AGX Orin voliteľne)`"]
        processing["`**SPRACOVANIE**
        Načítanie snímok
        Detekcia YOLO26n
        Tracking ByteTrack
        ReID embeddingy (TensorRT)
        Spájanie áut medzi kamerami
        Logika: smer jazdy, parkovanie, oheň`"]
    end
    storage[("`**ÚLOŽISKO**
    PostgreSQL: vozidlá, prejazdy, pohľady
    Qdrant: ReID vektory (index z PostgreSQL)
    Disk: výrezy + zábery
    Konfigurácia: kamery, parkoviská, cestný graf`")]
    output["`**API A DASHBOARD**
    FastAPI server
    Mapa: Pezinok / RoundaboutHD
    Vyhľadávanie, vozidlá, trasa auta
    Udalosti, export PDF / CSV`"]
    files -- "Offline (teraz)" --> processing
    cameras -. "Live (neskôr)" .-> processing
    axis -. "Udalosti ŠPZ (neskôr)" ..-> storage
    osm -- "Mapové podklady" --> storage
    processing --> storage
    storage ---> output
    class files,cameras,axis,osm input
    class processing processing
    class storage store
    class output out
    classDef input fill:#f1f4f8,stroke:#6b7a90,color:#172d4a,stroke-width:1.5px
    classDef processing fill:#e7f0ff,stroke:#3563a5,color:#172d4a,stroke-width:1.5px
    classDef store fill:#e4f4ee,stroke:#2d8064,color:#173e32,stroke-width:1.5px
    classDef out fill:#f1ebff,stroke:#6a4fb3,color:#2b1d57,stroke-width:1.5px
    style hardware fill:#ffffff,stroke:#a4afbf,color:#485365,stroke-dasharray:5 4
```
<!-- MAIN-DIAGRAM-END -->

**Vstupy** sú teraz nahraté videá z datasetov. Neskôr pribudne živé video z mestských kamier cez Milestone a udalosti ŠPZ z kamier Axis, ktoré idú rovno do úložiska, mimo spracovania videa. Z OpenStreetMap / OSRM je mapa, polygóny parkovísk a cestný graf medzi kamerami.

**Spracovanie** načíta snímky, nájde autá (YOLO26n), sleduje ich (ByteTrack), z výrezov spraví ReID embeddingy a spojí to isté auto medzi kamerami. Logika rieši smer jazdy, obsadenosť parkovísk a oheň/dym. Beží na výpočtovom serveri s GPU, Jetson je zatiaľ len možnosť.

**Úložisko:** PostgreSQL je hlavná databáza (vozidlá, prejazdy, pohľady na auto). Qdrant je z nej odvodený index ReID vektorov na vyhľadávanie podľa fotky. Výrezy a zábery sú na disku, kamery a parkoviská v konfiguračných súboroch.

**API a dashboard:** jeden FastAPI server obsluhuje celý dashboard: mapu (Pezinok aj RoundaboutHD), vyhľadávanie podľa fotky, zoznam vozidiel, trasu auta na mape, udalosti a export PDF/CSV.

## Čo sa zmenilo oproti verzii 0.2

- hlavná databáza je PostgreSQL, Qdrant je už len index vektorov
- pribudlo spájanie áut medzi kamerami (multi-camera tracking, trasa auta)
- OpenStreetMap / OSRM ako vstup pre mapu a cestný graf
- vstupné videá sú konkrétne datasety RoundaboutHD a CityFlowV2
- dashboard je spojený do jedného (mapa s prepínačom Pezinok / RoundaboutHD, vozidlá, trasa)

## Otvorené otázky

| Téma | Stav |
| --- | --- |
| Prístup k Milestone | Smer je dohodnutý, presné rozhranie nevieme |
| Výpočtový server / GPU | Plánovaný, GPU zatiaľ neurčené |
| Jetson | Voliteľný, úloha nejasná |
| Axis LPR | Formát dát a prepojenie s ReID nie sú dohodnuté |
| Smer jazdy, parkovanie, oheň | Prototypy z R&D, do pipeline ešte nie sú napojené |
| Udalosti a export PDF/CSV | Udalosti sú ukážkové, export (DEV14) ešte nie je |
| Retencia / limit 1 TB | Výskumné obmedzenie, nepotvrdené |

## Úpravy

Diagramy sú v `.mmd` súboroch, obrázky `.png` a `.svg` sa z nich generujú skriptom `render.ps1` (Mermaid CLI 12.2.0 cez `npx`, prehliadač Edge podľa cesty v `puppeteer-config.json`). Skript zároveň vloží aktuálny `high_level.mmd` do tohto README.
