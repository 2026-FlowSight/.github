# FlowSight - Inteligentné monitorovanie cestnej premávky

**Tímový projekt 1 - záverečná správa**

**Zimný semester 2026/2027** · Tím č. 15

**Vedúci projektu:** Ing. Martin Komák, PhD.

**Vedúci tímu:** Ján Martin Pingyak · xpingyak@stuba.sk

---

## Obsah

1. Úvod
2. Kontext a motivácia
3. Pôvodný plán a jeho zmena
4. Architektúra systému
5. Výskumná fáza (R&D)
6. Implementácia
7. Výsledky a merania
8. Proces a tímová práca
9. Limity a ďalšie smerovanie
- Príloha A - Prehľad úloh
- Príloha B - API
- Príloha C - Zoznam obrázkov a zdrojových súborov
- Príloha D - Skratky

---

## 1 Úvod

### 1.1 Zadanie

Predmetom projektu Tímový projekt 1 je návrh a prototypové overenie systému **FlowSight**, ktorý z existujúcich mestských kamerových záznamov získava dáta o cestnej premávke. Projekt vzniká v spolupráci s Mestom Pezinok a Mestskou políciou Pezinok.

Cieľom TP1 bolo overiť, ktoré metódy počítačového videnia (detekcia, tracking, ReID) a ktoré spôsoby ukladania dát sú na mestských kamerových záznamoch reálne použiteľné, a postaviť prototyp, ktorý tieto časti spája do jedného celku.

**Požadované funkcie podľa zadania:**

- detekcia a klasifikácia vozidiel (osobné, nákladné, autobusy, motocykle),
- tracking vozidla v rámci záberu a medzi kamerami; jedno vozidlo sa nemá započítať viackrát,
- analýza obsadenosti parkovísk a kritických dopravných úsekov,
- ukladanie štatistík do databázy a ich vizualizácia,
- používateľské rozhranie: mapa mesta, aktuálne počty, štatistiky za obdobie, vyhľadávanie podľa času a miesta,
- príprava na integráciu s mestskými systémami (Milestone VMS, Axis LPR, ParkDots).

### 1.2 Tím a roly

| Člen | Zameranie v tíme |
|---|---|
| Ján Martin Pingyak | líder tímu, ML pipeline, architektúra systému, backend |
| Peter Štefanec | AI/CV, integrácia modelov, full-stack |
| Damián Prekop | frontend, UI/UX, podpora backendu |
| Filip Múdry | full-stack, API, integrácia AI |
| Adrián Urbánek | databázy (PostgreSQL), dátové pipeline, Docker |
| Marek Kuruc | testing & data analysis, testovanie ML/CV modelov |
| Andrej Kazimir | systémová integrácia, data science, QA |

### 1.3 Výstup TP1

**Výstupom je prototyp zložený z troch vrstiev:**

1. **Spracovanie videa** - pipeline nad záznamom z datasetu RoundaboutHD (detekcia YOLO, tracking ByteTrack, ReID embeddingy, filtre, smer jazdy).
2. **Úložisko** - PostgreSQL ako hlavná databáza (vozidlá, prejazdy, pohľady) a Qdrant ako odvodený vektorový index.
3. **API a dashboard** - jeden FastAPI server obsluhujúci mapu mesta, udalosti, vyhľadávanie vozidla podľa fotky, galériu vozidiel a trasu vozidla na mape.

Súčasťou odovzdania je dokumentácia všetkých výskumných (R&D) a vývojových (DEV) úloh a zápisnice z tímových stretnutí. Všetky dáta v dashboarde sú označené ako ukážkové (`source = mock`, `dataset`, `config`), nič sa nevydáva za reálne dáta z mesta.

---

## 2 Kontext a motivácia

### 2.1 Kamerový systém mesta Pezinok

Mesto Pezinok prevádzkuje približne **68 kamier**. Väčšina z nich je určená na pasívne nahrávanie a spätné dohľadanie bezpečnostných incidentov. Dopravné dáta sa z nich systematicky nevyužívajú. Kamerový systém má približne 30 rokov, staršie Panasonic kamery postupne nahradzujú otočné kamery Hikvision.

Z 68 kamier sme po prehliadke so zástupcami mesta a mestskej polície vybrali **32 dopravne zaujímavých vonkajších kamier** (zvyšok, približne 20-25 kamier, je v interiéri alebo nepokrýva dopravne relevantné lokality). Vybrané kamery pokrývajú parkoviská, križovatky a hlavné ťahy mesta.

**Pre návrh systému boli dôležité tieto vlastnosti kamerového systému:**

- **Väčšina kamier je PTZ (otočné).** Kamera sa automaticky otáča medzi presetmi (približne 15 s na jeden preset, do 15 presetov), operátor jej pohyb môže prevziať a po minúte nečinnosti sa vracia do patrol režimu. Jedna kamera tak zachytí aj niekoľko rôznych pohľadov na mesto.
- **Kamery sú umiestnené vo výške 6-12 m**, rozlíšenie je na úrovni HD (720×480 na PTZ s zoomom), statické kamery zoom nemajú.
- **Dva kamerové systémy** - Milestone XProtect a Dahua (s prechodom na Hikvision). Server je vyťažený približne na 75 %, stream mimo siete mesta nie je možný a export zo systému XProtect je šifrovaný proprietárnym formátom.
- **Chýbajú kamery na vjazdoch a výjazdoch** z mesta; plánovalo sa osem statických kamier, ktoré v čase projektu ešte neboli nainštalované.

### 2.2 Právny rámec

Kamerové záznamy obsahujú **osobné údaje** (vozidlá, ŠPZ, tváre). Projekt preto od začiatku bežal pod NDA a v úzkej súčinnosti s mestom:

- záznamy sa uchovávajú **maximálne 15 dní** a potom sa premazávajú,
- záznam nesmie opustiť priestory mesta a nesmie sa ďalej šíriť,
- záznamy sa nepoužívajú na živé sledovanie; v praxi ide o spätné dohľadanie (približne 90 % práce polície), živé pozeranie je výnimkou pri podujatiach.

Z toho vyplynula aj základná architektonická požiadavka: systém je navrhnutý ako **offline analýza záznamov** s lokálnym nasadením, nie ako live monitoring. Vyhodnotenie môže byť oneskorené aj niekoľko minút - prioritou je presnosť a spätná dohľadateľnosť.

### 2.3 Čo má systém používateľom priniesť

**Požiadavky mesta a mestskej polície sme zozbierali na dvoch spoločných stretnutiach:**

- **vyhľadanie konkrétneho vozidla** - napr. „v stredu poobede biela felícia“ - a zobrazenie, na ktorých kamerách bolo videné a kadiaľ pravdepodobne išlo,
- **počty vozidiel** podľa úsekov a času, identifikácia kritických úsekov pre plánovanie ciest a chodníkov,
- **obsadenosť parkovísk** (počet áut voči kapacite) ako podklad pre rozhodovanie o výstavbe parkovacích miest,
- **vstupy a výjazdy z mesta** - odkiaľ vozidlá prichádzajú (Modra, Senec, Bratislava) a kam odchádzajú,
- **výstup vo forme mapy a dashboardu**, nie v exceli - rozhranie, ktoré sa dá ukázať vedeniu mesta,
- **rozšírenia do budúcnosti:** krádeže bicyklov a katalyzátorov, sledovanie podozrivých vozidiel, napojenie na existujúce analytické systémy (Axis License Plate Verifier, ParkDots).

---

## 3 Pôvodný plán a jeho zmena

### 3.1 Pôvodný plán

Projekt bol navrhnutý v štyroch fázach: (1) analýza a zber dát od mesta, (2) vývoj jadra - ML pipeline, dátový model a backendové API, (3) integrácia a používateľské rozhranie, (4) testovanie a nasadenie. Rátalo sa so vstupmi priamo z mestských kamier, s integráciou na Milestone, Axis LPR a ParkDots, s frontendom v Reacte a s Redis cache.

### 3.2 Čo sa skutočne stalo

Po stretnutí s mestskou políciou (27. 10. 2026) bola dohodnutá konkrétna podoba spolupráce: mesto nám malo poskytnúť **10-minútové záznamy z 32 vybraných kamier** (deň aj noc, všetky presety) na disku. Na tomto základe sme 29. 10. 2026 spustili prvý šprint.

**Situácia sa však menila:**

- **4. 11.** sme dostali informáciu, že projekt sa možno vôbec neuskutoční, a začali sme zisťovať príčiny,
- **11. 11.** mesto prisľúbilo záznamy vydať, ale podmienilo ich podpisom preberacieho protokolu, čo malo trvať ešte dlho,
- nakoniec **mesto projekt ukončilo** - kamerové záznamy nám nemohlo poskytnúť z právnych dôvodov (GDPR).

Záznamy z mestských kamier sme teda nikdy nedostali.

### 3.3 Dôsledky pre projekt

Ako náhradný vstup sme použili verejný dataset **RoundaboutHD** - štyri kamery na kruhovom objazde v Indianapolise (86th St), 10 minútové 4K, 15 FPS záznamy s anotáciami a metadátami, vrátane typov karosérií. Dataset je zverejnený s článkom v časopise SoftwareX. Do úvahy pripadá aj tvorba vlastného datasetu (herný engine), tá však nie je potvrdená.

**Táto zmena sa premietla do rozsahu TP1:**

| Oblasť | Pôvodný plán | Skutočnosť v TP1 |
|---|---|---|
| Vstupné dáta | záznamy z mestských kamier | RoundaboutHD (4 kamery, HD) |
| Kamery v dashboarde | 32 vybraných kamier Pezinka | 41 kamier Pezinka v konfigurácii (reálne GPS, stav mock) + 4 kamery RoundaboutHD |
| Integrácie | Milestone, Axis LPR, ParkDots | zrušené - chýbali dáta z mesta |
| Čítanie ŠPZ | áno (Axis LPR) | nie je |
| Režim | live / záznamy | offline spracovanie záznamov |
| Frontend | React | čisté HTML/CSS/JS bez buildu |
| Backend | FastAPI, PostgreSQL, Redis | FastAPI, PostgreSQL, Qdrant |
| Detekcia | YOLOv8/v11 + TensorRT | YOLO26n (fine-tuned, INT8 TensorRT) + ByteTrack |

Úlohy, ktoré nedávali zmysel bez dát z mesta (príprava na Axis integráciu, detekcia PTZ presetov, OCR presetov), boli **zrušené** a v prehľade úloh sú označené. Ostatné výskumné a vývojové úlohy sa dokončili na datasete RoundaboutHD a zvyšné otvorené úlohy sú naplánované na letný semester.

---

## 4 Architektúra systému

Architektúra je popísaná dvoma blokovými diagramami: kontextovým (Obr. 1) a high-level diagramom (Obr. 2). Oba sú v repozitári v `docs/architecture/` spolu s Mermaid zdrojom a skriptom na vygenerovanie obrázkov.

### 4.1 Kontext systému

![Obr. 1: Kontextová schéma FlowSight](images/context.png)

**Obr. 1:** Kontextová schéma FlowSight

FlowSight stojí medzi kamerami mesta a operátormi (mesto, mestská polícia). **Plná šípka** je tok dát, ktorý už existuje, **prerušovaná** je napojenie, ktoré príde neskôr.

- Teraz sú vstupom verejné datasety (RoundaboutHD, CityFlowV2) - offline videá na vývoj a testy.
- Neskôr pribudnú záznamy a živé video z mestských kamier cez Milestone NVR a udalosti ŠPZ z kamier Axis LPR. Tie idú rovno do úložiska, mimo spracovania videa.
- Z OpenStreetMap / OSRM berieme mapu, polygóny parkovísk a cestnú sieť medzi kamerami.
- Výstupom pre operátorov je mapa, vyhľadávanie, trasy áut a udalosti.

### 4.2 High-level architektúra

![Obr. 2: High-level architektúra](images/high_level.png)

**Obr. 2:** High-level architektúra

**Spracovanie.** Načíta snímky z videa, nájde vozidlá (YOLO26n), sleduje ich (ByteTrack), z výrezov vytvorí ReID embeddingy a spojí to isté auto medzi kamerami. Logika rieši smer jazdy, obsadenosť parkovísk a detekciu ohňa/dymu. Beží na výpočtovom serveri s GPU; Jetson Orin je zatiaľ len možnosť.

**Úložisko.** PostgreSQL je hlavná databáza (vozidlá, prejazdy, pohľady na auto). Qdrant je z nej odvodený index ReID vektorov na vyhľadávanie podľa fotky. Výrezy a zábery sú na disku, kamery a parkoviská v konfiguračných súboroch (YAML), cestný graf v `graph.json`.

**API a dashboard.** Jeden FastAPI server obsluhuje celý dashboard: mapu (Pezinok aj RoundaboutHD), vyhľadávanie podľa fotky, zoznam vozidiel, trasu auta na mape, udalosti a (pripravený) export PDF/CSV.

### 4.3 Dátový model

Návrh vychádza z pravidla: **PostgreSQL je pravda, Qdrant je kedykoľvek prebuildovateľný index.** Do Qdrantu zapisuje iba synchronizačný skript z Postgresu (outbox), API je read-only.

**PostgreSQL obsahuje štyri hlavné tabuľky:**

| Tabuľka | Obsah |
|---|---|
| `vehicle` | jedno auto ako identita (UUID), prvý a posledný výskyt, počet prejazdov |
| `tracklet` | súvislý track vozidla na jednej kamere (od-do, počet snímok, kvalita) |
| `vehicle_sighting` | prejazd vozidla kamerou v čase; append-only, s `valid_from/valid_to` a `cluster_run_id` |
| `vehicle_view` | pohľad na auto (slot 0-3 a „exit“), kvalita, cesta k výrezu, príznak `is_best` |

**Kľúčové pravidlá:**

- **1 bod v Qdrante = 1 pohľad** (vehicle, sighting, slot), max 5 bodov na prejazd.
- Id bodu je deterministické: `uuid5(vehicle_id | sighting_id | slot)` - opakovaný sync ani rebuild nič nezdvojí.
- `is_best=true` má práve jeden bod na vozidlo; najlepší pohľad rozhoduje PostgreSQL v transakcii (max `quality_score`, pri zhode novší čas, pri zhode nižší slot).
- Kolekcia `vehicles_reid` má 512 dimenzií, metrika COSINE, payload obsahuje `original_id`, `sighting_id`, `camera`, `slot`, `ts`, `quality_score`, `is_best`.
- Vyhľadávanie agreguje cez všetky pohľady auta na **maximum podobnosti** (max-sim), embeddingy sa nepriemerujú.
- Po úspešnom zápise do Qdrantu sa nastaví `vehicle_view.qdrant_synced_at`; nesynchronizované riadky sú outbox.

### 4.4 API vrstva

FastAPI server je jediné miesto, odkiaľ dashboard berie dáta. Okrem API servíruje aj statické stránky dashboardu (`/dashboard/`), zábery (`/media/`) a Swagger dokumentáciu (`/docs`), takže celý systém beží z jednej adresy.

**Endpointy sú rozdelené do štyroch skupín (celý zoznam je v prílohe B):**

- **Mapa** - `/api/cameras`, `/api/parking` (GPS, polygóny, kapacita, obsadenosť),
- **Štatistiky** - `/api/stats` (prejazdy dnes/za hodinu, graf 24 h, top kamery),
- **Vyhľadávanie a vozidlá** - `POST/GET /api/search`, `/api/vehicles`, `/api/vehicles/{id}`, `/api/vehicles/recent`, `/api/vehicle-filters`, `/api/vehicles/{id}/track`, `/api/graph/status`,
- **Systém** - `/api/health`.

Každá odpoveď obsahuje pole `source` (`postgres`, `qdrant`, `config`, `mock`, `dataset`) - klient tak vždy vie, či ide o dáta z databázy, z konfigurácie alebo o ukážku. Pri nedostupnom PostgreSQL padá zoznam vozidiel na Qdrant a štatistiky na mock; API nespadne.

### 4.5 Dashboard

**Dashboard je čisté HTML/CSS/JS bez buildu, stránky sú medzi sebou prelinkované:**

| Stránka | Obsah |
|---|---|
| `mapa.html` | mapa Pezinka (Leaflet, podklad Stadia Outdoors), vrstvy kamery / parkoviská / hranica mesta, zoznam a filtrovanie kamier, detail kamery, prepínač lokalít |
| `udalosti.html` | zoznam udalostí (požiar, jazda v protismere…), zobrazenie udalosti a jej polohy na mape - ukážkové dáta |
| `vyhladaj.html` | nahratie fotky alebo výber z galérie, filtre čas a kamera, Top-3 výsledky s porovnaním so záberom |
| `vozidla.html` | galéria áut z databázy, karty 4:3, filtre (čas, kamery, farba, typ karosérie), stránkovanie |
| `trasa.html` | trasa jedného vozidla na mape: očíslované výskyty, segmenty cesty, štatistiky |

Dashboard má **prepínač lokalít**: `pezinok` (default, reálne polohy kamier a parkovísk Pezinka) a `roundabout` (dataset RoundaboutHD - štyri kamery na 86th St, Indianapolis). Prepnutie je v URL (`?site=`) a v `localStorage`. V lokalite `roundabout` sa skryjú parkoviská, hranica mesta a vyhľadávanie, pretože k nim nie sú dáta.

### 4.6 Konfigurácia

| Súbor | Obsah |
|---|---|
| `config/cameras.yaml` | 41 kamier Pezinka: id, číslo, názov, ulica, časť mesta, typ, GPS |
| `config/parking.yaml` | 12 parkovísk z OpenStreetMap: názov, ulica, typ, kapacita a jej zdroj, GPS stred, polygón, kamery do 200 m |
| `config/settings.yaml` | pripojenie na Qdrant, názvy kolekcií, limity, CORS |
| `data/graph.json` | cestný graf medzi kamerami (hrany, vzdialenosti, časy) |
| `data/routes_cache.json` | geometrie trás z OSRM (cache) |

Kameru alebo parkovisko pridáš novou položkou v YAML - API aj mapa ju po reštarte zobrazia, bez zásahu do kódu. Konfiguráciu vygeneroval skript `build_config.py` zo zoznamu kamier MsP Pezinok a z OSM dát.

---

## 5 Výskumná fáza (R&D)

Výskumná fáza prebiehala v prvom šprinte (29. 10. - 11. 11.) a dopĺňala sa v druhom a treťom šprinte. Každá úloha mala v Jira popis, checklist Definition of Done a krátky report; výstupom bolo odporúčanie, čo má zmysel implementovať v DEV fáze. Z 13 pôvodných R&D úloh boli dve v priebehu riešenia zmenené (č. 11 a nový task 14) a dve zrušené pre nedostatok dát z mesta (č. 06 a 07).

| # | Úloha | Riešiteľ | Výsledok TP1 |
|---|---|---|---|
| 01 | Klasifikácia značky a modelu auta (EU) | Filip Múdry | nepresvedčivé → premenené na typ karosérie (14) |
| 02 | Multi-view ReID a duplikáty | Ján M. Pingyak | návrh štruktúry Qdrantu (max-sim cez pohľady) |
| 03 | Ukladanie a agregácia dát (1 TB limit) | Ján M. Pingyak | dátový model + odhad spotreby disku |
| 04 | YOLO v noci a daždi | Peter Štefanec | zosvetľovanie nepomáha, treba nočný dataset |
| 05 | Klasifikátor farieb a features | Adrián Urbánek | HSV klasifikátor, 8 kategórií farieb |
| 06 | Príprava na Axis integráciu (ŠPZ) | Ján M. Pingyak | zrušené - bez dát z mesta |
| 07 | Príprava na detekciu presetov (PTZ) | Ján M. Pingyak | zrušené - bez dát z mesta |
| 08 | Počítanie obsadenosti parkovísk | Andrej Kazimir | pokrytie miesta spodnou časťou bboxu, prah 30 % |
| 09 | Detekcia nehôd a podozrivého správania | Filip Múdry | pravidlá na CPU, zóny, skóre, spájanie do udalostí |
| 10 | Rozlíšenie áut s rovnakým modelom a farbou | Andrej Kazimir | otvorené - prehľad možností |
| 11 | Časová a priestorová kauzalita | Marek Kuruc | graf prechodov, ~90 % úspešnosť na prototypovej sade |
| 12 | Detekcia ohňa a dymu | Peter Štefanec | YOLOv8n na D-Fire, slabina je dym vs. hmla |
| 13 | High-Level Architecture Diagram | Damián Prekop | kontextový a high-level diagram |
| 14 | Detekcia typu vozidla (namiesto značky) | Filip Múdry | klasifikácia karosérie (sedan, SUV, pickup…) |
| 11* | Revízia kauzality | Marek Kuruc | obmedzenia: podobné autá vedľa seba/za sebou |

### 5.1 Detekcia v noci a v daždi (04)

Pri slabom osvetlení štandardné YOLO stráca presnosť. Vyskúšali sme zosvetľovanie snímky (gama, CLAHE, Retinex a ďalšie metody) pred detekciou. Výsledok: obraz pre človeka vyzerá lepšie, ale **YOLO ho spracuje horšie** - jemné rozjasnenie pridáva šum a detekcie klesajú. Zosvetľovanie sa preto do pipeline neimplementovalo. 

**Odporúčanie:** dotrénovať YOLO na nočnom datasete s ručne anotovanými autami.

### 5.2 Značka a model vs. typ karosérie (01 → 14)

Rozpoznať z mestských kamier značku a model (napr. Škoda Octavia) sa ukázalo ako nereálne - kamera je ďaleko, vozidlo malé a neostré. Namiesto toho sme prešli na **typ karosérie** (sedan, SUV, pickup, hatchback, dodávka). Dataset RoundaboutHD má typy karosérií v anotáciách, takže sa dá overiť. Kategórie treba zlúčiť (SUV/crossover spolu, všetky minivany spolu, pickup pod SUV), pretože z uhla kamery sa nedajú spoľahlivo rozlíšiť; v literatúre samostatne hatchback vs. kombi vychádza na 70-85 %. Alternatívne datasety: BoxCars (autá z Brna).

### 5.3 Farby (05)

Farba vozidla je jednoduchý a rýchly atribút: z výrezu sa vezme stredná oblasť, prevode do HSV a priradí sa jedna z **8 kategórií**. Klasifikátor je zámerne jednoduchý (žiadny veľký CNN) - dá sa spustiť pri každom pohľade bez merateľného výpočtového nákladu. Pre nakladačky sa berie farba návesu; cez viac pohľadov sa berie väčšinová farba. Presnosť po oprave chyby v dátach: **83,7 %**.

### 5.4 Multi-view ReID (02) a časová kauzalita (11)

Auto vidno na kamere viackrát a z rôznych uhlov (spredu, zboku, zozadu) - preto sa embeddingy **nepriemerujú**, každý pohľad je samostatný bod a pri hľadaní sa berie maximum podobnosti cez všetky pohľady auta. Hranica zhody (skóre > 0,65) je overená len na dátach z datasetu.

**Kauzalita je druhý bezpečnostný mechanizmus:** keď ReID zlyhá, auto sa dá spojiť podľa času a miesta. Medzi kamerami je graf prechodov s rozdelením rýchlosti (log-normalne per smer) a funkcia `is_reachable` - ak sa auto tím časom nedalo spojiť, tak to nie je to isté auto. Prototyp na datasete RoundaboutHD dosiahol približne **90 % úspešnosť**, slabé miesto je situácia, keď ide viac podobných áut vedľa seba alebo za sebou. Revízia (11*) odporúča sledovanie pruhov a časový graf dosiahnuteľnosti.

### 5.5 Ukladanie a retencia (03)

**Odhad pre plné nasadenie:** 32 kamier, ~5 000 prejazdov za deň, ~2,5 pohľadu na prejazd a 15-dňová retencia (limit mesta) vyjde na **~320 GB**. Do 1 TB SSD sa teda systém zmestí. Retenčná politika: mazanie bodov podľa času, vozidlo a spis ostávajú.

### 5.6 Parkoviská (08), nehody (09), oheň a dym (12)

- **Parkoviská:** obsadenosť sa nepočíta tak, že auto na parkovisku „stojí“ - hodnotí sa, či bbox auta pokryje parkovacie miesto **spodnou časťou** (prah 30 %). Stav sa drží aj keď auto na chvíľu zmizne. Prototyp na videu.
- **Nehody:** namiesto ťažkého modelu sú pravidlá, ktoré bežia na CPU pri ~5 fps. Križovatka sa rozdelí na zóny (pruh, križovatka, čakanie, zastávka, parkovisko, ignore), hodnotí sa spomalenie, náhla zmena smeru, stojace auto, osoba na vozovke. Viac áut do 60 s a 15 m od seba sa spája do jednej udalosti so skóre. Riziko: falošné alarmy (čakanie na červenú, zápcha).
- **Oheň a dym:** natrénovaný YOLOv8n na datasete D-Fire (triedy smoke/fire, imgsz 512). Problém je rozlíšiť dym od hmly; pomôcť môže analýza pohybu (hmla stojí, dym sa hýbe). Detekcia funguje, ale je to rozšírenie, nie jadro systému.

### 5.7 Architektúra (13)

Vznikli dva diagramy (kontext a high-level), ktoré používame ako spoločnú mapu projektu - zachytávajú vstup (kamery, Axis), spracovanie (YOLO, ReID), úložisko (PostGIS/Qdrant) a výstup (dashboard) a sú súčasťou tejto správy (kapitola 4).

---

## 6 Implementácia

Implementácia prebiehala v druhom a treťom šprinte. Zdrojové kódy sú v repozitári v priečinkoch `dev-backend/`, `dev-dashboard/`, spojený dashboard v `dev-dashboard/Dashboard spolu/`.

### 6.1 Core video pipeline (DEV01)

**Pipeline spracuje jedno video a na výstupe dá anotované video a záznamy v databáze. Obsahuje:**

- **Video parser** - zistí FPS a počet snímok, číta snímky so stridom (video_stride = 2, efektívne FPS = orig/2).
- **Detekcia** - YOLO26n fine-tuned na vozidlá, TensorRT engine, imgsz 512, conf 0,35, iou 0,55.
- **Tracking** - vlastná kópia ByteTrack s možnosťou prepísať track ID po ReID zhode (`force_track_id`).
- **Filtrovanie bboxov** - zahadzujú sa detekcie menšie ako 40×35 px, s aspect ratio mimo 0,35-4,0 a detekcie dotýkajúce sa okrajov záberu (margin 20 px).
- **Trail** - 30 bodov po strede bboxu.
- **Kvalita záberu** - `quality_score = 0,7 × normovaná plocha + 0,3 × min(laplace_score/100, 5)`.
- **Ukladanie** - výrezy do `crops/`, celé snímky do `frames/`, dashboard výrez 4:3 s 20 % okrajom okolo bboxu; zápis do PostgreSQL a Qdrant cez jednu funkciu (`save_vehicle_view`).

Otvorené v DEV01: výpočet smeru jazdy z trajektórie a ukladanie id kamery a ISO času (pipeline zatiaľ ukladá `demo_cam` a čas len ako HH:MM:SS).

### 6.2 Počítanie áut na parkovisku (DEV03)

Modul počíta autá na parkovisku na testovacom videu a výsledok ukladá ako **CSV s časom a počtom áut**. V API je obsadenosť parkovísk zatiaľ mock, kým sa modul nenapojí na reálne dáta.

### 6.3 Klasifikácia farieb (DEV04)

Dve časti: (1) HSV klasifikátor 8 farieb nad výrezmi áut, ktorý zapisuje farbu do Qdrant; (2) oprava **data leakage** v pôvodnom experimente (train/validácia zdieľali snímky z toho istého videa - presnosť bola umelo vysoká) a nasadenie väčšinovej farby cez pohľady. Výsledok: 83,7 %.

### 6.4 API server (DEV11)

![Obr. 3: Swagger dokumentácia API (/docs)](images/swagger.png)

**Obr. 3:** Swagger dokumentácia API

FastAPI aplikácia, ktorá číta kamery a parkoviská z YAML konfigurácie a vozidlá a štatistiky z PostgreSQL (s fallbackom na Qdrant). Server zároveň servíruje celý dashboard, takže mapa aj vyhľadávanie bežia z jednej adresy. Súčasťou je Swagger (`/docs`), pole `source` v každej odpovedi, ošetrenie chýb (neplatný obrázok, príliš veľký súbor, zlý čas → 4xx; nedostupný Qdrant → 503) a 13 automatických testov nad dočasnou databázou.

Vyhľadávanie podľa fotky vracia **Top-3 = 3 rôzne autá** (v Qdrante má auto viac pohľadov a prejazdov, výsledky sa zoskupia podľa `original_id`), filtre kamera a čas sa robia priamo v Qdrante. Prevod fotky na vektor je zatiaľ náhradný (HSV histogram s dĺžkou 512, rovnaká dĺžka ako ReID vektor); skutočný ReID model je TensorRT engine a beží iba na NVIDIA GPU, takže po dokončení DEV16 sa vymení iba trieda `Embedder`.

### 6.5 Mapa (DEV12)

Leaflet s podkladom Stadia Outdoors (jeden tile podklad, bez reťazca fallbackov, ktorý by maskoval chybu). Vrstvy: kamery (klastrovanie), parkoviská (polygóny s obsadenosťou), hranica mesta (mimo nej je podklad stlmený). Vľavo panel so zoznamom, vyhľadávaním a filtrom podľa stavu; v popupe kamery je detail (typ, stav, aktívny pohľad, obsadenosť najbližšieho parkoviska) a tlačidlá „Hľadať vozidlo“ a „Živý prenos“ (placeholder).

### 6.6 Vyhľadávanie a vozidlá (DEV13, DEV13*)

- **Vyhľadávanie:** nahratie fotky alebo výber z posledných detekcií, filtre čas a kamera, Top-3 výsledky so skóre, porovnanie hľadaného auta so záberom vedľa seba. Zlé súbory (>10 MB, iný formát) sa odmietnu, pôvodná fotka ostane.
- **Vozidlá:** galéria áut z databázy - 1 karta = 1 auto (najlepší pohľad), karty 4:3, 24 na stranu; detail auta je carousel pohľadov (slotov); filtre čas, kamery, farba, typ karosérie (typ sa skryje, keď nemá dáta); triedenie podľa času alebo kvality.
- **Jednotný dashboard (DEV13\*):** spojenie DEV12 a DEV13 do jedného celku - výskyty na mape (krúžky a spojené cesty), heatmapa úsekov, prepínač lokalít a nová mapa RoundaboutHD.

### 6.7 Trasa vozidla

Trasa má vlastnú stránku `trasa.html?vid=<original_id>`. API (`GET /api/vehicles/{id}/track`) vracia výskyty (chronologicky 1..n), segmenty medzi nimi a súhrn. Segment má `dt_s`, `distance_m`, `speed_kmh`, `min_s`, `expected_s`, `slack` a `impossible`; ak je `impossible=true`, geometria je `null` a segment sa na mape nekreslí. Susedné výskyty spája polyline: **plná čiara** = geometria z OSRM, **prerušovaná** = fallback priama čiara (vzdialenosť × 1,35). Trasa je vizualizácia, nie dôkaz identity.

### 6.8 Ukážka frontendu

![Obr. 4: Mapa mesta - kamery, parkoviská a obsadenosť (ukážkové dáta)](images/mapa.png)

**Mapa (Obr. 4):** vľavo panel s vyhľadávaním kamier a parkovísk, prepínače vrstiev (kamery, parkoviská, hranica mesta) a zoznam kamier so stavom; v mape klastrované kamery, polygóny parkovísk s obsadenosťou a popup kamery s detailom a tlačidlami „Hľadať vozidlo“ a „Živý prenos“.

![Obr. 5: Vyhľadávanie vozidla podľa fotky - Top-3 zhody s porovnaním](images/vyhladanie.png)

**Vyhľadávanie (Obr. 5):** hľadané auto vľavo (nahratie fotky alebo výber z posledných detekcií), vpravo tri najpodobnejšie záznamy so skóre, časom a kamerou; tlačidlom sa hľadaný záber porovná so záberom auta vedľa seba.

![Obr. 6: Galéria vozidiel - karta = jedno auto](images/vozidla.png)

**Vozidlá (Obr. 6):** galéria áut z databázy - jedna karta na auto (najlepší pohľad 4:3, čas posledného výskytu, počet prejazdov), filtre podľa času, kamier, farby a typu karosérie, triedenie podľa času alebo kvality; po kliknutí sa otvorí detail auta s jeho pohľadmi.

![Obr. 7: Trasa vozidla na mape - očíslované výskyty a segmenty cesty](images/trasa.png)

**Trasa (Obr. 7):** výskyty vozidla očíslované chronologicky 1..n, medzi nimi segmenty cesty - plná čiara tam, kde je geometria z OSRM, prerušovaná pri fallbacku na priamu čiaru; nemožné prechody sa nekreslia. V paneli sú časy, vzdialenosti a rýchlosti segmentov.

![Obr. 8: Události - zoznam udalostí a ich poloha na mape (ukážkové dáta)](images/udalosti.png)

**Události (Obr. 8)** sú zatiaľ ukážkové - ukazujú, ako budú vyzerať alerty (požiar, jazda v protismere, dlhé státie), keď sa detekcia napojí na pipeline. Všetky obrazovky sú nad ukážkovou databázou (103 áut z RoundaboutHD, ~1 200 prejazdov za deň) a dáta sú tak aj označené.

### 6.9 Zrušené a odložené úlohy

| Úloha | Stav | Dôvod |
|---|---|---|
| DEV05 Presety PTZ, DEV10 OCR presetov | zrušené | chýbali dáta z mesta |
| DEV08 Axis LPR integrácia | zrušené | chýbali dáta z mesta |
| DEV14 Export PDF/CSV | nenaplánované | posledný šprint už nestačil |
| DEV06 Typ karosérie, DEV07 alert, DEV09 alert | rozpracované | chýba napojenie na pipeline |

---

## 7 Výsledky a merania

Merania prebiehali na notebooku s NVIDIA GPU (RTX 3050). Čísla nižšie sú z experimentov R&D a z vývojovej vetvy DEV01.

### 7.1 Detekcia - výber modelu

Porovnanie na 284 snímkach z RoundaboutHD (rovnaké podmienky, bez dekódovania videa):

| Model | ms/snímka | FPS inferencie | FPS celého pipeline |
|---|---|---|---|
| yolov8n | 30,16 | 33,16 | 20,71 |
| yolo11n | 36,06 | 27,73 | 18,41 |
| yolo26n | 39,75 | 25,16 | 17,04 |

Vybrali sme **yolo26n** - je najnovší a pri dávkovom spracovaní a TensorRT sa rozdiel v rýchlosti stratí.

### 7.2 Dávkové spracovanie viacerých kamier

| Scenár | ms/snímka | FPS pipeline | FPS na kameru |
|---|---|---|---|
| 4 kamery sekvenčne | 22,53 | 36,81 | 9,20 |
| 4 kamery v dávke | 9,34 | 72,90 | 18,23 |
| 8 kamier v dávke | 6,83 | 94,22 | 11,78 |
| 16 kamier v dávke | 6,24 | 98,75 | 6,17 |
| 32 kamier v dávke | 5,83 | 98,22 | 3,07 |

Dávkové spracovanie zvýši priepustnosť na dvojnásobok. Pri 32 kamerách trávime **43 % času čítaním a dekódovaním** videa (v OpenCV), preto ďalšia optimalizácia išla cestou vlastného dekodéra a TensorRT.

### 7.3 Vlastný TensorRT runtime

Namiesto knižnice Ultralytics sme napísali **vlastný runtime** (CUDA Graph, vlastný letterbox, vektorizovaný postprocessing):

| Fáza | Preprocess (ms) | Inferencia (ms) | Postprocess (ms) | Spolu (ms/dávka) | ms/snímka | FPS |
|---|---|---|---|---|---|---|
| pôvodné | 594,33 | 100,20 | 214,36 | 908,90 | 28,40 | 35,2 |
| optimalizovaný preprocess | 32,35 | 56,47 | 216,19 | 305,01 | 9,53 | 104,9 |
| vektorizovaný postprocess | 30,36 | 30,24 | 11,19 | 71,79 | 2,24 | 445,7 |

Zhodu s Ultralytics sme overili na videu (1704 snímok): 16 907 vs. 16 657 detekcií, priemerne 9,92 vs. 9,78 detekcie na snímku, 1462 zo 1704 snímok úplne rovnakých, maximálny rozdiel 2 detekcie (rozdiel je v NMS - my robíme globálne, Ultralytics per-class).

Vlastný runtime je **experiment** - prototyp v TP1 beží v Pythone (Ultralytics + PyTorch). Overil ale, že rovnaké detekcie sa dajú spustiť rádovo rýchlejšie, čo je predpoklad pre prípadné škálovanie na 32 kamier.

### 7.4 Fine-tuning, kvantizácia a DeepStream

**Fine-tuning yolo26n** na vozidlá (5 tried) zlepšil všetky metriky:

| Metrika | Základný model | Fine-tuned | Rozdiel |
|---|---|---|---|
| Precision | 0,695 | 0,700 | +0,005 |
| Recall | 0,502 | 0,576 | +0,074 |
| mAP50 | 0,571 | 0,644 | +0,073 |
| mAP50-95 | 0,384 | 0,435 | +0,051 |

**INT8 kvantizácia:** po tréningová (PTQ) znížila mAP50 o 5,7 % a mAP50-95 o 11 %, čo bolo priveľa. **QAT (Quantization Aware Training)** vrátila stratu na **−1,1 %** pri oboch metrikách (mAP50 0,633, mAP50-95 0,424) a výsledný engine má dynamický batch 1-8.

**DeepStream** (32 streamov, 1 min HD 15 fps): s batch 8 ~14 FPS na stream, s batch 16 **~18 FPS na stream** (608 FPS spolu) - to je nad 15 fps zdrojového videa.

**NVDEC dekodér:** vlastný dekodér s preskakovaním non-referenčných snímok (nref skip) preskočí **47,2 % snímok**, čím sa čas spracovania zníži o **37,6 %** (1,88×). Throughput 32 streamov je ~1 300 FPS pri full decode aj pri nref skip; úspora je v čase, nie v priepustnosti.

Dávkové spracovanie, vlastný TensorRT runtime, DeepStream a NVDEC dekodér sú **experimentálna vetva**: overujú, že na jednom GPU sa dá spracovať 32 streamov pri 15 fps. Prototyp TP1 beží v Pythone a keďže sa nasadenie u mesta nerealizovalo, táto vetva sa ďalej nerozvíja.

### 7.5 Analytické moduly

| Modul | Výsledok |
|---|---|
| Klasifikácia farby (HSV) | 83,7 % po oprave data leakage |
| Časová kauzalita | ~90 % úspešnosť na prototypovej sade |
| Vyhľadávanie podobnosti (API) | ~0,2 s vrátane načítania záberov |
| Ukážková databáza | 103 áut z RoundaboutHD, ~1 200 prejazdov/deň, 41 kamier, 12 parkovísk |
| Automatické testy API | 13 testov |

### 7.6 Plnenie pôvodných požiadaviek zadania

| Požiadavka | Stav v TP1 |
|---|---|
| Detekcia a klasifikácia vozidiel | YOLO26n fine-tuned (car, truck, bus, motorcycle, bicycle), INT8 TensorRT |
| Tracking a počítanie bez duplicít | ByteTrack + `force_track_id`; multi-kamera asociácia (R&D prototyp) |
| Obsadenosť parkovísk | R&D prototyp + DEV03 modul; v API zatiaľ mock |
| Dátové úložisko | PostgreSQL + Qdrant (outbox), návrh 15-dňovej retencie |
| Používateľské rozhranie | mapa, udalosti, vyhľadávanie, vozidlá, trasa |
| Integrácie (Milestone, Axis, ParkDots) | zrušené - mesto nedodalo dáta |

---

## 8 Proces a tímová práca

### 8.1 Metodika a nástroje

- **Metodika:** SCRUM, šprinty dlhé dva týždne.
- **Nástroj na manažment:** Jira (projekt SCRUM) - každá úloha má popis, checklist Definition of Done, riešiteľa, stav a šprint; úlohy nesplnené na konci šprintu sa presúvajú ďalej (carry-over).
- **Stretnutia:** pravidelné každú stredu (približne hodina), plus samostatné stretnutia s mestom a mestskou políciou (14. 10., 27. 10.).
- **Zápisnice:** z každého stretnutia vznikol zápis (číslo, obsah, dohody, úlohy).
- **Git:** bez vetiev, práca priamo na `main`; každý pracuje vo svojom priečinku pre svoj task, zmeny mimo vlastného priečinka sa najprv riešia v tíme.
- **Rozdeľovanie úloh:** podľa zamerania (ML, backend, frontend, DB, QA) a približne rovnako; úlohy sa zapisujú do Jira hneď na stretnutí.

### 8.2 Šprinty

| Šprint | Termín | Cieľ | Úlohy | Hotové v termíne |
|---|---|---|---|---|
| 1 - R&D šprint | 29. 10. - 11. 11. | Zistiť, ktoré technológie (ReID, klasifikácia, detekcia v noci) sú reálne použiteľné na našich dátach, a pripraviť podklady pre rozhodnutie, čo ideme implementovať v DEV fáze | 13 R&D úloh | 5 (5 prešlo, 3 otvorené) |
| 2 - Dokončenie R&D, začiatok DEV | 11. 11. - 25. 11. | Dopracovať výskumné úlohy a začať implementovať vyskúšané funkcie | 15 úloh | 8 |
| 3 - Dokončovací šprint | 25. 11. - 12. 12. | Dokončiť implementáciu a zjednotiť dashboard | 8 úloh | 6 (2 otvorené) |

Spolu **24 úloh: 19 hotových, 5 rozpracovaných** (z toho 3 zrušené pre GDPR).

Za dva týždne šprintu tak tím stihol 8-13 úloh. Úloh, ktoré nedodržali termín, bolo málo a zväčša išlo o výskumné úlohy, ktoré pokračovali aj v ďalšom šprinte (napr. kauzalita, ktorá sa dopracovala v treťom šprinte ako revízia 11*).

### 8.3 Rozdelenie práce

| Člen | Hotové úlohy | Rozpracované |
|---|---|---|
| Ján M. Pingyak | R&D 02, R&D 03 | DEV01, R&D 06 (zrušené), R&D 07 (zrušené) |
| Peter Štefanec | R&D 04, R&D 12, DEV11, DEV12 | - |
| Filip Múdry | R&D 01, R&D 09, R&D 14 | - |
| Adrián Urbánek | R&D 05, DEV04 P1, DEV04 P2 | - |
| Andrej Kazimir | R&D 08, DEV03 | R&D 10 |
| Damián Prekop | R&D 13, DEV13, DEV13* | - |
| Marek Kuruc | R&D 11, R&D 11* | - |

Na každého člena pripadli 2-4 hotové úlohy; líder okrem toho prebral zrušené úlohy (Axis, PTZ) a zjednocoval frontend a backend. Rozsah úloh bol vyvážený, úlohy zodpovedali zameraniu jednotlivých členov (frontend, AI/CV, databáza, QA).

### 8.4 Stretnutia

| # | Dátum | Obsah |
|---|---|---|
| 1 | 7. 10. | Úvod: organizácia, Jira, dvojtýždňové fázy, týždenné stretnutia, zápisník |
| 2 | 14. 10. | Stretnutie na FIIT s predstaviteľmi Pezinka: 68 kamier, GDPR, 15-dňová retencia, ParkDots, Milestone/Dahua |
| 3 | 21. 10. | Dohoda na stretnutí v Pezinku, diskusia o modeloch a trackingu |
| 4 | 27. 10. | Stretnutie v Pezinku na MsP: výber 32 kamier, presety, Axis LPR, NDA, plán demonštrácie |
| 5 | 4. 11. | Pezinok možno nedodá dáta, prezentácia výsledkov R&D (parkovisko, farby, diagram) |
| 6 | 11. 11. | Preberací protokol, TP Cup, noc/dym, značka → typ karosérie, DeepStream |
| 7 | 18. 11. | Prezentácia DEV úloh: HSV klasifikátor, dashboard, kauzalita, parkoviská, mapa |
| 8 | 25. 11. | Nehody a podozrivé správanie, typy karosérií, HSV po oprave (83,7 %) |
| 9 | 2. 12. | Posledné stretnutie: zjednotenie frontendu a backendu (DEV13*) |

Prezentácia výsledkov bola striedavá - každý člen odprezentoval svoju úlohu; na stretnutiach sa hlasovalo o ďalšom postupe (napr. vyradenie značky/modelu v prospech typu karosérie).

---

## 9 Limity a ďalšie smerovanie

### 9.1 Limity TP1

- **Žiadne reálne dáta z mesta.** Všetko je odtestované len na datasete RoundaboutHD (4 kamery, minútové záznamy, americká doprava).
- **Mock dáta.** Stav kamier, obsadenosť parkovísk, udalosti a časy/kamery v ukážkovej databáze sú ukážkové (označené `source=mock`/`dataset`).
- **Placeholder pre ReID.** Fotka → vektor je zatiaľ HSV histogram; vyhľadávanie podľa fotky je tak len ukážkou kontraktu (DEV16).
- **Pipeline neukladá id kamery ani ISO čas** (demo_cam, HH:MM:SS) a nemá smer jazdy.
- **Otvorené úlohy:** export PDF/CSV (DEV14), napojenie udalostí na detekciu, typ karosérie do DB (DEV06), alerty z DEV07 a DEV09, rozlíšenie rovnakých áut (R&D 10), 15-dňová retencia nie je implementovaná.
- **Výkon meraný len na notebooku** (RTX 3050), nie na cieľovom stroji (Jetson) a bez reálneho dekódovania streamov.
- **Prototyp beží v Pythone.** Vlastný TensorRT runtime, DeepStream a NVDEC dekodér sú **experimenty** (kap. 7.3-7.4); **nie sú súčasťou odovzdávaného prototypu** a **s nasadením sa v nich ďalej nepokračuje**.

### 9.2 Ďalšie smerovanie

1. **Dokončenie backendu na RoundaboutHD.** Prototyp ostáva v Pythone (YOLO + ByteTrack + ReID). Doplniť smer jazdy, id kamery a ISO čas, napojiť pipeline na PostgreSQL/Qdrant a cez API na dashboard, aby celý reťazec bežal z jedného miesta. Vlastný TensorRT runtime, DeepStream a NVDEC dekodér (kap. 7.3-7.4) boli experimenty overujúce škálovanie na 32 kamier - pokračovať v nich budeme len v prípade reálneho nasadenia.
2. **Vyhodnotenie pre multi-camera tracking.** Čísla z vlastného datasetu sa nedajú porovnávať s číslami z iného datasetu, preto: (a) spustiť metódu na verejnom benchmarku (AI City Challenge - multi-camera vehicle tracking) s ich protokolom a metrikami, (b) na vlastných dátach porovnať len s baseline, ktoré implementujeme sami (per-kamera ByteTrack + ReID párovanie, + kauzalita, + ILP), s metrikami IDF1/IDP/IDR, MOTA/MOTP, IDSW a fragmentáciou.
3. **Dáta.** Základom ostáva RoundaboutHD. Vlastný syntetický dataset (herný engine, napr. GTA 6) je len možnosť, nie plán - chýba prístup k render pipeline, ground truth aj dostatočne výkonný stroj. Reálnejšie cesty sú simulačné nástroje (CARLA) alebo SUMO + render, prípadne vlastné 2-4 statické kamery s manuálnou anotáciou. Ak by taký dataset vznikol, je označený ako syntetický (nikdy nie ako reálny) a doménová medzera sa meria na RoundaboutHD.
4. **Článok do Q2 časopisu** - ak výsledky vyjdú prezentovateľne, témou je multi-camera tracking (asociácia, ReID, časovo-priestorová kauzalita), nie rýchlosť spracovania videa.
---

## Príloha A - Prehľad úloh (Jira, projekt SCRUM)

| Kľúč | Úloha | Riešiteľ | Šprint | Stav | Vyriešené |
|---|---|---|---|---|---|
| SCRUM-5 | 01 - Klasifikácia značky a modelu auta (EU) | Filip Múdry | 1 | Hotovo | 11. 11. |
| SCRUM-6 | 02 - Multi-view ReID a duplikáty | Ján M. Pingyak | 1 | Hotovo | 15. 11. |
| SCRUM-7 | 03 - Ukladanie a agregácia dát (1 TB limit) | Ján M. Pingyak | 1, 2, 3 | Hotovo | 2. 12. |
| SCRUM-8 | 04 - YOLO v noci a daždi | Peter Štefanec | 1, 2 | Hotovo | 15. 11. |
| SCRUM-9 | 05 - Klasifikátor farieb a features | Adrián Urbánek | 1 | Hotovo | 11. 11. |
| SCRUM-10 | 06 - Príprava na Axis integráciu (ŠPZ) | Ján M. Pingyak | 1 | Rozpracované (zrušené) | - |
| SCRUM-11 | 07 - Príprava na detekciu presetov (PTZ) | Ján M. Pingyak | 1 | Rozpracované (zrušené) | - |
| SCRUM-12 | 08 - Počítanie obsadenosti parkovísk | Andrej Kazimir | 1 | Hotovo | 11. 11. |
| SCRUM-13 | 09 - Detekcia nehôd a podozrivého správania | Filip Múdry | 1, 2, 3 | Hotovo | 2. 12. |
| SCRUM-14 | 10 - Rozlíšenie áut s rovnakým modelom a farbou | Andrej Kazimir | 1, 2, 3 | Rozpracované | - |
| SCRUM-15 | 11 - Časová a priestorová kauzalita | Marek Kuruc | 1, 2 | Hotovo | 22. 11. |
| SCRUM-16 | 12 - Detekcia ohňa a dymu | Peter Štefanec | 1 | Hotovo | 11. 11. |
| SCRUM-17 | 13 - High-Level Architecture Diagram | Damián Prekop | 1 | Hotovo | 5. 11. |
| SCRUM-18 | 14 - Detekcia typu vozidla | Filip Múdry | 2, 3 | Hotovo | 2. 12. |
| SCRUM-19 | DEV01 - Core Video Pipeline | Ján M. Pingyak | 2, 3 | Rozpracované | - |
| SCRUM-22 | DEV03 - Počítanie áut na parkovisku | Andrej Kazimir | 2 | Hotovo | 22. 11. |
| SCRUM-23 | DEV04 - Klasifikácia farieb (HSV), časť 1 | Adrián Urbánek | 2 | Hotovo | 22. 11. |
| SCRUM-24 | DEV11 - FastAPI Server, časť 1 | Peter Štefanec | 2 | Hotovo | 22. 11. |
| SCRUM-25 | DEV12 - Interaktívna mapa (Leaflet) | Peter Štefanec | 2 | Hotovo | 22. 11. |
| SCRUM-26 | DEV13 - Vyhľadávací dashboard (frontend) | Damián Prekop | 2 | Hotovo | 22. 11. |
| SCRUM-27 | DEV14 - Export výsledkov (PDF/CSV) | - | - | Rozpracované | - |
| SCRUM-28 | DEV04 - Klasifikácia farieb (HSV), časť 2 | Adrián Urbánek | 2, 3 | Hotovo | 2. 12. |
| SCRUM-29 | DEV13* - Jednotný frontend dashboard | Damián Prekop | 2, 3 | Hotovo | 2. 12. |
| SCRUM-30 | 11* - Časová a priestorová kauzalita (revízia) | Marek Kuruc | 2, 3 | Hotovo | 2. 12. |

## Príloha B - API endpointy

| Endpoint | Popis | Zdroj |
|---|---|---|
| `GET /api/health` | stav API a Qdrantu | - |
| `GET /api/cameras` | 41 kamier, filtre stav/časť mesta | config + mock |
| `GET /api/cameras/{id}` | detail kamery | config + mock |
| `GET /api/parking` | 12 parkovísk s polygónom, kapacitou a obsadenosťou | config + mock |
| `GET /api/stats` | prejazdy dnes/za hodinu, graf 24 h, top kamery | postgres / qdrant |
| `GET /api/vehicles` | karty áut s filtrami a stránkovaním | postgres |
| `GET /api/vehicles/{id}` | detail auta - pohľady, počty | postgres |
| `GET /api/vehicles/recent` | posledné prejazdy (galéria, panel na mape) | postgres / qdrant |
| `GET /api/vehicles/{id}/track` | trasa vozidla: výskyty, segmenty, súhrn | postgres + graph |
| `GET /api/vehicle-filters` | hodnoty pre filtre (farby, typy, kamery) | postgres |
| `GET /api/graph/status` | stav cestného grafu | graph.json |
| `POST /api/search` | hľadanie podľa fotky (multipart: image, top_k, camera, from) | qdrant |
| `GET /api/search?vehicle_id=` | podobné autá k autu v DB | qdrant |
| `/media/…`, `/dashboard/…`, `/docs` | zábery, statické stránky, Swagger | disk |

## Príloha C - Zoznam obrázkov a zdrojových súborov

| Obrázok v texte | Zdrojový súbor v repozitári |
|---|---|
| `images/context.png` | `docs/architecture/context.png` |
| `images/high_level.png` | `docs/architecture/high_level.png` |
| `images/mapa.png` | `dev-dashboard/Dashboard spolu/screenshots/mapa.png` |
| `images/udalosti.png` | `dev-dashboard/Dashboard spolu/screenshots/udalosti.png` |
| `images/vyhladavanie.png` | `dev-dashboard/Dashboard spolu/screenshots/vyhladaj.png` |
| `images/trasa.png` | `dev-dashboard/Dashboard spolu/screenshots/trasa.png` |
| `images/vozidla.png` | `dev-dashboard/Dashboard spolu/screenshots/vozidla.png` |
| `images/swagger.png` | `dev-dashboard/Dashboard spolu/screenshots/swagger.png` |

## Príloha D - Skratky

| Skratka | Význam |
|---|---|
| ReID | re-identifikácia vozidla (embedding na porovnávanie) |
| PTZ | pan-tilt-zoom, otočná kamera |
| VMS / NVR | systém správy kamier / záznamník videa |
| LPR / ŠPZ | rozpoznávanie poznávacích značiek / poznávacia značka |
| TRT | NVIDIA TensorRT (akcelerácia inferencie) |
| INT8 / FP16 | číselné formáty váh modelu pri kvantizácii |
| QAT / PTQ | kvantizácia počas tréningu / po tréningu |
| NMS | potlačenie ne-maximálnych boxov |
| OSRM | Open Source Routing Machine (výpočet trasy po cestnej sieti) |
| mAP | stredná priemerná presnosť detekcie |
