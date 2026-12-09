# SCRUM-23 – klasifikácia farieb vozidiel

Prototyp používa regionálne HSV histogramy a 7 najbližších susedov s hlasovaním podľa vzdialenosti. Najviac dôkazov máme pre referenčnú príjazdovú kameru. Stred, vrch a spodok tesného výrezu hodnotíme osobitne, aby okná a tiene neprevážili nad farbou karosérie. Odtieň vážime sýtosťou a jasom. `classify_hsv(crop)` je dostupný aj bez kalibrácie a používa adaptívne HSV prahy. Obe metódy bežia na CPU.

| Hodnota `color` | Názov v rozhraní |
|---|---|
| `white` | biela |
| `silver_gray` | strieborná alebo sivá |
| `black` | čierna |
| `red` | červená |
| `blue` | modrá |
| `green` | zelená |
| `yellow_orange` | žltá alebo oranžová |
| `brown_beige` | hnedá alebo béžová |

## SCRUM-28: únik dát a hodnotenie po autách (aktualizované 25. novembra 2026)

**Pravda = farby autorov datasetu.** Od 25. 11. je správna farba výrezu RoundaboutHD farba od autorov datasetu (`Vehicle_statistic.xlsx`), nie naša AI anotácia. Nákladné autá majú farbu ťahača (vozidla, ktoré ťahá), nie nákladu za ním. Prepojenie: výrez `<číslo>_camCC_FFFFFF.jpg` je box zo `SCT_GT` kamery CC na snímke FFFFFF+1 s rovnakou veľkosťou (±1 px). Číslo SCT tracku je riadok `Number` v hárku kamery. Autorské farby sa mapujú na 8 tried; tyrkysová a viacfarebné autá nemajú triedu a vypadnú. „Jasný" výrez je odteraz ten, kde sa naša AI anotácia zhoduje s autormi. Tabuľku `data/roundabout_author_labels.csv` vytvára jednorazovo `build_author_labels.py`.

**Únik dát (data leakage)** znamená, že model testujeme na niečom, čo už videl pri tréningu. V RoundaboutHD má každé auto výrezy z viacerých kamier a snímok a to isté auto je v anotáciách dvakrát, pod `R_train_X` aj `R_test_X`. Staré `--roundabout-cv` delilo dáta podľa tohto kľúča, takže iné zábery toho istého auta mohli byť naraz v tréningu aj v teste.

**Oprava: delíme po autách.** Auto = číslo ReID spojené s globálnym ID z `Multi_CAM_Ground_Turth.txt` a s SCT trackom. `R_train_0012`, `R_test_12` a všetky kamery a uhly jedného auta sú vždy v jednom folde (`StratifiedGroupKFold`, 5 foldov, seed 0). Vyradili sme 18 pixelovo totožných kópií a 9 áut, ktoré majú u autorov na rôznych kamerách rôznu farbu (269, 560, 606, 651, 658, 683, 714, 716, 952). Zostalo 479 áut a 3 051 výrezov zo štyroch kamier. V každom folde je v tréningu asi 80 % áut (382–385) a v teste 20 % (94–97), každé auto je v teste práve raz a v žiadnom folde nie je auto naraz v tréningu aj v teste. Validačnú časť nemáme, lebo na RoundaboutHD nič neladíme (metóda a k = 7 sú pevné zo SCRUM-23). Trénujeme zo všetkých výrezov. Hodnotíme na každom výreze, na jednom najväčšom výreze na auto a hlasovaním všetkých výrezov auta.

| Regionálne HSV + 7-NN, RoundaboutHD, pravda autorov | Všetky výrezy | Jasné výrezy | Hlavná alebo druhá farba, jasné |
|---|---:|---:|---:|
| Staré delenie podľa kľúča (s únikom) | 2 716/3 051 (89,0 %) | 2 482/2 701 (91,9 %) | 2 664/2 701 (98,6 %) |
| **Delenie podľa auta (opravené)** | **2 555/3 051 (83,7 %)** | **2 369/2 701 (87,7 %)** | 2 632/2 701 (97,4 %) |
| Delenie podľa auta, jeden najväčší výrez na auto | 406/479 (84,8 %) | 374/420 (89,0 %) | 408/420 (97,1 %) |
| Delenie podľa auta, hlasovanie všetkých výrezov auta | 416/479 (86,8 %) | 382/420 (91,0 %) | 412/420 (98,1 %) |

Únik nadhodnocoval presnosť asi o 4–5 percentuálnych bodov. Aj po oprave je požiadavka 80 % splnená na všetkých aj na jasných výrezoch. Hlavná alebo druhá farba je správne v 2 881/3 051 (94,4 %). HSV + SVM v `--roundabout-cv` má s pravdou autorov 2 349/2 758 (85,2 %) jasných a 2 543/3 143 (80,9 %) všetkých správne.

**Nákladné autá.** Kategória Heavy Duty Trucks má iba 81/152 (53,3 %), hlavná alebo druhá farba 94/152 (61,8 %). Príznaky berú celý výrez vrátane nákladu, autori však označujú ťahač. Naša AI anotácia sa pri nákladiakoch často riadila nákladom (napr. autori zelená, AI biela). Ostatné kategórie: dodávky 97,1 %, MPV 90,3 %, SUV 85,0 %, pick-upy 84,6 %, malé osobné 83,5 %. Pokus (25. 11., mimo repa): z výrezu sme brali iba 70 % na prednom konci podľa smeru jazdy zo SCT stopy. Fotky nákladiakov 81 → 89/152 (58,6 %), ale po hlasovaní za auto 13 → 12 z 22, a 70 % bolo vybrané na tých istých dátach, preto to do modelu nedávame. Zhora šikmo výrez často netrafí ťahač; ďalší krok = nájsť ťahač detektorom (typ nákladiak z DEV06).

**Prečo nie „jedna snímka každých 10 sekúnd".** Pravidlo predpokladá, že za 10 s auto odíde. V RoundaboutHD je však 54 % dvojíc výrezov toho istého auta od seba 10 s a viac (4 977 z 9 169). Medián času medzi prvým a posledným výrezom auta je 45 s, lebo auto prechádza kruhovým objazdom a objaví sa na ďalšej kamere. Časové pravidlo by únik neodstránilo, delenie podľa auta áno.

**Prečo nie tréning iba z jednej snímky na auto.** Tréning iba z najväčšieho výrezu každého auta znížil presnosť z 83,7 % na 78,7 % (hlasovanie z 86,8 % na 82,3 %). Viac fotiek toho istého auta v tréningu neškodí, škodí to isté auto v tréningu aj v teste.

**Uhly a kamery.** RoundaboutHD nemá anotáciu uhla, preto pohľad odhadujeme z pomeru strán výrezu: šírka/výška pod 1,2 spredu alebo zozadu, 1,2 až 1,6 šikmo, od 1,6 z boku. Ide o približný ukazovateľ.

| Pohľad (všetky výrezy) | Kamera už videná v tréningu | Kamera nevidená v tréningu |
|---|---:|---:|
| spredu/zozadu | 610/742 (82,2 %) | 572/742 (77,1 %) |
| šikmo | 1 064/1 262 (84,3 %) | 995/1 262 (78,8 %) |
| z boku | 881/1 047 (84,1 %) | 807/1 047 (77,1 %) |
| spolu | 2 555/3 051 (83,7 %) | 2 374/3 051 (77,8 %) |

Model funguje aj z boku, rozdiel medzi pohľadmi je do 2 bodov. Jednotlivé kamery majú 83,1–84,3 %. Pri kamere, ktorú model pri tréningu nevidel (tréning na troch kamerách, test na štvrtej), klesne presnosť na 75,7–79,2 %. Nová kamera preto potrebuje vlastné overenie, prípadne kalibráciu.

**Druhá farba.** `HSVColorClassifier.color_payload(crop)` vracia `color`, `color_conf`, `color_alt` a `color_alt_conf`. Istota je podiel hlasov siedmich najbližších susedov vážených vzdialenosťou. Ak dve farby nemajú žiadny hlas, druhú určí najbližší tréningový výrez.

| Istota hlavnej farby | Výrezy | Hlavná farba správne | Hlavná alebo druhá správne |
|---|---:|---:|---:|
| 0,8 a viac | 2 279 | 2 097 (92,0 %) | 2 196 (96,4 %) |
| 0,5 až 0,8 | 703 | 439 (62,4 %) | 643 (91,5 %) |
| pod 0,5 | 69 | 19 (27,5 %) | 42 (60,9 %) |

Pri istote pod 0,8 je hlavná farba často zámena podobných farieb a druhá farba ju vo väčšine prípadov opraví. Odporúčanie pre vyhľadávanie: hľadať podľa hlavnej alebo druhej farby (`color_filter(color)` v `qdrant_color.py`) a v rozhraní zobrazovať druhú farbu, keď je istota pod 0,8.

**Slabé farby.** Presnosť po farbách (všetky výrezy, delenie podľa auta): biela 94,9 %, čierna 93,0 %, červená 92,1 %, strieborná/sivá 72,7 %, modrá 55,8 %, žltá/oranžová 53,5 %, hnedá/béžová 14,0 %, zelená 0/36. Najčastejšie zámeny sú strieborná→čierna (148), čierna→strieborná (56) a modrá→čierna (43). U autorov je len 5 zelených, 7 hnedých/béžových a 7 žltých/oranžových áut. Zelenú 7-NN nespoznal ani raz, preto ju v rozhraní netreba prezentovať ako spoľahlivú. Riešením sú ďalšie označené príklady týchto farieb.

**Demo video.** Klipy `data/videos/RoundaboutHD/kamera*_hd_1min.mp4` sú prvá minúta záznamov RoundaboutHD (900 snímok pri 15 fps). Výrezy so snímkou pod 900 sa s klipmi zhodujú (template matching 0,96 oproti 0,54 pri kontrolnej dvojici). Model `color-regional-v1.npz` tieto autá videl pri tréningu a demo by ukázalo nadhodnotený výsledok. Pre demo slúži `models/color-roundabout-demo-safe.npz`: iba RoundaboutHD, bez áut z prvej minúty (zoznam v manifeste, `demo_vehicles_excluded`), 2 616 tréningových výrezov. Na týchto nevidených autách má 419/545 výrezov správne (76,9 %). Obsahuje iba príznaky z RoundaboutHD, nie z projektových videí.

```powershell
$labels = '../../rd-research/05-color-classification/labels.csv'
python build_author_labels.py $labels ../../data/RoundaboutHD_metadata  # jednorazovo; openpyxl, remotezip, sieť
python evaluate.py $labels --vehicle-cv --output results/vehicle-cv-repeat.json
python train_model.py $labels models/color-roundabout-demo-safe.npz --demo-safe
```

Úplné čísla po kamerách, pohľadoch, kategóriách, farbách a istote sú v [vehicle-cv.json](results/vehicle-cv.json).

## Spustenie a overenie

Príkazy sa spúšťajú z priečinka `DEV04-color-classification`. Na benchmark treba mať lokálne anotácie a výrezy z R&D 05. Test úložiska vytvorí Qdrant v pamäti a overí vloženie bodu, aktualizáciu farby a filtrovanie.

```powershell
python -m pip install -r requirements.txt
python -m unittest -v test_dev04
$labels = '../../rd-research/05-color-classification/labels.csv'
python evaluate.py $labels --select --output results/selection.json
python evaluate.py $labels --calibrated-video --methods regional-hsv-knn hsv-svm hsv-adaptive --require regional-hsv-knn --output results/calibrated-video.json
python evaluate.py $labels --blocked-video-cv --require regional-hsv-knn --output results/blocked-video-cv.json
python evaluate.py $labels --leave-video-out --output results/leave-video-out.json
python evaluate.py $labels --learning-curve --output results/learning-curve.json
python evaluate.py $labels --roundabout-cv --methods hsv-svm --require hsv-svm
python evaluate.py $labels --vehicle-cv --output results/vehicle-cv.json
python evaluate.py $labels
python train_model.py $labels models/color-regional-v1.npz
python train_model.py $labels models/color-roundabout-demo-safe.npz --demo-safe
```

`--require` vráti výstupný kód `1`, ak zvolená metóda dosiahne menej než 80 % na jasných výrezoch. V Qdrante v pamäti prešiel aj zápis a spätné načítanie všetkých 430 výrezov z projektových videí vrátane filtrov podľa všetkých ôsmich hodnôt `color`.

## Výsledky z 17. novembra 2026

Čísla v tabuľke sú prepočítané 25. novembra s farbami autorov pre RoundaboutHD (projektové videá majú stále svoje anotácie). Riadok RoundaboutHD + SVM delí po autách, pôvodne delil podľa kľúča `R_train_X`/`R_test_X` a mal 2 260/2 490 (90,8 %). Ostatné riadky testujú projektové videá, RoundaboutHD v nich slúži iba na tréning, preto sa ich únik netýka.

| Hodnotenie | Metóda | Jasné výrezy | Všetky výrezy |
|---|---|---:|---:|
| Odložené tracky z kalibrovaných videí | Regionálne HSV + 7-NN | **26/28 (92,9 %)** | 99/131 (75,6 %) |
| Päť blokov v poradí trackov, medzera 5 % na každej strane testovacieho bloku | Regionálne HSV + 7-NN | **100/110 (90,9 %)** | 330/430 (76,7 %) |
| Celé vynechané video, tréning na ostatných videách a RoundaboutHD | Regionálne HSV + 7-NN | 61/110 (55,5 %) | 198/430 (46,0 %) |
| Rovnaké odložené tracky | HSV histogram + SVM | 22/28 (78,6 %) | 88/131 (67,2 %) |
| Rovnaké odložené tracky | Adaptívne HSV prahy | 18/28 (64,3 %) | 61/131 (46,6 %) |
| RoundaboutHD, päť foldov oddelených po autách, pravda autorov | HSV histogram + SVM | 2 349/2 758 (85,2 %) | 2 543/3 143 (80,9 %) |
| Samostatné projektové videá | Pevné HSV prahy | 42/110 (38,2 %) | 131/430 (30,5 %) |
| Samostatné projektové videá | Adaptívne HSV prahy | 72/110 (65,5 %) | 198/430 (46,0 %) |
| Samostatné projektové videá, tréning výlučne na RoundaboutHD | HSV histogram + SVM | 54/110 (49,1 %) | 186/430 (43,3 %) |

Pri kalibrovanom teste sa každé video rozdelilo podľa číselného ID tracku. Prvých 60 % (257 trackov) spolu s RoundaboutHD tvorilo tréning, ďalších 10 % tvorilo medzeru a posledných 30 % (131 trackov) odložený test. Metóda bola vybraná v dvoch časovo oddelených validáciách na kalibračnej časti. Tréning a test nemali žiadne pixelovo totožné výrezy. Track ID je približný ukazovateľ poradia. Fragmentácia trackov a opätovný prejazd auta môžu vytvoriť závislosť medzi časťami. Kalibrovaný variant na CPU dosiahol medián 2,36 ms a p95 3,03 ms na výrez. Výsledky po videách sú diaľnica 3/3 a príjazd 23/25. PTZ súbor v odloženej časti nemá jasné výrezy.

Výsledok 26/28 má nominálny 95 % Wilsonov interval 77,4–98,0 %. Celé videá boli použité v skorších porovnaniach, až potom sme zvolili rozdelenie 60/10/30. Ide preto o retrospektívnu exploratívnu validáciu kalibrácie. Úplne čerstvé video poskytne ďalšie nezávislé overenie.

Bloková validácia má 95 % Wilsonov interval 84,1–95,0 %. Aj táto vzorka už bola použitá pri vývoji. Crop-level interval navyše nezohľadňuje závislosť spoločnej kamery a možnej identity auta. Výsledok pri úplne vynechanom videu má interval 46,1–64,4 % a ukazuje potrebu kalibrácie konkrétneho zdroja.

Kalibračný výber `--select` porovná pevné a adaptívne HSV pravidlá, jednoduché a regionálne príznaky so SVM, 7-NN a logistickou regresiou, použitie RoundaboutHD a váhy lokálnych príkladov 1 alebo 4. Zafixovaný regionálny variant s RoundaboutHD mal na dvoch vývojových foldoch 25/28 jasných a 80/129 všetkých správne. Lokálne SVM s jednoduchým histogramom malo tiež 25/28 jasných a 99/129 všetkých správne. Ide teda o viacero silných vývojových kandidátov. Lokálna kalibrácia obsahuje iba jeden zelený, jeden hnedý/béžový a dva žlté/oranžové tracky. RoundaboutHD dodáva podstatnú časť tréningových príkladov týchto tried, preto uchovávame zafixovaný regionálny variant a zverejňujeme aj abláciu bez RoundaboutHD. V kontrolných behoch `--select` zopakoval kNN, SVM a HSV kandidátov presne. Dva kandidáti s logistickou regresiou a RoundaboutHD sa líšili o jeden výrez. Príčina odchýlky zostáva nepotvrdená, možným vysvetlením je numerika viacvláknového výpočtu. Zafixovaný model sa v kontrolných behoch zopakoval presne. Aktuálne výsledky odloženej časti už slúžia na vykázanie vývoja, ďalší výber vyžaduje novú validačnú vzorku.

Krivka rozsahu kalibrácie je popisné meranie na tej istej pozorovanej vzorke. Pri 0, 63, 128 a 257 kalibračných trackoch dosiahla metóda postupne 14/28, 19/28, 24/28 a 26/28 jasných správne. Počet potrebných trackov pre novú kameru treba určiť samostatným meraním.

Jasný výrez má v existujúcich AI anotáciách dobrú kvalitu, vysokú istotu a zhodu 2/2. Z hodnotenia projektových videí sú vylúčené `data/crops`, pretože pochádzajú z RoundaboutHD. V odloženom teste chýba jasná zelená a hnedá/béžová. Funkčný test ôsmich tried používa samostatný klasifikátor natrénovaný na syntetických vzorkách. Presnosť uloženého NPZ na zelenej a hnedej/béžovej zostáva neoverená. Pri nezvyčajných jednoliatych syntetických obrázkoch uložený model dáva aj nesprávne farby, čo ukazuje závislosť od domény výrezov vozidiel.

Zo 110 jasných výrezov patrí 101 príjazdu a 9 diaľnici. Príjazd má 91/101 správne v blokovej validácii a 23/25 v odloženej časti, diaľnica 9/9 v blokovej validácii. Diaľnica má iba deväť jasných príkladov, takže jej výsledok je podložený malou vzorkou. PTZ má nula jasných príkladov a jeho presnosť farieb ostáva neoverená. Manifest modelu preto eviduje zdroje použité pri kalibrácii ako `calibration_input_sources`. Pre novú kameru a zábery z Pezinka treba samostatné overenie.

| Farba | Jasné v 60/10/30 teste | Jasné v blokovej validácii |
|---|---:|---:|
| biela | 7 | 35 |
| strieborná/sivá | 10 | 34 |
| čierna | 3 | 9 |
| červená | 2 | 11 |
| modrá | 5 | 16 |
| zelená | 0 | 1 |
| žltá/oranžová | 1 | 4 |
| hnedá/béžová | 0 | 0 |

JSON v `results/` uchováva výsledky po farbách a zdrojoch, presné kľúče rozdelení, hashe vstupov a kódu a verzie prostredia. Lokálne NPZ sa použilo pri opakovaní skóre 26/28 a pri skutočnom CLI zápise do diskového Qdrantu.

Uložené predikcie R&D pre MobileNetV3-Small obsahovali 90/110 (81,8 %) na rovnakých projektových videách. Čerstvý tréning s pevným seedom dal 64/110 (58,2 %). Výsledok nad 80 % sa pri opakovaní nepotvrdil.

## Doplnkový test 60/20/20

Spustenie z priečinka DEV04. Pre nový beh zvoľ nový výstupný súbor.

```powershell
python benchmark_mixed_split.py ../../rd-research/05-color-classification/labels.csv --output results/mixed-stratified-split-repeat.json
```

V oboch zdrojoch sme samostatne vytvorili päť skupinových foldov so stratifikáciou podľa farieb. Tri foldy tvorili tréning, jeden validáciu a jeden test. V RoundaboutHD sme 18 pixelovo totožných kópií vyradili, farbu brali od autorov datasetu a všetky zábery jedného auta (číslo ReID spojené s globálnym ID) držali spolu. Projektové výrezy sme po jednotlivých videách zoskupili po desiatich trackoch v poradí ich ID. Kontrola potvrdila nulový prekryv skupín aj pixelovo totožných výrezov medzi časťami. Skutočné počty pre tréning, validáciu a test boli 1 884 / 619 / 640 pre RoundaboutHD a 256 / 84 / 90 pre projektové videá.

Rovnaké regionálne HSV + 7-NN s pridanými projektovými dátami malo na projektovej validácii 61/84 oproti 41/84 pre tréning iba na RoundaboutHD. Na projektovom teste vyšlo 70/90 oproti 47/90 celkovo a 25/28 oproti 18/28 na jasných výrezoch. Na teste RoundaboutHD vyšlo 520/640 s projektovými dátami a 522/640 bez nich. Výsledky aj členstvo skupín sú v [mixed-stratified-split.json](results/mixed-stratified-split.json).

Projektový test obsahuje príjazd a diaľnicu. Jasná zelená má jeden príklad, žltá/oranžová a hnedá/béžová žiadny. Poradie trackov približuje čas a rôzne tracky môžu patriť rovnakému autu. Tento doplnkový test na známych zdrojoch meria prínos pridania projektových výrezov. Overenie nového zdroja pokrýva samostatný test s vynechaným videom.

## Napojenie DEV01

Pri zápise nového bodu sa k existujúcim metadátam pridá `color`, `color_conf`, `color_alt` a `color_alt_conf`. DEV01 dodá kolekciu, ID, embedding a najväčší kvalitný tesný výrez z tracku. Model sa natrénuje samostatným príkazom a pri štarte pipeline sa načíta uložený NPZ. Artefakt obsahuje maticu HSV príznakov, triedy, verziu príznakov a pôvod tréningových dát. Obslužný kód používa `numpy.load(..., allow_pickle=False)` a nevyžaduje pôvodné tréningové obrázky.

```python
from qdrant_client.models import PointStruct
from pathlib import Path
from color_classifier import HSVColorClassifier
from qdrant_color import color_filter, vehicle_payload

classifier = HSVColorClassifier.load(Path("models/color-roundabout-demo-safe.npz"))
payload = vehicle_payload(metadata, tight_bgr_crop, classify=classifier.color_payload)
client.upsert(collection_name, [PointStruct(id=point_id, vector=embedding, payload=payload)], wait=True)

# vyhľadanie modrých áut: hlavná alebo druhá farba; include_secondary=False iba hlavná
records, _ = client.scroll(collection_name, scroll_filter=color_filter("blue"))
```

`classify=classifier.classify` zapíše iba `color`, ako doteraz.

Už existujúci bod v lokálnom Qdrante možno aktualizovať aj priamo. Overený príkaz zachová embedding a ostatné metadáta, zmení len farebné polia. S `--model` zapíše hlavnú aj druhú farbu a vypíše ich, s `--fallback-hsv` iba `color`. Parameter `--db-path` smeruje na existujúcu databázu lokálneho klienta Qdrant.

```powershell
python qdrant_color.py --model models/color-regional-v1.npz --db-path ./qdrant_demo --collection vehicles --point-id 42 ./vyrez.jpg
```

Verejný R&D príklad na `aa4439a` zapisuje `vehicles_reid` a `vehicles_dashboard`. `generate_html.py` číta `vehicles_dashboard`. Farbu treba doplniť pri oboch bežných zápisoch. Pri nezmenenom najlepšom zábere treba do nového dashboard payloadu preniesť jeho doterajšiu farbu. Pri novom najlepšom zábere sa prepočíta na tesnom `crop_reid`. Širší `frame_path` používa padding a pomer 4:3, pre klasifikáciu slúži tesný výrez. V aktuálnom DEV01 je zatiaľ iba prázdny README. [Príklad zapisovača](https://github.com/2026-FlowSight/.github/blob/aa4439a0b74af0877aa682f43f7beb58eef9e1b6/rd-research/02-multi-view-reid/detection_reid_rewrite.py#L117)

API vyžaduje explicitný `classify` a CLI vyžaduje `--model`. Experimentálny prahový variant sa dá zvoliť cez `--fallback-hsv` a na projektových videách dosahuje 65,5 %.

## Kalibrácia novej kamery

Na mieste zbierať reprezentatívne tesné výrezy z viacerých časov a svetelných podmienok, po jednom najlepšom výreze z vozidla. Ručne označiť farbu aj čitateľnosť, zachovať zastúpenie všetkých požadovaných farieb a oddeliť kalibráciu od čerstvého akceptačného videa. Kalibráciu vykonať lokálne, uložiť NPZ a na novom videu uviesť presnosť, podporu po farbách a interval neistoty. Rozsah kalibrácie určuje výsledok tohto overenia. Zábery a výrezy Pezinka zostávajú v prostredí povolenom dohodou s mestom.

## Pôvod datasetu a modelu

Archív University of Bath označuje `RoundaboutHD.zip` licenciou MIT a DOI `10.15125/BATH-01574`. Lokálny model zaznamenáva tento zdroj vo svojom manifeste. Pri distribúcii odvodených artefaktov zachovať relevantné licenčné a autorské oznámenia a citáciu datasetu. Model je aktuálne vytvorený v lokálne ignorovanom priečinku `models/`. [Archív datasetu](https://researchdata.bath.ac.uk/1574/) · [Pôvodný repozitár a citácia](https://github.com/siri-rouser/RoundaboutHD)
