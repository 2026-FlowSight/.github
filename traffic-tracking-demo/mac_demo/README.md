# Dve kamery, rovnaké auto

Lokálny test projektu [regob/vehicle_mtmc](https://github.com/regob/vehicle_mtmc) na Apple Silicon. Vstup je prvých 120 s kamier **c006 a c009**, validačná scéna **S02** z [CityFlowV2](https://www.aicitychallenge.org/2022-track1-download/). Na spracovanie berieme každú druhú pôvodnú snímku pri 10 fps, takže každý klip má 600 snímok pri 5 fps. Obe kamery zaberajú časť križovatky [Dodge Street × Century Drive v Dubuque](https://www.openstreetmap.org/?mlat=42.491916&mlon=-90.723723#map=18/42.491916/-90.723723). Na [mape z datasetu](data/metadata/cam_loc/S02.png) je približné umiestnenie aj smer oboch záberov; podľa priloženého ReadMe archív neobsahuje presné GPS jednotlivých kamier.

Používame ľahší YOLOv5s, ByteTrack a autorov predtrénovaný ResNet50 na porovnávanie vzhľadu áut. Detekcia a sledovanie v každom zábere bežia na CPU; ResNet beží cez MPS, ak ho Mac podporuje. Spojenie medzi kamerami používa vzhľad a časové obmedzenia z pôvodnej konfigurácie S02. Lokálne opravy sú v `patches/`. Anotácie sa čítajú až pri vyhodnotení.

Na M2 Pro trval výpočet **248,66 s**. Z 71 anotovaných vozidiel viditeľných v oboch klipoch tracker správne spojil **33 (46,5 %)**. Predikoval 60 spoločných ID: 33 správnych, 5 nesprávnych a 22, ktorým chýbali dostatočné zhody s anotáciami na overenie. Základné IDF1 je 41,1 %; po odfiltrovaní predikcií bez priestorovej zhody s anotáciou 73,9 %. Ide o výsledky tohto výrezu a tejto konfigurácie.

## Spustenie v pripravenom priečinku

Z koreňového priečinka projektu:

```bash
.venv/bin/python -u mac_demo/run_demo.py
.venv/bin/python mac_demo/score.py
.venv/bin/python mac_demo/preview.py
```

`run_demo.py --cpu` vypne MPS; `--smoke` spracuje iba prvých 100 snímok z každého záberu a uloží ich zvlášť. `preview.py --id 42` vie vybrať konkrétne overené ID (42 je iba príklad).

## Beh na štyroch kamerách

Prvé dve minúty z každej kamery `c006` až `c009` spracuje rovnaký detektor, ByteTrack a model vzhľadu. Párovanie používa spoločný čas s posunmi CityFlow. Režim po opustení záberu pracuje s rovnakými stopami a povoľuje spoločné ID v ďalšej kamere až po skončení predošlej stopy.

```bash
.venv/bin/python mac_demo/prepare.py --all-cameras
.venv/bin/python -u mac_demo/run_demo.py --all-cameras
.venv/bin/python mac_demo/score.py --all-cameras
.venv/bin/python mac_demo/match_lanes.py --all-cameras --handoff
.venv/bin/python mac_demo/score.py --all-cameras --results-dir mac_demo/run_four_handoff
.venv/bin/python mac_demo/dashboard/export_data.py
```

Počty sú v `run_four/metrics.json` a `run_four_handoff/metrics.json`. Správne prepojené auto má rovnaké potvrdené anotované ID vo všetkých kamerách, kde mu model priradil spoločné ID. Započítava sa raz. Dashboard ukazuje aj počet áut, pri ktorých model spojil všetky štyri zábery, a výsledok kontroly jednotlivých prechodov v režime po opustení záberu.

## Pamäť vzhľadu a krátke výpadky

Potvrdená stopa môže pokračovať cez slabšiu detekciu, keď súhlasí poloha predpovedaná trackerom aj vzhľad z posledných spoľahlivých záberov. Na porovnanie medzi kamerami sa použije až 12 výrezov z rôznych častí stopy spolu s jej priemerným vektorom. Časové a smerové obmedzenia kamier platia aj v tomto režime.

```bash
.venv/bin/python -u mac_demo/run_demo.py --all-cameras --continuity
.venv/bin/python mac_demo/score.py --all-cameras --results-dir mac_demo/run_four_continuity
.venv/bin/python mac_demo/match_lanes.py --all-cameras --continuity --handoff
.venv/bin/python mac_demo/score.py --all-cameras --results-dir mac_demo/run_four_continuity_handoff
.venv/bin/python mac_demo/dashboard/export_data.py
```

Dashboard dopĺňa prerušovaný odhad medzi dvoma blízkymi pozorovaniami toho istého ID v jednej kamere. Pri 5 snímkach za sekundu doplní najviac štyri chýbajúce snímky. Vyhodnotenie používa pozorované rámčeky.

## Ďalšie miesta v Dubuque

- **S01** používa všetkých päť kamier `c001` až `c005` na Northwest Arterial × John F. Kennedy Road. Spoločný dvojminútový výrez začína v čase 2,235 s podľa časových posunov CityFlowV2.
- **S05** používa dvojminútové úseky a súvislý úsek 0:00–6:22,4 z kamier `c025` až `c028` na dvoch križovatkách University Avenue. V dashboarde medzi nimi prepína pole **Úsek**.

Obe miesta používajú rovnaké váhy a pamäť vzhľadu ako S02. Na S01 platí časové okno z existujúcej konfigurácie. Na S05 model povoľuje do 20 s pri kamerách na jednej križovatke a do 80 s medzi križovatkami. Smerové pravidlá pre pruhy Dodge Street sa používajú na S02.

Na zopakovanie behov z koreňového priečinka projektu:

```bash
for scene in S01 S05; do
    run="mac_demo/run_$(echo "$scene" | tr '[:upper:]' '[:lower:]')_continuity"
    .venv/bin/python mac_demo/prepare.py --scene "$scene"
    .venv/bin/python -u mac_demo/run_demo.py --scene "$scene"
    .venv/bin/python mac_demo/score.py --scene "$scene"
    .venv/bin/python mac_demo/match_lanes.py --scene "$scene" --handoff
    .venv/bin/python mac_demo/score.py --scene "$scene" --results-dir "${run}_handoff"
    .venv/bin/python mac_demo/dashboard/export_data.py --scene "$scene"
done
```

Vyhodnotenia sú v `metrics.json` v priečinkoch jednotlivých behov. Prepínač **Miesto** na dashboarde otvorí príslušné klipy, anotácie, výsledky a mapu.

Na **S05** pokrývajú c027 a c026 západný a východný úsek University Avenue. Režim **Trasa University Avenue** odhadne smer pri výjazde a vjazde z kalibrácie oboch kamier. Kandidát získa prednosť, keď súhlasí smer, čas presunu a viac záberov auta a keď má jasný náskok na oboch kamerách. Časovú preferenciu pre každý smer kalibrujeme z prejazdov po druhej minúte. Anotácie z prvých dvoch minút používame na vyhodnotenie.

```bash
.venv/bin/python mac_demo/university_route.py
.venv/bin/python mac_demo/match_lanes.py --scene S05 --handoff --university-route
.venv/bin/python mac_demo/score.py --scene S05 --results-dir mac_demo/run_s05_continuity_university
.venv/bin/python mac_demo/dashboard/export_data.py --scene S05
```

Režim **Vjazdy, výjazdy a pohyb** navyše porovnáva, či pozorovaný smer výjazdu a vjazdu umožňuje prejazd medzi kamerami. Na c028 rozlišuje ramená University Avenue a Grandview Avenue podľa mapy a kalibrovaných bodov stopy. Prejazdy priamo po Grandview zostávajú v dashboarde pod **Prejazdy iba na c028**. Pri neurčenom ramene sa použijú ostatné signály párovania. Zo sledovania vyradí stopy, pri ktorých auto stojí dlhšie než 60 sekúnd a počas pozorovania sa výrazne nepohne.

```bash
.venv/bin/python mac_demo/match_lanes.py --scene S05 --handoff --s05-movements
.venv/bin/python mac_demo/score.py --scene S05 --results-dir mac_demo/run_s05_continuity_movements
.venv/bin/python mac_demo/dashboard/export_data.py --scene S05
```

Režim **Súvislé sledovanie** porovnáva obraz na rovnakom mieste v rôznych časoch a odfiltruje stojace autá aj po zmene ID. Pri krátkom výpadku spája stopy podľa vzhľadu a pohybu. Prerušovaný rámček ukazuje odhad medzi dvoma pozorovaniami alebo krátke pokračovanie podľa pohybu v obraze. Skóre vychádza z potvrdených detekcií. Prechod z c028 vyžaduje pozorovaný výjazd na východ.

```bash
.venv/bin/python mac_demo/match_lanes.py --scene S05 --handoff --s05-tracking
.venv/bin/python mac_demo/score.py --scene S05 --results-dir mac_demo/run_s05_continuity_tracking
.venv/bin/python mac_demo/dashboard/export_data.py --scene S05
```

Pre úsek 2:00–4:00 pridaj `--start 120` pri príprave, spustení modelu, kalibrácii času prejazdu, párovaní, skórovaní a exporte. Skóruj priečinok `mac_demo/run_s05_120_continuity_tracking`. Čas prejazdu sa pre tento úsek kalibruje z áut, ktoré sa v štvorici kamier prvýkrát objavili od 4:00.

Pre spoločný súvislý úsek pridaj `--duration 382.4` pri príprave, spustení modelu, párovaní, skórovaní a exporte. Skóruj priečinok `mac_demo/run_s05_0_1912f_continuity_tracking`. Pred párovaním skopíruj `university_avenue.json` z `mac_demo/data/S05_120` do `mac_demo/data/S05_0_1912f`. Vyhodnotenie tohto behu zahŕňa aj časť úseku použitého na kalibráciu času prejazdu.

Režim **Pamäť medzi c025 a c026** pridáva párovanie v oboch smeroch podľa posledných pohľadov na vozidlo, farby, tvaru a očakávaného času prejazdu. Projekcie vozovky zarovnáva z neoznačených stôp prvých dvoch minút. Rámček môže pokračovať podľa pohybu v obraze aj pri zmene mierky počas odbočenia.

```bash
.venv/bin/python mac_demo/match_lanes.py --scene S05 --duration 382.4 --handoff --s05-pair-memory
.venv/bin/python mac_demo/score.py --scene S05 --duration 382.4 --results-dir mac_demo/run_s05_0_1912f_continuity_pair_memory
.venv/bin/python mac_demo/dashboard/export_data.py --scene S05 --duration 382.4
```

Videá dlhého úseku pripraví `build_dashboard.py` z archívu do `mac_demo/data/S05_0_1912f` alebo ich načíta z existujúceho pripraveného priečinka.

## Párovanie podľa smeru jazdy

Spodný stred detekcie premietame pomocou kalibrácie na cestu. Z opakovaného pohybu v severnej alebo južnej časti Dodge Street odhadneme smer na západ alebo na východ. Na západ je prirodzené poradie `c006 → c009`, na východ `c009 → c006`. Pri spoľahlivo určených smeroch vyradíme opačný smer alebo obrátené poradie kamier. Pri nejasnej stope, napríklad pri odbočovaní na križovatke, rozhoduje pôvodná zhoda vzhľadu a času.

Stačia uložené `mot.pkl` zo základného behu. Anotácie sa použijú až v druhom príkaze:

```bash
.venv/bin/python mac_demo/match_lanes.py
.venv/bin/python mac_demo/score.py --results-dir mac_demo/run_lanes
.venv/bin/python mac_demo/dashboard/export_data.py
```

Výsledky sú v `run_lanes/` a v prepínači **Párovanie** na dashboarde. Na rovnakom výreze pribudlo jedno správne spojenie (33 → 34 zo 71), potvrdené chyby klesli z piatich na jednu a neoverené spojenia z 22 na 19. Geometria cesty a poradie kamier sú nastavené pre scénu S02.

V režime **Po opustení záberu** môže sledované ID prejsť na druhú kameru až po skončení poslednej snímky prvej kamery na spoločnej časovej osi. Ak je auto v oboch záberoch počas krátkeho prekryvu do 1,5 sekundy, skoršie detekcie v druhej kamere majú vlastné ID a spoločné ID sa pridelí iba neskorším snímkam. Na prechod potrebuje druhá stopa aspoň päť pozorovaní po tomto čase.

```bash
.venv/bin/python mac_demo/match_lanes.py --handoff
.venv/bin/python mac_demo/score.py --results-dir mac_demo/run_handoff
.venv/bin/python mac_demo/dashboard/export_data.py
```

Výsledok na rovnakých klipoch je 35 správnych spojení zo 71 anotovaných áut, jedna potvrdená chyba a 18 neoverených spojení. Počas prehrávania prepínač **Po opustení záberu** používa tieto výsledky z `run_handoff/`.

## Výstupy

- `run/metrics.json`: počet správnych, nesprávnych a neoverených spojení, pokrytie áut viditeľných na oboch kamerách a IDF1.
- `run/cross_camera_links.csv`: predikované spoločné ID, časy v oboch záberoch, ID podľa anotácií a výsledok kontroly.
- `run/0_c006/mtmc.csv` a `run/1_c009/mtmc.csv`: všetky predikované pozorovania. Číslo snímku začína od nuly.
- `preview.py` vygeneruje lokálnu video ukážku, v ktorej má jedno auto rovnaké ID v oboch záberoch.
- `run/observed_segments.geojson`: približné pozorované body auta z ukážky. Vznikli projekciou spodného stredu detekcie pomocou kalibrácie CityFlow. Medzery sú ponechané a presnosť zemepisnej polohy sme nemerali. Tento súbor neobsahuje presné montážne pozície kamier ani trasu mimo záberov.

Pri skórovaní spárujeme obdĺžniky predikcie s anotáciou v rámci tej istej kamery a snímky pri IoU ≥ 0,5. Predikovanému ID v každej kamere priradíme anotované ID, ak má aspoň tri spárované snímky a tvorí väčšinu jeho spárovaných snímok. Ak sa obe anotované ID zhodujú, spojenie je správne. Ak sa líšia, spojenie je nesprávne. Ak jednu stranu nemožno spoľahlivo overiť, výsledok je neoverený. Úplné IDF1 ráta aj predikcie bez anotácie; druhý údaj v JSON ich priestorovo odfiltruje, pretože CityFlow anotuje iba vozidlá, ktoré prešli viacerými kamerami.

## Príprava od začiatku

Príkazy na inštaláciu trackera, prípravu dát z oficiálneho archívu a stiahnutie váh sú v [hlavnom návode](../README.md). Po príprave môžeš zopakovať ktorýkoľvek z vyššie uvedených režimov.
