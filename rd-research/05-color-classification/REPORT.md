# R&D 05 – Klasifikátor farieb a features auta (SCRUM-9)

Autor: Adrián Urbánek · november 2026 · kód v tomto priečinku, všetko sa dá spustiť znova (postup na konci)

## Oprava SCRUM-28 (25. 11. 2026): únik dát, nové čísla

**Čo bolo zle:** to isté auto z RoundaboutHD je v dátach pod dvoma kľúčmi (`R_train_0053` aj `R_test_0053`). Pri delení po kľúčoch sa 298 z 501 áut dostalo naraz do tréningu aj testu, takže CV bolo nadhodnotené. Podobne susedné tracky toho istého auta v našich videách.

**Oprava v `compare.py`:** identita auta = číslo za prefixom (`vehicle`), delenie po autách (StratifiedGroupKFold, 5 častí, seed 0). Vyradených 18 pixelovo rovnakých kópií a 8 áut s dvomi farbami v anotácii (290, 333, 444, 474, 606, 708, 749, 750). Naše videá delené po blokoch 10 susedných trackov (`track_block`). Z testu na našich videách vyradených 45 výrezov odvodených z RoundaboutHD. Dáta: 3 233 výrezov pod 815 kľúčmi → 3 152 výrezov z 501 áut; naše videá 475 → 430 výrezov, jasné 117 → 102. Prepočítaných všetkých 19 metód (`py -3 compare.py --set c8`), staré výsledky sú v `results/pred_scrum28/`.

| Metóda | CV presnosť | CV makro-F1 | len RoundaboutHD → naše | mixed (s tréningom) | jasné, mixed |
|---|---|---|---|---|---|
| `mnv3l` | 93,2 → 89,4 % | 0,869 → 0,733 | 69,1 → 59,3 % | 87,4 → 88,1 % | 116/117 → 102/102 |
| `mnv3s` | 92,0 → 89,0 % | 0,859 → 0,684 | 66,1 → 55,6 % | 84,6 → 85,3 % | 114/117 → 97/102 (95,1 %) |
| `hist_xgb` | 86,1 → 81,8 % | 0,744 → 0,622 | 48,8 → 46,3 % | 78,1 → 80,9 % | 104/117 → 97/102 |
| `hist_knn` | 84,7 → 79,1 % | 0,721 → 0,562 | 50,7 → 48,4 % | 81,3 → 79,3 % | 109/117 → 96/102 |

**Čo to znamená:** CV kleslo o 3–6 bodov a makro-F1 o 0,1–0,2, to bol únik. Na našich videách (mixed) sa výsledok takmer nezmenil a poradie metód ostáva, `mnv3s` je stále rozumná voľba a DEV10 cieľ ≥ 80 % na jasných farbách platí (95,1 %). Pre produkčný klasifikátor platí DEV04 (`dev-backend/DEV04-color-classification`, IMPLEMENTATION.md, časť SCRUM-28), tento report je výskum. Od 25. 11. DEV04 hodnotí RoundaboutHD voči farbám autorov datasetu (`Vehicle_statistic.xlsx`, nákladiaky podľa farby ťahača), kým `compare.py` tu stále používa naše AI anotácie z `labels.csv`, preto čísla nie sú priamo porovnateľné.

**Pozor:** čísla v TL;DR a v sekciách nižšie sú **pôvodné, pred opravou**. Staré čísla sú aj v prezentácii a dokumente R&D 05 z 3.–4. 11. a na 2. slajde prezentácie `FlowSight_SCRUM-23_vysledky.pptx` (DEV04). Aktuálne čísla: `results/metrics_c8.json`.

## TL;DR

- **Odporúčaná metóda: `mnv3s`** = MobileNetV3-Small (0,06 GFLOPs) doučená na 128 px výrezoch. Beží **len na CPU**, `get_color(crop)` trvá **6,6 ms (median), 7,5 ms (p95)** vrátane prepínača noci, teda ~7× pod limitom 50 ms z DEV12 (na 1 vlákne 5,6 ms). Model má 6,3 MB a potrebuje `torch` (CPU verzia). **Záloha bez torch:** `hist_knn` (histogram HSV + Lab + kNN, 1,4 ms, 3,9 MB), prepne sa príkazom `python color.py --train hist_knn`. Kód: [color.py](color.py).
- **Presnosť:** na našich kamerách (model trénovaný na RoundaboutHD + 4/5 našich výrezov, test na zvyšnej 1/5) **84,6 %** (95 % CI 81,3–87,6 %) na všetkých 475 výrezoch a **97,4 %** (CI 94,0–100 %) na „jasných“ farbách (2/2 anotátori, vysoká istota, dobrá kvalita; n = 117). **DEV10 cieľ ≥ 80 % je splnený.**
- **Najpresnejšia vs. najrýchlejšia:** najpresnejšia je `mnv3l` (MobileNetV3-Large: CV 93,2 %, mixed 87,4 %, 8,9 ms na CPU), najrýchlejšie sú pravidlové metódy (0,3–0,5 ms), ale majú len 33–50 % presnosť, takže sú nepoužiteľné. Z použiteľných je najrýchlejší `hist_svm_ns` (0,5 ms, mixed 76,2 %). Vyberám `mnv3s`: oproti `hist_knn` má jasne lepšie CV makro-F1 (intervaly sa neprekrývajú: 0,811–0,896 vs. 0,665–0,765) a cross-domain (66 % vs. 51 %), v mixed je +3,3 pp (v rámci šumu). `mnv3l` pridáva ďalších +2,8 pp v mixed za ~3 ms navyše; tiež v rámci šumu, preto nevyberám, ale je to voľba, ak bude treba viac presnosti. **Pôvodne som odporúčal `hist_knn`, lebo som CNN pokladal za príliš ťažké na CPU; meranie to vyvrátilo.**
- **Hlavné zistenie: doménový posun.** Model trénovaný len na RoundaboutHD má na našich videách 66 % (`mnv3s`) alebo 51 % (`hist_knn`), strieborná a čierna sa menia na modrú a bielu: naše kamery majú modrý nádych. Nová kamera teda **potrebuje pár stoviek označených výrezov**. RoundaboutHD pomáha: `mnv3s` mixed 84,6 % vs. len naše výrezy 77,1 %, `hist_knn` hlavne zriedkavým farbám (makro-F1 0,67 vs. 0,57).
- **Dve opravy, ktoré fungovali:** (1) bez `StandardScaler` je SVM v mixed teste o 22 pp lepšie v makro-F1 (0,46 → 0,68), (2) agregácia farby cez track dáva +3 pp pri `hist_knn` (84,7 → 88,0 %) a +1,1 pp pri `mnv3s` (92,0 → 93,1 %). Vyváženie bielej podľa cesty **nepomohlo** (pri `hist_knn` v mixed teste zhoršilo 81,3 → 75,8 %).
- **Kategórie:** 8 farieb (white, silver_gray, black, red, blue, green, yellow_orange, brown_beige) + `unknown` (noc, IR, malý výrez, istota < 0,5) + druhá najpravdepodobnejšia farba. Zriedkavé farby (zelená, hnedá/béžová: v našich videách po 3 výrezoch) sa **nedajú spoľahlivo overiť**. `mnv3s` dáva `unknown` (istota < 0,5) pri 13,5 % všetkých výrezov (pri jasných 4,3 %), pri `hist_knn` je to ~4 %.
- **Noc:** prepínač podľa jasu okraja výrezu a snímky chytil 7/8 nočných výrezov a 0/433 denných omylom. Nočná farba sa nehlási (ako to robia Axis, Hikvision, Dahua).
- **Čo ďalej:** ručne skontrolovať ~100 anotácií, označiť vzorku z kamier v Pezinku, napojiť `color_payload()` do DEV10 (sekcia 11), prípadne zmerať latenciu na stanici v Pezinku (`python color.py`). Nič nie je pushnuté do gitu.

---

## 1. Čo bolo treba zistiť

Zadanie ([README.md](README.md)) chce **funkciu `get_color(crop)` a porovnanie metód**, odpovede na otázku *ktorá metóda je najpresnejšia a ktorá najrýchlejšia*, odporúčanie, **aké kategórie farieb** používať, a prehľad, **čo iné sa dá o aute z výrezu povedať** (features pre identifikáciu a vyhľadávanie v DB). Nadväzujúce dev úlohy:

- **DEV10** – farba do Qdrant payloadu, 8 a viac kategórií, ≥ 80 % správne na jasných farbách,
- **DEV12** – celé spracovanie výrezu do 50 ms.
- **Pokyn kapitána (2. 11.)**: riešenie **nesmie byť výpočtovo náročné a musí bežať na CPU**. Preto vyberám len z metód, ktoré na CPU stihnú výrez za pár ms. Pôvodne som predpokladal, že CNN a CLIP sú na to príliš ťažké. Meranie na CPU ukázalo, že MobileNetV3-Small trvá ~6 ms (CLIP 65 ms), takže je medzi kandidátmi a nakoniec je aj vybraný (sekcia 7).

Pri každom rozhodnutí nižšie uvádzam **aké iné možnosti existujú a prečo sme vybrali práve túto**.

## 2. Ako to robia iné systémy (prax)

| Systém | Počet farieb | Poznámka |
|---|---|---|
| Axis (Scene Metadata, AXIS OS 11.1+) | 7 (white, gray, black, red, blue, green, yellow) + likelihood | farba priamo z kamery (ARTPEC-8/CV25), „za optimálnych podmienok“ |
| Milestone XProtect (metadata search) | 8 pre vozidlá (beige, black, blue, gray, green, red, white, yellow) | ľubovoľnú hlásenú farbu namapuje na najbližšiu z pevného zoznamu |
| Intel OpenVINO barrier-0039/0042 | 7 | priemerná presnosť 81–83 %, gray→white 17 %, yellow len 54 % |
| PaddleDetection PP-Vehicle (VeRi) | 10 | **pod istotou 0.5 vráti „Unknown“**, 7 ms na T4 |
| NVIDIA DeepStream (sample) | 12 | ResNet18 ako sekundárny klasifikátor za detektorom a trackerom |
| Hikvision ANPR kamery | 11 (bez silver) | „recognizable at daytime only“ |
| Dahua ANPR kamery | 11–12 (s silver) | „daytime“ – v noci farbu nehlásia |
| BriefCam | 13 + „Color Shade“ (approximate/close/precise) | prísnosť zhody farby nastaviteľná |
| Pelco plugin pre Milestone | výber farieb + **minimálna istota 0–100** | farby OR, s typom AND |

**Čo si z toho beriem:**
1. Nikto nepoužíva viac ako ~12 farieb. Silver vs. gray je najčastejšia hranica sporu (Hikvision silver nemá, Dahua áno).
2. Všetci veľkí výrobcovia **v noci farbu nehlásia** alebo ju označia ako neznámu.
3. Bežné je mať prah istoty a pri nízkej istote vrátiť „unknown“ (PP-Vehicle 0.5), a pri vyhľadávaní „podobné farby“ (BriefCam, i-PRO).
4. Farba je vždy **sekundárny klasifikátor na výreze z trackera**, presne ako to máme v pipeline (YOLO → tracker → výrez).

## 3. Literatúra – rodiny metód

| Rodina | Príklady | Presnosť (dataset) | Rýchlosť | Prečo áno / nie |
|---|---|---|---|---|
| **Pravidlá v HSV / Lab** (dominantná farba, k-means, paleta) | Sural 2002 (prah sýtosti závislý od jasu), Baek 2007, Hsieh 2012/2015 | ~83–95 % na malých čistých sadách (5–7 farieb) | < 1 ms, bez trénovania | najjednoduchšie, ale citlivé na svetlo, odlesky, okná, tiene |
| **Histogram + klasický ML** (SVM, kNN, XGBoost) | Chen 2014 (feature context + SVM), Wang 2014 (manifold + SVM) | 88–93 % | ~1 ms na CPU | potrebuje trochu označených dát, robustnejší ako pravidlá |
| **Doučená CNN** | Rachmadi 2015, Hu 2015, MobileNet-V3, EfficientNet | 94–97 % na Chen 2014; **59–66 %** na UFPR-VCR (nočné, preexponované); 93 % micro / 71 % macro na UFPR-VeSV | MobileNetV3-S 0.06 GFLOPs | štandard v praxi (PP-Vehicle, DeepStream, OpenVINO) |
| **Foundation model + lineárna sonda** | CLIP, SigLIP, DINOv2/v3 | CLIP ConvNeXt-B 92.4 %, SigLIP 91 %, DINOv2 len 73.5 % (VCoR) | CLIP ViT-B/32 ~8.8 GFLOPs | silné bez veľkého trénovania, ale 100× drahšie ako MobileNet |
| **Zero-shot VLM** | CLIP prompt „a photo of a red car“, PaliGemma | PaliGemma 89 % (mýtne brány), 152 ms | pomalé | nič netreba trénovať, ale „concept association bias“ (Tang 2022) |

**Hlavné zistenia z literatúry:**

- **Starý benchmark Chen 2014 (8 farieb, 15 601 záberov) je vyriešený** (CNN 94–97 %). Na reálnych policajných kamerách je to oveľa horšie: UFPR-VCR najlepší model **66 % top-1**, nočné zábery tvoria 32 % chýb pri < 10 % dát. UFPR-VeSV 93 % micro, ale len 71 % macro. Najlepšie dnes je 94.6 / 79.7 s dlhým chvostom tried, syntetickými dátami a ensemblom (Orrú 2026).
- **Typické zámeny** sú vo všetkých prácach rovnaké: gray↔silver↔white, black↔gray, beige↔brown, a tmavé blue/green → black/gray. 58.5 % zvyšných chýb najlepšieho systému je **nejednoznačných aj pre ľudí** (Orrú 2026).
- **Farebný priestor** je pre CNN takmer jedno (RGB 94.5 / HSV 93.7 / Lab 94.1 %, Rachmadi 2015). Pre pravidlá je kľúčový: prah sýtosti musí klesať s jasom (Sural: th(V) = 1 − 0.8·V/255), inak sa tmavé autá zle zaradia.
- **Doménový posun (iná kamera, iné svetlo) má väčší vplyv ako architektúra** (UVIB 2026). Preto meriame aj cross-domain test na našich videách.
- **Agregácia cez celý track** pomáha: BoxCars +9 pp (77 → 87 %) pri make/model, mean pooling v ReID +2–3 %.
- Na Slovensku/v Európe dominujú **achromatické farby**: EÚ sivá 26 %, biela 25 %, čierna 22 % (Axalta 2025). Slovenské jazdené autá: sivá 29.7 %, biela 21.3 %, čierna 16 %, modrá 12.1 %, červená 9.9 % (AAA AUTO 2022). **Najťažšia hranica (gray/silver/white/black) je teda zároveň najčastejšia.**

## 4. Dáta a anotácie

### 4.1 Odkiaľ sú dáta (a prečo)

| Možnosť | Výhody | Nevýhody | Rozhodnutie |
|---|---|---|---|
| Verejný dataset s farbami (VCoR, UFPR, VeRi, CompCars) | veľa označených dát | VCoR = webové fotky (nie CCTV), UFPR a VeRi treba licenciu cez univerzitný e-mail (dni až týždne), CompCars sv 44k ale len predné zábery | **neskôr** (sekcia 10), pre R&D príliš pomalé |
| Ručné označenie našich výrezov | presné | stovky áut = hodiny práce | nie (čas) |
| **RoundaboutHD ReID subset + naše videá, označené AI anotátormi s hlasovaním** | dáta zo skutočných CCTV kamier z výšky; 1 identita = viac záberov z rôznych kamier | anotácie nie sú „pravda“ z technického preukazu; RoundaboutHD je z USA | **áno** |

Použité dáta:
- **RoundaboutHD ReID subset**: 821 identít, 3 257 výrezov (3–4 zábery jedného auta z rôznych kamier na kruhovom objazde).
- **Naše videá** (`data/videos`, výrezy cez YOLO + tracker, 1 výrez na track, aby sa to isté auto neopakovalo): 433 denných výrezov z `video1_dialnica`, `video2_prijazd` a `ptz_otocna_test`, plus 8 nočných z `nocne_video_360p` (len na test nočného prepínača).
- **data/crops**: 46 výrezov.

### 4.2 Ako vznikli anotácie

- Každý obrázok označili **2 nezávislé AI anotátory naslepo** (nevideli odpoveď toho druhého). Pri nezhode rozhodol **tretí, tiež naslepo**. Ako finálna farba platí **väčšina** (2/2 alebo 2/3). Bez väčšiny → `ambiguous` a do hodnotenia nejde.
- RoundaboutHD identita sa označovala ako **pás všetkých jej záberov vedľa seba**, takže anotátor vidí to isté auto pri rôznom svetle a menej sa pomýli na jednom zlom zábere.
- Jemné farby (15): white, silver, gray, black, red, blue, green, yellow, orange, brown, beige, gold, purple, pink, unknown. Ďalej kvalita (`ok/poor/unusable`) a `not_vehicle`.
- Nástroje: [tools/label_prep.py](tools/label_prep.py), [tools/build_labels.py](tools/build_labels.py) → [labels.csv](labels.csv).
- **Prečo AI anotátori a nie jeden človek:** dvaja nezávislí s rozhodcom je metóda podobná VeRi-776 (3 ľudia, majorita). Zhoda medzi anotátormi je zároveň odhad, aké nejednoznačné sú samotné dáta (nižšie). Riziko: AI anotátor môže mať systematickú chybu (napr. silver vs. gray) → odporúčam ručne prejsť vzorku (sekcia 12).

**Zhoda anotátorov (1 300 položiek):**

| | spolu | RoundaboutHD | naše výrezy |
|---|---|---|---|
| 2/2 zhoda | 1 220 (93,8 %) | 777 (94,6 %) | 443 (92,5 %) |
| 2/3 väčšina | 72 (5,5 %) | 38 | 34 |
| 0/3 bez väčšiny (`ambiguous`, vyradené) | 8 (0,6 %) | 6 | 2 |

**Rozdelenie farieb (jemné, pred zlúčením do 8 skupín):** white 325, black 287, silver 195, gray 181, red 126, blue 123, green 21, beige 10, yellow 9, orange 7, brown 6, purple 2 (vyradené z 8-triednej sady), ambiguous 8. Silver aj gray sú veľké triedy, ale zlúčené do `silver_gray`, lebo ich hranica je podľa sekcie 2 najčastejším sporom aj u výrobcov. Zriedkavé farby sú **skutočne zriedkavé**: v našich videách je zelená 3 výrezy, hnedá/béžová 3, žltá/oranžová 8 (z 475 v teste).

**Kvalita:** 62 % našich výrezov označili anotátori ako `poor` (malé, rozmazané, kontrastné svetlo), kým pri RoundaboutHD len 4 %. To je hlavný dôvod, prečo je presnosť na našich kamerách nižšia ako v CV na RoundaboutHD. Dvojfarebných áut je 102 (7,8 %). Typy vozidiel: car 989, truck 179, van 123, bus 9.

**Presnosť podľa zhody anotátorov** (`mnv3s`, mixed test): pri 2/2 **86,8 %**, pri 2/3 len **55,9 %**. Keď sa nezhodnú ani ľudia (AI), model sa mýli výrazne častejšie, takže „nejednoznačné“ auto je ťažké aj pre anotátora.

## 5. Metodika hodnotenia (a prečo práve takto)

| Rozhodnutie | Alternatívy | Prečo takto |
|---|---|---|
| **5-fold StratifiedGroupKFold po identitách** | náhodný split výrezov | Rovnaké auto nesmie byť v tréningu aj v teste, inak sa model naučí auto, nie farbu. Laroca 2023 ukázal, že takéto duplikáty výrazne nadhodnocujú výsledky. Stratifikácia drží pomer farieb v každom folde. |
| **Cross-domain test**: tréning na celom RoundaboutHD, test na našich videách a data/crops | len CV | Iné kamery, iná krajina, iné svetlo. Toto je realistický odhad pre nové kamery (Pezinok). |
| **Mixed / local**: 5-fold po našich výrezoch; tréning = RoundaboutHD + 4/5 našich (*mixed*) alebo len 4/5 našich (*local*) | len cross-domain | Cross-domain ukázal veľký doménový posun (sekcia 7). Nasadený model bude trénovaný aj na našich kamerách, takže *mixed* je odhad presnosti **nasadeného** modelu. *Local* ukáže, či RoundaboutHD vôbec pomáha. Jeden výrez = jeden track, takže to isté auto nie je v tréningu aj v teste. |
| **Macro-F1** ako hlavná metrika (+ accuracy, recall po triedach) | len accuracy | Biela, sivá a čierna tvoria väčšinu áut, takže accuracy by skryla, že model nevie červenú alebo hnedú. Macro-F1 dáva všetkým farbám rovnakú váhu (UFPR práce z rovnakého dôvodu reportujú macro). |
| **95 % CI bootstrapom cez identity** | bez intervalu | Pri ~800 autách sú rozdiely 1–2 pp často len šum. Prevzorkúvajú sa identity, nie výrezy (výrezy jedného auta sú závislé). |
| **Agregácia cez všetky zábery auta** | len jeden výrez | V pipeline máme track, takže farbu môžeme hlasovať cez viac snímok (hlasovanie vážené istotou). |
| **Latencia: batch 1, median a p95, CPU aj GPU, so zahriatím** | throughput pri veľkom batchi | V pipeline ide výrez po výreze (MLPerf „single-stream“). Bez zahriatia by prvý CUDA volanie skreslilo meranie, preto prvých 10 volaní nemeriame. |

Hardvér: notebook, CPU AMD Ryzen 5 5600H (6 jadier), GPU GTX 1650 (4 GB), Python 3.13, torch 2.6. Latencia, ktorá rozhoduje, je **CPU** (pokyn kapitána); na stanici v Pezinku bude iný procesor, preto je v `color.py` self-check, ktorý latenciu zmeria priamo tam (sekcia 11).

## 6. Porovnávané metódy

Všetky v [methods.py](methods.py), hodnotenie v [compare.py](compare.py). Väčšina metód berie **stred výrezu** (ROI 15–85 % šírky, 20–85 % výšky). Okraje sú cesta a pozadie, spodok kolesá a tieň, stred okná. Ablácia `hist_svm_full` overuje, či ROI pomáha.

| # | Metóda | Čo robí | Prečo je v porovnaní |
|---|---|---|---|
| 1 | `mean_palette` | priemerná Lab farba ROI → najbližšia farba ručnej palety (CIEDE2000) | najjednoduchší baseline |
| 2 | `mean_learned` | to isté, ale paleta = medián tried z tréningu | koľko pomôže „naučiť“ paletu na naše kamery |
| 3 | `hsv_rules` | každý pixel → farba podľa pevných HSV prahov, hlasovanie, farebné pixely majú prednosť | klasika z literatúry aj návrh v DEV10 |
| 4 | `hsv_sural` | ako 3, ale prah sýtosti závisí od jasu (Sural 2002) | opravuje tmavé autá (zahmlené čierne → modrá/sivá) |
| 5 | `kmeans_palette` | k-means (k=3) v Lab, najväčší zhluk → paleta | „dominantná farba“ zo zadania |
| 6 | `kmeans_learned` | k-means + naučené prototypy | ako 2 |
| 7 | `hist_knn` | 264-rozmerný histogram (HSV 12×4×4 + Lab a\*b\* 8×8 + L 8) + kNN | najjednoduchší ML; **záloha bez torch** |
| 8 | `hist_logreg` | histogram + logistická regresia | lineárny model |
| 9 | `hist_svm` | histogram + SVM (RBF) | klasický stav pred CNN (Chen 2014, Baek 2007) |
| 10 | `hist_svm_full` | ako 9, ale celý výrez | ablácia ROI |
| 11 | `hist_xgb` | histogram + XGBoost | silný stromový model |
| 12 | `mnv3s` | MobileNetV3-Small (ImageNet), doučená, 128 px | malý CNN zo zadania, 0.06 GFLOPs; **vybraná** |
| 13 | `mnv3l` | MobileNetV3-Large, doučená | väčší CNN |
| 14 | `clip_zs` | CLIP ViT-B/32 zero-shot („a photo of a red car“) | bez trénovania, test VLM prístupu |
| 15 | `clip_probe` | CLIP embedding + logistická regresia | foundation features, najlepší prístup na VCoR |
| 16 | `hist_svm_ns` | ako 9, ale **bez StandardScaler** | ablácia: scaler nafukuje zriedkavé biny histogramu, na cudzej kamere sa SVM zrútil (sekcia 7) |
| 17 | `hist_knn_wb` | ako 7, ale najprv **vyváženie bielej podľa cesty** (medián okraja výrezu → neutrálna sivá) | naše kamery majú modrý nádych (čierna má b\* −12 vs. −6.5 na RoundaboutHD) |
| 18 | `hist_svm_ns_wb` | 16 + vyváženie bielej | kombinácia oboch opráv |
| 19 | `hist_xgb_wb` | 11 + vyváženie bielej | najlepší CV model + oprava farebného nádychu |

**Prečo vyváženie bielej podľa cesty a nie iné:** gray-world (priemer celého výrezu = sivá) by „vyvážil“ aj samotný lak auta (červené auto by zošedlo). Okraj výrezu je väčšinou asfalt, ktorý je približne neutrálny, takže sa koriguje len nádych kamery. Alternatíva – kalibrácia každej kamery na farebnú tabuľku – je presnejšia, ale vyžaduje fyzický prístup ku kamerám.

Pri prvom behu mala MobileNet presnosť 9 % (horšie ako náhoda). Príčina: `ColorJitter` orezáva hodnoty na [0, 1], ale dostával už normalizovaný vstup (záporné hodnoty), takže tréningové obrázky boli iné ako testovacie. Po oprave (normalizácia až po augmentácii) má MobileNetV3-S na jednom folde 88 %.

Detaily trénovania CNN: augmentácia **nemení odtieň** (iba jas ±25 %, kontrast ±20 %, orez, zrkadlenie). Zmena odtieňa by zmenila správnu odpoveď (rovnaký princíp ako „color-safe augmentation“ v Orrú 2026). Ďalej odmocninové váhy tried, label smoothing 0.1, AdamW + OneCycle, 15 epoch.

Metóda, ktorú som **neskúšal**: ReID embedding z nášho ReID modelu + lineárna sonda (PAMTRI ukázal, že farba je v ReID embeddingu). TensorRT enginy v `models/` na mojej GTX 1650 nebežia a ONNX verzia nie je k dispozícii. Odporúčam ako ďalší krok (sekcia 12), lebo embedding už počítame, takže by bol **zadarmo**.

## 7. Výsledky

Všetky čísla sú z [results/metrics_c8.json](results/metrics_c8.json) (`python compare.py --set c8`), predikcie v [results/preds_c8.csv](results/preds_c8.csv). Skratky: **CV** = 5-fold po identitách na RoundaboutHD, **cross** = tréning RoundaboutHD → test na našich 475 výrezoch, **mixed** = RoundaboutHD + 4/5 našich → test na 1/5 našich (odhad nasadeného modelu), **local** = len 4/5 našich. Pri pravidlových metódach (bez tréningu) sú cross = mixed = local.

### 7.1 Klasické metódy (bez torch, všetky bežia na CPU)

| Metóda | CV acc | CV makro-F1 [95 % CI] | cross acc / F1 | **mixed acc / F1** | local acc | CPU ms (median, p95) |
|---|---|---|---|---|---|---|
| **`hist_knn`** (záloha bez torch) | 0,847 | 0,721 [0,665–0,765] | **0,507** / 0,493 | **0,813** / 0,669 | 0,811 | 1,4 / 1,9 |
| `hist_xgb` | **0,861** | 0,744 [0,682–0,788] | 0,488 / 0,366 | 0,781 / 0,653 | 0,794 | 0,7 / 1,1 |
| `hist_svm_ns` (bez scaleru) | 0,844 | **0,764** [0,712–0,802] | 0,476 / 0,371 | 0,762 / **0,682** | 0,808 | 0,5 / 1,0 |
| `hist_svm_ns_wb` | 0,835 | 0,753 [0,699–0,794] | 0,497 / 0,378 | 0,747 / 0,625 | 0,794 | 2,3 / 11,6 |
| `hist_xgb_wb` | 0,847 | 0,745 [0,690–0,786] | 0,526 / 0,426 | 0,754 / 0,608 | 0,764 | 2,2 / 12,0 |
| `hist_knn_wb` | 0,816 | 0,686 [0,624–0,734] | **0,554** / 0,474 | 0,758 / 0,595 | 0,771 | 3,5 / 14,3 |
| `hist_svm_full` (bez ROI) | 0,825 | 0,713 [0,649–0,760] | 0,276 / 0,128 | 0,728 / 0,513 | 0,764 | 0,9 / 1,8 |
| `hist_svm` (so scalerom) | 0,832 | 0,711 [0,648–0,759] | 0,267 / 0,137 | 0,707 / 0,461 | 0,758 | 0,6 / 1,1 |
| `hist_logreg` | 0,794 | 0,679 [0,625–0,723] | 0,427 / 0,359 | 0,659 / 0,546 | 0,731 | 0,4 / 0,8 |
| `mean_learned` | 0,586 | 0,473 | 0,417 / 0,338 | 0,438 / 0,351 | 0,459 | 0,3 / 0,7 |
| `kmeans_learned` | 0,499 | 0,384 | 0,309 / 0,220 | 0,347 / 0,250 | 0,352 | 0,6 / 1,1 |
| `hsv_sural` | 0,495 | 0,283 | 0,423 / 0,341 | rovnako | rovnako | 0,4 / 1,0 |
| `kmeans_palette` | 0,442 | 0,266 | 0,423 / 0,373 | rovnako | rovnako | 0,7 / 1,2 |
| `mean_palette` | 0,358 | 0,172 | 0,495 / 0,300 | rovnako | rovnako | 0,3 / 0,7 |
| `hsv_rules` | 0,326 | 0,308 | 0,305 / 0,243 | rovnako | rovnako | 0,5 / 0,9 |

### 7.1b CNN a CLIP (tiež bežia na CPU)

Pôvodne som CNN a CLIP považoval za príliš ťažké pre pokyn kapitána a mal ich len ako referenciu. Meranie ukázalo, že **MobileNetV3-Small trvá na CPU ~6 ms**, takže je plnohodnotný kandidát. CLIP (65 ms) limit 50 ms nespĺňa. `clip_zs` je zero-shot bez trénovania, preto je cross = mixed = local.

| Metóda | CV acc | CV makro-F1 [95 % CI] | cross acc / F1 | **mixed acc / F1** | local acc | CPU ms (median, p95) |
|---|---|---|---|---|---|---|
| **`mnv3s` (vybraná)** | 0,920 | 0,859 [0,811–0,896] | 0,661 / 0,621 | 0,846 / 0,762 | 0,771 | 6,1 / 8,1 |
| `mnv3l` | 0,932 | 0,869 [0,820–0,905] | 0,691 / 0,704 | 0,874 / 0,760 | 0,823 | 8,9 / 13,0 |
| `clip_probe` | 0,727 | 0,619 [0,571–0,657] | 0,417 / 0,374 | 0,587 / 0,472 | 0,539 | 64,5 / 70,1 |
| `clip_zs` | 0,647 | 0,472 [0,425–0,509] | 0,589 / 0,525 | 0,589 / 0,525 | 0,589 | 67,1 / 73,7 |

Latencia v tabuľke je len model; celý `get_color` s prepínačom noci má `mnv3s` 6,6 / 7,5 ms. MobileNetV3-Small na 1 vlákne CPU: median 5,6 ms, p95 6,3 ms (`torch.set_num_threads(1)`), teda nezaberie viac jadier. Všetko ostatné v 7.1 je CPU aj bez torch.

### 7.2 Čo z toho vyplýva

1. **Histogram + klasické ML porazí všetky pravidlové metódy o 25–50 pp.** HSV prahy (návrh z DEV10) majú 33 % v CV: mapujú takmer všetko na modrú (`hsv_rules` označí ako modré 79 % čiernych, 68 % sivých a 60 % bielych áut), lebo malé výrezy z kompresovaného videa majú malú sýtosť a prahy sú nastavené na ideálne svetlo. Najbližšie sa k histogramu priblížilo `mean_learned` (59 %), čo je stále o 26 pp menej. Sural 2002 (prah sýtosti podľa jasu) pomohol len čiastočne (33 → 50 %), ale takmer nikdy nevie čiernu a modrú (recall 5 % a 4 %).
2. **Tri najlepšie klasické modely sú štatisticky nerozlíšiteľné.** CV makro-F1 intervaly `hist_knn`, `hist_xgb` a `hist_svm_ns` sa prekrývajú (±5 pp). Rozdiel 1–2 pp sa nedá brať ako dôkaz, že jeden je lepší. Ako **záloha bez torch** som z nich vybral `hist_knn` z týchto dôvodov:
   - `hist_knn` má najlepší **mixed** (81,3 %) aj **cross** (50,7 %) výsledok z trojice, teda je odolnejší pri zmene kamery.
   - Nové vzorky z Pezinku sa do neho dajú pridať bez pretrénovania (stačí doplniť označené výrezy).
   - Latencia 1,4 ms je výrazne pod limitom. Cena: model je 3,9 MB (uložené tréningové body), kNN rastie lineárne s dátami. Pri 10-násobku dát by to podľa odhadu (lineárny rast) bolo ~15 ms.
3. **MobileNetV3-Small je lepší ako všetky klasické modely a stále je ľahký.** Voči `hist_knn`: CV acc 92,0 vs. 84,7 %, CV makro-F1 0,859 [0,811–0,896] vs. 0,721 [0,665–0,765] (intervaly sa neprekrývajú), cross 66,1 vs. 50,7 %, mixed 84,6 vs. 81,3 % (95 % CI 81,3–87,6 vs. 77,7–84,6, prekrývajú sa, takže mixed rozdiel sám o sebe nič nedokazuje). Na jasných farbách 97,4 vs. 93,2 %. Cena: ~6 ms namiesto 1,4 ms, +2,4 MB a závislosť na `torch`. `mnv3l` je ešte o 2,8 pp lepší v mixed (87,4 %) a o 3 ms pomalší (8,9 / 13,0 ms), ale rozdiel je v šume, tak vyberám menší. **CLIP nie:** `clip_probe` má mixed 58,7 % a 65 ms, `clip_zs` (zero-shot) cross 58,9 % a 67 ms. Príčinu som nerozoberal; literatúra uvádza CLIP ako silný na čistých webových fotkách (VCoR), naše výrezy sú malé a komprimované CCTV zábery.
4. **Doménový posun je najväčšie riziko.** Tréning iba na RoundaboutHD dáva na našich kamerách 51 % pri `hist_knn` (CV na RoundaboutHD 85 %) a 66 % pri `mnv3s` (CV 92 %). Pri `hist_knn` (cross) je recall sivej len 18 % a čiernej 30 %, kým modrej 93 % pri precision 39 %: tmavé a sivé autá sa menia na modré a biele, lebo naše kamery majú modrý nádych (čierna má b\* −12 vs. −6,5 na RoundaboutHD). Pridanie našich výrezov do tréningu to opraví (mixed 81 %). CNN je voči posunu odolnejšia (cross 66,1 %, mixed 84,6 %), ale ani ona sa bez označených vzoriek z novej kamery nepribliží k CV (92 %).
5. **RoundaboutHD sa oplatí, ale hlavne pre zriedkavé farby.** `hist_knn`: mixed acc 0,813 vs. local 0,811 (rovnaké), ale makro-F1 0,669 [CI 0,56–0,75] vs. 0,567 [CI 0,50–0,62] (+10 pp, intervaly sa čiastočne prekrývajú): bez RoundaboutHD model nepozná zelenú a hnedú. Pri `mnv3s` pomáha aj celkovej presnosti: mixed 84,6 % vs. local 77,1 % (+7,5 pp).
6. **`StandardScaler` zabil SVM na cudzej kamere.** Sklearn `SVC` so scalerom: cross 26,7 % / F1 0,137; bez scaleru 47,6 % / 0,371; mixed F1 0,461 → 0,682. Scaler delí každý bin histogramu jeho smerodajnou odchýlkou, takže zriedkavé biny (málo pixelov takej farby) sa nafúknu a kamera s iným odtieňom ich vyplní inými hodnotami. Hellingerova transformácia (odmocnina) samotná stačí. Poučenie: pri histogramoch nepoužívať scaler.
7. **Vyváženie bielej podľa cesty nepomohlo.** Pomohlo len v cross teste (kNN 50,7 → 55,4 %), ale v mixed (skutočnom nasadení) zhoršilo 81,3 → 75,8 % a stojí 3× viac času (3,5 ms, p95 14 ms). Hypotéza: okraj výrezu nie je vždy cesta (iné autá, trávnik, tieň), takže korekcia pridáva šum; model trénovaný na našich kamerách si odtieň naučí sám. Ponechávam ako ablačnú metódu v `methods.py`, ale nenasadzujem.
8. **Agregácia cez track pomáha.** Pri `hist_knn` presnosť na RoundaboutHD stúpne zo 84,7 % (jeden výrez) na 88,0 % (priemer pravdepodobností cez zábery jedného auta), makro-F1 z 0,721 na 0,752. Pri `mnv3s` zo 92,0 na 93,1 %, makro-F1 z 0,859 na 0,866. Cena je nulová, pretože tracker už zábery zoskupuje.
9. **ROI (stred výrezu) nepomohlo merateľne:** `hist_svm` (stred) vs. `hist_svm_full` (celý výrez): CV 83,2 vs. 82,5 %, mixed 70,7 vs. 72,8 % (celý výrez je dokonca o 2 pp lepší). Rozdiel je v šume, ROI nechávam, lebo je lacné, ale nie je to zdroj presnosti.

### 7.3 Presnosť nasadenej metódy po farbách (mixed, `mnv3s`)

| Farba | n (v teste) | recall | precision | poznámka |
|---|---|---|---|---|
| red | 45 | 100 % | 97,8 % | najľahšia, výrazný odtieň |
| white | 92 | 93,5 % | 93,5 % | s sivou (4) |
| silver_gray | 153 | 88,9 % | 93,8 % | mýli sa s čiernou (7), bielou (4), modrou (3) |
| black | 98 | 74,5 % | 73,0 % | s modrou (21), sivou (4) |
| blue | 73 | 71,2 % | 68,4 % | s čiernou (20): tmavomodré v tieni |
| yellow_orange | 8 | 87,5 % | 77,8 % | málo dát |
| green | 3 | 100 % | 100 % | **neoveriteľné** (3 výrezy) |
| brown_beige | 3 | 0 % | 0 % | **neoveriteľné** (3 výrezy) |

Hlavná zámena je **čierna ↔ modrá** (41 z 171 výrezov oboch farieb dohromady), potom **sivá ↔ čierna/biela**, teda hranice, kde je rozdiel len v jase a nepatrnom odtieni. To zodpovedá literatúre (Intel: gray→white 17 % chýb). Oproti `hist_knn` CNN výrazne zlepšila sivú (81 → 89 %) a bielu (92 → 94 %), čiernu a modrú nie. Tie sú pri našich kamerách slabé miesto (modrý nádych).

### 7.4 Plnenie cieľov

| Cieľ | Hodnota | Výsledok |
|---|---|---|
| DEV10: ≥ 8 kategórií | 8 + unknown | ✅ |
| DEV10: farba v Qdrant payload | `color_payload()`, sekcia 11 | ✅ pripravené (ešte nenapojené v DEV10 kóde) |
| DEV10: ≥ 80 % na jasných farbách | 97,4 % (CI 94,0–100 %, n = 117) | ✅ |
| Všetky výrezy (aj nejasné) | 84,6 % (CI 81,3–87,6 %) | ✅ |
| DEV12: < 50 ms na výrez | 6,6 ms median, 7,5 ms p95 (celý `get_color`) | ✅ |
| Pokyn kapitána: CPU, nenáročné | len CPU (aj na 1 vlákne 5,6 ms), 0,06 GFLOPs, model 6,3 MB; záloha bez torch `hist_knn` | ✅ |

Pre `unknown` prah istoty 0,5 (ako PP-Vehicle): na jasných farbách je pokrytie 95,7 % pri 97,3 % presnosti. Na **všetkých** výrezoch je pokrytie 86,5 % pri 88,3 % presnosti, takže 13,5 % našich (zväčša slabých) výrezov dostane `unknown`. Je to dôsledok toho, že 62 % našich výrezov je `poor`. Pri `hist_knn` bolo pokrytie 96 %. Pri vyhľadávaní to nevadí, lebo `color_alt` sa ukladá aj pri `unknown`, a prah sa dá zmeniť v `color.py: MIN_CONF`.

## 8. Odporúčanie: kategórie farieb

### 8.1 Možnosti

| Možnosť | Kto to používa | Výhody | Nevýhody |
|---|---|---|---|
| svetlá / tmavá (2–3) | – | takmer vždy správne | pre vyhľadávanie skoro nepoužiteľné (polovica áut je „tmavá“) |
| 7–8 základných | Axis, Milestone, OpenVINO, Chen 2014 | robustné, v praxi štandard | silver a gray spolu, hnedá a béžová spolu |
| 10–12 | EÚ COC (10 základných), VeRi (10), Hikvision/Dahua (11–12), UFPR (11–13), DeepStream (12) | jemnejšie | viac zámen (silver/gray/white, beige/brown) |
| 15+ | VCoR (15), Color-24 | – | na CCTV 100–300 px nerealistické |

### 8.2 Odporúčanie: hierarchia s fallbackom

**Odporúčam 8 základných farieb, `unknown` a top-2:**

| Úroveň | Obsah | Prečo |
|---|---|---|
| **1. 8 farieb** | white, silver_gray, black, red, blue, green, yellow_orange, brown_beige | DEV10 žiada 8+. Presne tak majú Milestone (8), Axis (7), OpenVINO (7). Sivé a strieborné spolu, lebo je to najčastejší spor aj u anotátorov a ľudí (sekcia 2). |
| **2. `unknown`** | noc, IR, výrez < 24 px, istota < 0,5 | Všetci výrobcovia farbu v noci nehlásia. Lepšie „neviem“ ako zlá farba v Qdrant. |
| **3. top-2** | `color_alt` + `color_alt_conf` | hlavné zámeny (čierna/modrá, sivá/biela) sa dajú pri vyhľadávaní pokryť druhou farbou (BriefCam, i-PRO „podobné farby“). |

**Alternatívy a prečo nie:**
- *Svetlá/tmavá (2–3)*: príliš hrubé, polovica áut je „tmavá“.
- *10–12 farieb* (EÚ COC, VeRi, Hikvision): jemnejšie, ale `silver`/`gray` a `beige`/`brown` by sa mýlili ešte viac, a zelená a hnedá už pri 8 farbách nemajú dosť dát. **Nevyskúšal som** (`compare.py --set c10` je v kóde, ale nebeží): odporúčam zopakovať až po označení väčšej vzorky z Pezinku.
- *15+ farieb* (VCoR): na výrezoch 100–300 px z CCTV nerealistické.
- *Jemné delenie silver vs. gray*: anotátori ho robia (195 vs. 181), ale klasifikátor som netestoval. Ak by zákazník chcel „strieborné“ osobitne, je to ďalší krok po overení.

**Zriedkavé farby sú otvorený problém:** zelená, hnedá/béžová a žltá/oranžová sú v našich videách 3 + 3 + 8 výrezov. Model ich pozná z RoundaboutHD (CV recall `mnv3s`: zelená 58 %, hnedá/béžová 67 %, žltá/oranžová 88 %; `hist_knn` len 39 %, 23 %, 63 %), ale na našich dátach sa to nedá overiť. Ak dostane zákazník otázku „nájdite zelené auto“, výsledky treba brať ako orientačné.

## 9. Noc a IR

Čo som zistil na našom nočnom videu (`nocne_video_360p`):
- **Nie je to IR**, ale farebné video pri slabom svetle. Výrez má medián sýtosti ~70 (ako cez deň), ale jas len ~39 (deň 84–144). Celá snímka má priemerný jas ~9, cez deň 113–135.
- Farba v takom zábere je z väčšej časti od pouličných lámp a svetlometov, nie od laku. Literatúra to potvrdzuje: v UFPR-VCR tvoria nočné zábery 32 % chýb pri < 10 % dát, a 44 % nočných je zle aj v top-2.
- Pravá IR kamera (Axis po prepnutí IR-cut filtra) dáva **čiernobiely obraz**, farba sa nedá určiť vôbec (Axis whitepaper). UFPR-VeSV preto IR zábery označuje ako `unknown`.

**Rozhodnutie:** v noci farbu **nehádať**, vrátiť `unknown` s istotou 0, rovnako ako Hikvision/Dahua („daytime only“) a UFPR.

| Možnosť | Prečo nie / áno |
|---|---|
| natrénovať model aj na noc | nemáme označené nočné dáta, a aj najlepšie modely sú v noci zlé (UFPR-VCR) |
| korekcia farieb (gray-world, white balance) | pri jase ~9 už v obraze farebná informácia nie je; nočné svetlo (sodíkové/LED lampy) nie je jeden „illuminant“ |
| **prepínač „deň/noc“ → `unknown`** | **áno**: jednoduché, a hlavne nevracia zlú farbu, ktorá by pri vyhľadávaní auto skryla |

### Prepínač deň/noc v `color.py` (namerané prahy)

| Kontrola | Prah | Noc | Deň | Prečo práve toto |
|---|---|---|---|---|
| kratšia strana výrezu | < 24 px → `small` | – | – | menej pixelov laku ako okná a tieň |
| medián jasu V **okraja výrezu** (8 % strany) | < 40 → `night` | 9–25 (1 výnimka 74) | ≥ 58 | okraj = cesta okolo auta; auto samo môže byť čierne aj cez deň, cesta v noci tmavá je vždy |
| priemerný jas celej snímky (160×90) | < 50 → `night` | 8.7 | 95.8–135 | spoľahlivejšie ako výrez, ak pipeline snímku podá |
| priemerná sýtosť Lab snímky | < 2.0 → `ir` | – | min 3.69 | IR obraz je čiernobiely (sýtosť ~0) |

Výsledok na našich dátach (iba z výrezu, bez snímky): **7/8 nočných výrezov → `unknown`**, **0/433 denných falošne `unknown`**. Jeden nočný výrez prešiel (auto pod lampou, okraj V 74), tam rozhodne až prah istoty modelu.

**Prečo prah a nie model noc/deň:** dva čísla sa dajú skontrolovať na stanici a ľahko prestaviť (konštanty `RING_V`, `FRAME_V`, `FRAME_CHROMA` v `color.py`); model by potreboval nočné anotácie, ktoré nemáme.

Plnohodnotná detekcia noci/dažďa patrí do **R&D 04** (night/rain YOLO). Keď tam vznikne príznak „noc“ alebo „IR“ na úrovni kamery, `get_color` ho má dostať namiesto môjho prahu.

## 10. Čo ďalšie sa dá z výrezu povedať (features)

Kritérium: výrez má pri našich kamerách 100–300 px, kamera je vysoko, obraz je komprimovaný a v noci často IR. Feature má zmysel, iba ak (a) sa dá spoľahlivo určiť pri tejto veľkosti a (b) pomáha pri filtrovaní v Qdrant alebo pri ReID.

| Feature | Odporúčanie | Prečo |
|---|---|---|
| **Typ karosérie** (osobné, SUV, dodávka, nákladné, autobus, motorka) | **TERAZ** | YOLO už dáva car/bus/truck/motorcycle (COCO). Jemnejší typ (sedan/SUV/van) = druhá hlava na rovnakom modeli ako farba (PAMTRI, PP-Vehicle robia multi-task). UFPR-VeSV: typ 95–96 %. Filtrujú podľa neho všetci (Milestone, Axxon, BriefCam, Verkada). |
| **Smer jazdy** | **TERAZ** | zadarmo z trackera (rozdiel pozícií), Axxon a BriefCam ho majú ako filter |
| **Top-2 farby + istota + príznak unknown** | **TERAZ** | dá sa hľadať „silver ALEBO gray“, a nevracia zlú farbu v noci |
| **Agregácia farby cez track** | **TERAZ** | +3 pp (kNN 84,7 → 88,0 %, sekcia 7), cena takmer nulová |
| Axis Scene Metadata | **TERAZ overiť** | ak kamery v Pezinku majú ARTPEC-8/CV25, farbu a typ dávajú kamery samé, porovnať s našou |
| Značka / model | NESKÔR | potrebuje veľký dataset (CompCars, BoxCars), UFPR-VeSV 85–94 %, ale pri 100–300 px z výšky a v noci (IR = 53 % chýb značky) slabé |
| Voľný text cez CLIP embedding („biela dodávka s nápisom“) | NESKÔR | Verkada to tak robí, AI City Challenge NL retrieval; v Qdrant ako druhý named vector |
| Dvojfarebné auto | NESKÔR | zriedkavé (UFPR „multicolored“ je malá trieda) |
| ŠPZ | iný systém | Axis LPV / samostatné LPR, spojiť cez track_id; z 100–300 px výrezu z výšky nečitateľné |
| Text na aute (OCR) | NIE | Tesseract potrebuje x-height ≥ 10–20 px, 15 cm písmo na 300 px dodávke má ~9 px |
| Poškodenie, typ diskov, tónované sklá, strešný box, šíbr | NIE | datasety (CarDD, MVP) sú close-up fotky, nie CCTV; na 100–300 px sa to nedá spoľahlivo určiť |

## 11. Ako to zapojiť (DEV10 / DEV12)

Všetko je v [color.py](color.py). Model je jeden súbor `models/color_c8.pkl` (6,3 MB, `python color.py --train`), beží **len na CPU**, bez GPU. Potrebuje `torch` (CPU verzia stačí). Na serveri s inou záťažou nastaviť `torch.set_num_threads(1)`: latencia sa nezhorší (1 vlákno 5,6 ms, 6 vlákien 6,2 ms). Ak torch na stanici nie je, `python color.py --train hist_knn` vyrobí model bez torch (1,4 ms, rovnaké rozhranie a payload).

```python
from color import get_color, color_payload

color, conf = get_color(reid_crop)                 # ("silver_gray", 0.83) alebo ("unknown", ...)
payload.update(color_payload(track_crops, frames)) # celý track: priemer pravdepodobností
```

**Čo ide do Qdrant payloadu** (k existujúcim `original_id, frame_path, reid_crop_path, timestamp, camera` z `old_demo/detection_reid.py`):

| Pole | Príklad | Na čo |
|---|---|---|
| `color` | `"silver_gray"` / `"unknown"` | filter (`match`) pri vyhľadávaní; `unknown` = noc, IR, malý výrez alebo istota < 0.5 |
| `color_sk` | `"strieborná/sivá"` | zobrazenie v dashboarde (DEV14–17) |
| `color_conf` | `0.83` | prah v UI („len isté“) ako Pelco/Milestone |
| `color_alt`, `color_alt_conf` | `"white"`, `0.12` | vyhľadávanie „podobných farieb“ (top-2) ako BriefCam / i-PRO |

**Odporúčania pre DEV10:**
1. Farbu počítať na **tesnom výreze** z YOLO boxu (`reid_crop`), nie na celej snímke. ROI v metóde si stred výrezu vyberie sama.
2. Ak je to možné, podať aj **celú snímku** (`frame`) – prepínač noci/IR je potom spoľahlivejší (sekcia 9).
3. Na tracku volať `color_payload([výrezy…])` raz pri ukončení tracku (alebo každých N snímok) a zapísať do payloadu. Agregácia cez track je zadarmo a pomáha (sekcia 7).
4. V Qdrant vytvoriť **payload index** na `color` (keyword), aby filter nespomaľoval vektorové vyhľadávanie.
5. Pri vyhľadávaní „sivé auto“ hľadať `color IN [silver_gray]` OR `color_alt = silver_gray` a zoradiť podľa ReID podobnosti; `unknown` nevylučovať úplne (nočné autá by inak zmizli).


## 12. Obmedzenia

1. **Anotácie sú od AI, nie z technického preukazu.** Systematická chyba (napr. silver vs. gray, čierna vs. tmavomodrá) by sa v hodnotení neprejavila. Pri nezhode anotátorov (2/3) je presnosť len 56 %. **Odporúčam ručne prejsť ~100 výrezov** (najmä 2/3 a `ambiguous`).
2. **Test mixed nie je od nezávislej kamery.** Výrezy sú rozdelené po tracku, nie po videu ani čase, takže susedné autá z rovnakého videa (rovnaké svetlo, uhol) môžu byť v tréningu aj teste. Číslo 85 % platí pre „tie isté kamery, rovnaké podmienky“. Pre **novú kameru platí skôr cross-domain**: 66 % (`mnv3s`) bez označených vzoriek z nej.
3. **Zriedkavé farby sú neoveriteľné:** zelená 3, hnedá/béžová 3, žltá/oranžová 8 výrezov v teste. Makro-F1 je preto nestabilná (`mnv3s` mixed 0,76, 95 % CI 0,65–0,79).
4. **Len 3 videá a 1 deň.** `video1_dialnica`, `video2_prijazd`, `ptz_otocna_test`; svetlo mimo dňa (úsvit, súmrak, dážď, zima, zapadajúce slnko) som nemal. Zmena svetla zmení histogram, preto treba model preveriť sezónne.
5. **Noc: prahy sú nastavené na 8 výrezoch** z jedného videa (`nocne_video_360p`), jeden prešiel (auto pod lampou). Prah je nastaviteľný (`RING_V`, `FRAME_V`, `FRAME_CHROMA` v `color.py`), ale po prvom nočnom dni z Pezinku ho treba prekontrolovať. Prah pre IR (sýtosť < 2,0) vychádza z denných dát (najmenšia denná hodnota 3,69) a nie je overený na skutočnom IR zábere.
6. **Nízka kvalita výrezov:** 62 % našich je `poor`. Presnosť je obmedzená počtom pixelov, nie modelom: lepší model to nezachráni.
7. **Latencia je meraná na mojom notebooku** (Ryzen 5 5600H, torch 2.6 CPU). Na procesore v Pezinku môže byť iná; `python color.py` ju tam zmeria. Nevyskúšal som kvantizáciu ani ONNX/OpenVINO export, ktoré by CNN ešte zrýchlili. Model je pickle torch objektu, takže je viazaný na verziu torch; pre produkciu treba exportovať.
8. **Nevyskúšané:** 10-farebná sada a jemná sada (`--set c10`, `--set fine`), ReID embedding ako vstup pre farbu (TensorRT enginy nebežia na mojej GTX 1650), dvojfarebné autá (102 v dátach, model ich nerozlišuje), typ karosérie (len odporúčanie v sekcii 10).
9. **Žiadne obrázky výrezov v správe:** výstupy z kamier v Pezinku podliehajú NDA a nesmú opustiť stanicu. Pred zverejnením (git) treba skontrolovať, že v repozitári nie sú výrezy (`dataset/`, `results/preds_c8.csv` obsahuje len názvy súborov).

## 13. Ako spustiť znova

```bash
pip install opencv-python scikit-image scikit-learn xgboost torch torchvision open_clip_torch ultralytics
python tools/download_roundabout.py      # RoundaboutHD ReID subset -> dataset/roundabout
python tools/extract_crops.py            # YOLO + tracker na data/videos -> dataset/videos (1 výrez/track)
python tools/label_prep.py               # obrázky na anotáciu -> dataset/label_imgs + manifest
python tools/build_labels.py <výstup anotátorov.json>   # -> labels.csv
python compare.py --set c8               # všetky metódy -> results/metrics_c8.json, preds_c8.csv
python color.py --train                  # finálny model (mnv3s) -> models/color_c8.pkl
python color.py --train hist_knn         # alebo záloha bez torch
python color.py                          # self-check get_color (prepínač noci, latencia na CPU)
```

Obrázky (`dataset/roundabout`, `dataset/videos`, `dataset/label_imgs`) nie sú v gite (.gitignore), dajú sa vyrobiť skriptmi. **Výrezy z kamier v Pezinku nesmú opustiť stanicu (NDA)**, preto ich nedávam ani do reportu.

## Zdroje

Stav overenia: 23 položiek z časti *Metódy* kontroloval nezávislý agent (13 potvrdených, 2 opravené, 8 sa nedalo overiť); ostatné časti sú **nezávisle neoverené** (overovací krok zlyhal na limite) a čísla z nich treba brať ako sekundárne citácie.


### Metódy

- Pan Chen, Xiang Bai, Wenyu Liu, 2014 – Vehicle Color Recognition on Urban Road by Feature Context (abstract via OpenAlex; dataset details and baseline numbers via arXiv 1510.07391) – <https://doi.org/10.1109/tits.2014.2308897>
- Reza Fuad Rachmadi, I Ketut Eddy Purnama, 2015 – Vehicle Color Recognition using Convolutional Neural Network (arXiv 1510.07391) – <https://arxiv.org/abs/1510.07391>
- Chuanping Hu, Xiang Bai, Li Qi, Pan Chen, Gengjian Xue, Lin Mei, 2015 – Vehicle Color Recognition With Spatial Pyramid Deep Learning (abstract via OpenAlex; number via UFPR-VCR related work) – <https://doi.org/10.1109/tits.2015.2430892>
- Lima, Laroca, Santos, Nascimento Jr., Menotti, 2024 (SIBGRAPI) – Toward Enhancing Vehicle Color Recognition in Adverse Conditions: A Dataset and Benchmark - Related Work – <https://arxiv.org/html/2408.11589v2>
- Yu-Chen Wang, Chin-Chuan Han, Chen-Ta Hsieh, Kuo-Chin Fan, 2014 – Vehicle color classification using manifold learning methods from urban surveillance videos – <https://doi.org/10.1186/1687-5281-2014-48>
- Shamik Sural, Gang Qian, Sakti Pramanik, 2002 – Segmentation and Histogram Generation Using the HSV Color Space for Image Retrieval (ICIP 2002) – <https://facweb.iitkgp.ac.in/~shamik/papers/2002_ICIP_1.pdf>
- Karen Panetta, Landry Kezebou, Victor Oludare, James Intriligator, Sos Agaian, 2021 – Artificial Intelligence for Text-Based Vehicle Search, Recognition, and Continuous Localization in Traffic Videos (AI 2021, 2, 684-704; PDF from Tufts repository) – <https://dl.tufts.edu/concern/pdfs/1g05fs41x>
- morrisfl (GitHub), ~2024 – stanford_cars_refined (GitHub README, color classifiers trained on VCoR) – <https://github.com/morrisfl/stanford_cars_refined>
- Muñoz et al., 2024 – Veri-Car: Towards Open-world Vehicle Information Retrieval (arXiv 2411.06864) – <https://arxiv.org/html/2411.06864v4>
- Gabriel E. Lima, Rayson Laroca, Eduardo Santos, Eduil Nascimento Jr., David Menotti, 2024 – Toward Enhancing Vehicle Color Recognition in Adverse Conditions: A Dataset and Benchmark – <https://arxiv.org/abs/2408.11589>
- Lima et al. (UFPR / Menotti, Laroca group), 2026 – Toward Unified Fine-Grained Vehicle Classification and Automatic License Plate Recognition (arXiv 2604.05271) – <https://arxiv.org/abs/2604.05271>
- Vinícius Orrú, Bruno H. Foggiatto, Gabriel E. Lima, David Menotti, Rayson Laroca, 2026 – Revisiting Vehicle Color Recognition in Long-Tailed Surveillance Scenarios (arXiv 2606.13625) – <https://arxiv.org/abs/2606.13625>
- Hu Ming-Di, Bai Long, Li Ying, Zhao Si-Rui, Chen En-Hong, 2021 – Vehicle 24-Color Long Tail Recognition Based on Smooth Modulation Neural Network with Multi-layer Feature Representation (arXiv 2107.09944) – <https://arxiv.org/abs/2107.09944>
- Intel, OpenVINO Open Model Zoo – Open Model Zoo: vehicle-attributes-recognition-barrier-0039 / -0042 README – <https://github.com/openvinotoolkit/open_model_zoo/blob/master/models/intel/vehicle-attributes-recognition-barrier-0039/README.md>
- NVIDIA – DeepStream Sample Configurations and Streams (DS 6.1 docs) – <https://docs.nvidia.com/metropolis/deepstream/6.1/dev-guide/_sources/text/DS_sample_configs_streams.rst.txt>
- Zheng Tang et al. (NVIDIA), 2019/2020 – PAMTRI: Pose-Aware Multi-Task Learning for Vehicle Re-Identification Using Highly Randomized Synthetic Data – <https://ar5iv.labs.arxiv.org/html/2005.00673>
- Yi Zhou, Li Liu, Ling Shao, Matt Mellor, 2017 – Fast Automatic Vehicle Annotation for Urban Traffic Surveillance (IEEE T-ITS 2017) – <https://doi.org/10.1109/tits.2017.2740303>
- Karthik Sivakoti, 2026 – Neural Sentinel: Unified Vision Language Model (VLM) for License Plate Recognition with Human-in-the-Loop Continual Learning (arXiv 2602.07051) – <https://arxiv.org/abs/2602.07051>
- Tang et al., 2022 – When are Lemons Purple? The Concept Association Bias of Vision-Language Models (arXiv 2212.12043) – <https://arxiv.org/abs/2212.12043>
- PyTorch / torchvision – torchvision Models and pre-trained weights – <https://docs.pytorch.org/vision/stable/models.html>
- mlfoundations / OpenCLIP – open_clip docs/model_profile.csv – <https://github.com/mlfoundations/open_clip/blob/main/docs/model_profile.csv>
- Axalta via MyChesCo, 2025 – White, Gray, Black Still Rule as Car Color Choices Shift Only at the Edges (press summary of Axalta 2025 report) – <https://www.mychesco.com/a/news/regional/white-gray-black-still-rule-as-car-color-choices-shift-only-at-the-edges/>
- Jeong et al., 2018 – Homogeneity patch search method for voting-based efficient vehicle color classification using front-of-vehicle image (MTAP 2018) - KNU research portal – <https://research.knu.ac.kr/en/publications/homogeneity-patch-search-method-for-efficient-vehicle-color-class/>

### Kategórie farieb

- Dahua Technology, datasheet (year not stated) – Dahua ITC413-PW4D-IZ1 datasheet (via TSS Group CZ distributor) – <https://www.tssgroup.cz/buxus/docs/datasheety/Dahua%20ITC413-PW4D-IZ1%20en%20datasheet.pdf>
- Dahua Technology, datasheet – Dahua ITC352-RU2D-IR datasheet – <https://camaras-de-seguridad-dahua.sstt.cl/fichatecnica/ITC352-RU2D-IR.pdf>
- Hikvision, datasheet – Hikvision iDS-TCV990-H1 datasheet – <https://www.hikvision.com/content/dam/hikvision/vn/product-datasheet/iDS-TCV990-H1.pdf>
- Axis Communications – AXIS License Plate Verifier datasheet; Axis developer news 'Metadata: vehicle color' – <https://www.axis.com/dam/public/bf/ab/4e/datasheet-axis-license-plate-verifier-en-US-522553.pdf>
- Axis Communications – How-to guide 62: AXIS Optimizer - forensic search for vehicles – <https://www.axis.com/dam/public/b5/40/40/how-to-guide-62--axis-optimizer--forensic-search-vehicles-en-US-416040.pdf>
- Milestone Systems, current doc version – Milestone XProtect - Metadata Search integration (Object color section) – <https://doc.milestonesys.com/mc/pdf/latest/en-US/metadatasearch-integration.pdf>
- Pelco, 2024 – Pelco Connect Milestone Plugin User Manual C6721M (01/24) – <https://www.milestonesys.com/globalassets/marketplace/uploaded-assets/0012000000c2p4maar/pelco-connect-milestone-plugin-user-manual-en.pdf>
- BriefCam – BriefCam glossary - Color Shade – <https://www.briefcam.com/glossary/color-shade>
- i-PRO (unverified snippet) – i-PRO VMS tips - Genetec AI vehicle (IAG) – <https://i-pro.com/products_and_solutions/us-en/surveillance/partners/video-management-partner/vms-tips/genetec/ai-vehicle-iag>
- PaddlePaddle, 2022-2023 – PP-Vehicle attribute recognition tutorial (PaddleDetection release/2.6) – <https://github.com/PaddlePaddle/PaddleDetection/blob/release/2.6/deploy/pipeline/docs/tutorials/ppvehicle_attribute_en.md>
- Liu, Liu, Mei, Ma, 2016 – Large-scale vehicle re-identification in urban surveillance videos (VeRi, ICME 2016) – <https://lxc86739795.github.io/papers/2016_ICME_VeRi.pdf>
- Lima et al., 2024 – Toward Enhancing Vehicle Color Recognition in Adverse Conditions: A Dataset and Benchmark (UFPR-VCR) – <https://arxiv.org/html/2408.11589v1>
- Panetta, Kezebou et al., 2021 – VCoR - Vehicle Color Recognition Dataset (Kaggle) – <https://www.kaggle.com/landrykezebou/vcor-vehicle-color-recognition-dataset>
- 2024 (arXiv 2411.06864) – Veri-Car: Towards Open-world Vehicle Information Retrieval – <https://arxiv.org/pdf/2411.06864>
- 2024 / 2025 (secondary) – Vehicle re-identification survey (arXiv 2401.10643); VERI-Wild color attribute (arXiv 2502.16815) – <https://arxiv.org/pdf/2401.10643>
- European Commission, 2020; Council 1999 – Commission Implementing Regulation (EU) 2020/683, Annex VIII COC model (adopted PDF); Directive 1999/37/EC – <https://www.legislation.gov.uk/eur/2020/683/pdfs/eur_20200683_adopted_en.pdf>
- MDV SR, consolidated 2024 – Vyhláška 133/2018 Z. z., príloha (Slov-Lex) – <https://static.slov-lex.sk/pdf/prilohy/SK/ZZ/2018/133/20240325_5530502-2.pdf>
- Ministerstvo dopravy ČR, 2014 (unverified) – MD ČR - Instrukce pro STK 4/2014 – <https://md.gov.cz/getattachment/Dokumenty/Silnicni-doprava/STK/Instrukce-pro-STK/Instrukce-4_2014.pdf.aspx?lang=cs-CZ>
- Axalta, 2025 – Axalta Releases 2025 Global Automotive Color Popularity Report (PCI Magazine) – <https://www.pcimag.com/articles/114283-axalta-releases-2025-global-automotive-color-popularity-report>
- BASF Coatings via Club Alfa, 2024 – 2024's most popular car colors revealed (Club Alfa, citing BASF) – <https://www.clubalfa.it/en/2024s-most-popular-car-colors-revealed-16518>
- SMMT 2024 via Motor1 – Most popular car color for new cars in the UK (Motor1, SMMT data) – <https://www.motor1.com/news/747956/most-popular-car-color-new-cars-uk/>
- AAA AUTO press release, 2022 – Veľká noc je aj o farbách: väčšina ojazdených áut má len jednu zo štyroch (noviny.sk) – <https://www.noviny.sk/slovensko/675740-velka-noc-je-aj-o-farbach-vacsina-ojazdenych-aut-ma-len-jednu-zo-styroch>
- Berlin & Kay 1969, summarized by Wikipedia – Linguistic relativity and the color naming debate (Wikipedia) – <https://en.wikipedia.org/wiki/Linguistic_relativity_and_the_color_naming_debate>
- van de Weijer, Schmid, Verbeek, Larlus, 2009 – Color Naming (project page for 'Learning Color Names for Real-World Applications', IEEE TIP 2009) – <https://lear.inrialpes.fr/people/vandeweijer/color_names.html>

### Datasety

- Panetta, Kezebou, Oludare, Intriligator, Agaian, 2021 – VCoR Vehicle Color Recognition Dataset (Kaggle) – <https://www.kaggle.com/datasets/landrykezebou/vcor-vehicle-color-recognition-dataset>
- Panetta et al., 2021 – Panetta et al., AI (MDPI) 2021 – <https://www.mdpi.com/2673-2688/2/4/41>
- Lima, Laroca et al., 2026 (arXiv 2604.05271) – UFPR-VeSV: vehicle surveillance dataset (arXiv 2604.05271) and GitHub – <https://github.com/Lima001/UFPR-VeSV-Dataset>
- Lima, Laroca, Menotti et al., SIBGRAPI 2024 – Toward Enhancing Vehicle Color Recognition in Adverse Conditions: A Dataset and Benchmark (arXiv 2408.11589), GitHub UFPR-VCR-Dataset – <https://github.com/Lima001/UFPR-VCR-Dataset>
- Silva Jr. et al., SIBGRAPI 2026 – UVIB vehicle attributes benchmark (arXiv 2609.01584), GitHub – <https://github.com/UFPR-IPASP-PR/uvib-vehicle-attributes>
- Yang, Luo, Loy, Tang, CVPR 2015 – CompCars instruction.txt (CUHK MMLab); A Large-Scale Car Dataset for Fine-Grained Categorization and Verification (arXiv 1506.08959) – <https://mmlab.ie.cuhk.edu.hk/datasets/comp_cars/instruction.txt>
- third-party mirror, unknown year – JorgeLlorente/CompCars-Repository (Hugging Face) – <https://huggingface.co/datasets/JorgeLlorente/CompCars-Repository>
- Liu et al., ECCV/ICME 2016 – PaddleDetection ppvehicle_attribute.md; VeRidataset GitHub – <https://github.com/JDAI-CV/VeRidataset>
- PaddlePaddle, 2022-2023 – PaddleDetection PP-Vehicle attribute tutorial (release/2.6) – <https://github.com/PaddlePaddle/PaddleDetection/blob/release/2.6/docs/advanced_tutorials/customization/ppvehicle_attribute.md>
- Liu et al., CVPR 2016 – PKU VehicleID resource page; Repression Network for Fine-grained Vehicle (arXiv 1708.02386) – <https://www.pkuml.org/resources/pku-vehicleid.html>
- Yan et al., ICCV 2017 – PKU-VD resource page – <https://www.pkuml.org/resources/pku-vds.html>
- Lou et al., CVPR 2019 – VERI-Wild GitHub (PKU-IMRE) – <https://github.com/PKU-IMRE/VERI-Wild>
- Hu, Bai et al., 2023 – Vehicle Color-24 Dataset GitHub; Vehicle Color Recognition Based on Smooth Modulation Neural Network with Multi-Scale Feature Fusion (arXiv 2107.09944, Front. Comput. Sci. 17(3):173321) – <https://github.com/mendy-2013/Vehicle-Color-24-Dataset>
- Chen, Bai, Liu, IEEE T-ITS 2014 – jwhabi/Vehicle-Color-Identification (GitHub README describing the Chen 2014 dataset) – <https://github.com/jwhabi/Vehicle-Color-Identification>
- de Oliveira, Laroca, Menotti et al., 2021 – Vehicle-Rear GitHub (IEEE Access 9:101065-101077, arXiv 1911.05541) – <https://github.com/icarofua/vehicle-rear>
- Yao et al., ECCV 2020 – VehicleX GitHub; Simulating Content Consistent Vehicle Datasets with Attribute Descent (arXiv 1912.08855) – <https://github.com/yorkeyao/VehicleX>
- unknown – WandererGuy/vehicle-color-classification-dataset (Hugging Face) – <https://huggingface.co/datasets/WandererGuy/vehicle-color-classification-dataset>
- various, unknown years – Kaggle dataset pages (dataclusterlabs, julichitai, brasarkaya) – <https://www.kaggle.com/datasets/dataclusterlabs/vehicle-color-detection-dataset>
- Sochor et al. 2018; Wen et al. 2015 – BoxCars116k download; UA-DETRAC HF mirror – <https://medusa.fit.vutbr.cz/traffic/data/BoxCars116k.zip>
- Feng et al., 2021 – CityFlow-NL: Tracking and Retrieval of Vehicles at City Scale by Natural Language Descriptions (arXiv 2101.04741) – <https://arxiv.org/abs/2101.04741>

### Ďalšie features

- 2026 – Vision foundation models for vehicle attribute recognition (benchmark) – <https://arxiv.org/abs/2608.29929>
- 2026 – UVIB: vehicle image quality/suitability benchmark – <https://arxiv.org/abs/2609.01584>
- PaddlePaddle, 2022-2023 – PULC vehicle attribute model / PP-Vehicle attribute recognition – <https://github.com/PaddlePaddle/PaddleClas/blob/release/2.5/docs/en/PULC/PULC_vehicle_attribute_en.md>
- Intel, Open Model Zoo – Open Model Zoo: vehicle-attributes-recognition-barrier-0042 / 0039 – <https://github.com/openvinotoolkit/open_model_zoo/tree/master/models/intel/vehicle-attributes-recognition-barrier-0042>
- NVIDIA, TAO Toolkit – NVIDIA NGC: TAO VehicleTypeNet / VehicleMakeNet – <https://catalog.ngc.nvidia.com/orgs/nvidia/teams/tao/models/vehicletypenet>
- Tang et al., ICCV 2019 – PAMTRI: Pose-Aware Multi-Task Learning for Vehicle Re-Identification Using Highly Randomized Synthetic Data – <https://arxiv.org/abs/2005.00673>
- Yang et al., CVPR 2015 – A Large-Scale Car Dataset for Fine-Grained Categorization and Verification (CompCars) – <https://arxiv.org/abs/1506.08959>
- Sochor, Spanhel, Herout, 2017 (IEEE T-ITS) – BoxCars: Improving Fine-Grained Recognition of Vehicles using 3D Bounding Boxes in Traffic Surveillance – <https://arxiv.org/abs/1703.00686>
- Naphade et al., CVPRW 2022 – The 6th AI City Challenge – <https://arxiv.org/abs/2204.10380>
- Radford et al., 2021 – Learning Transferable Visual Models From Natural Language Supervision (CLIP) – <https://arxiv.org/abs/2103.00020>
- 2025 – CLIP-SENet: CLIP-based Semantic Enhancement Network for Vehicle Re-identification – <https://arxiv.org/abs/2502.16815>
- 2025 – Vision-language models for vehicle make/model and license plate recognition – <https://arxiv.org/abs/2508.01387>
- Verkada – Verkada blog: AI-powered search – <https://www.verkada.com/blog/ai-powered-search/>
- Axis Communications, 2024-2025 – AXIS Scene Metadata datasheet and developer docs – <https://www.axis.com/dam/public/97/4f/9c/datasheet-axis-scene-metadata-en-US-500290.pdf>
- Milestone Systems, 2025 R1 – Milestone XProtect: searching for vehicles – <https://doc.milestonesys.com/2025R1/en-US/standard_features/sf_sc/sf_investigate/current/sc_searchinginscvehicles.htm>
- AxxonSoft – Axxon One documentation: vehicle search – <https://docs.axxonsoft.com/confluence/x/h6QIDg>
- BriefCam, 2023 – BriefCam Federal Capabilities Statement – <https://www.briefcam.com/wp-content/uploads/2025/06/BriefCam-FederalCapabilitiesStatement-2023.pdf>
- Plate Recognizer – Plate Recognizer: Vehicle Attributes / Accessories – <https://platerecognizer.com/vehicle-attributes/>
- Liu et al. – MVP: Multi-grained Vehicle Parsing dataset – <http://xinchenliu.com/MVP.html>
- Wang et al., IEEE T-ITS 2023 – CarDD: A New Dataset for Vision-based Car Damage Detection – <https://arxiv.org/abs/2211.00945>
- tesseract-ocr project – Tesseract FAQ (old) – <https://github.com/tesseract-ocr/tessdoc/blob/main/tess3/FAQ-Old.md>
- Qdrant – Qdrant docs: Indexing, Vectors, Filtering – <https://qdrant.tech/documentation/concepts/indexing/>
- Ultralytics – Ultralytics coco.yaml – <https://github.com/ultralytics/ultralytics/blob/main/ultralytics/cfg/datasets/coco.yaml>

### Úskalia (noc, svetlo, hodnotenie)

- Orrú et al., 2026 – Revisiting Vehicle Color Recognition in Long-Tailed Surveillance Scenarios (Sec. 3.4, 4.3) – <https://arxiv.org/html/2606.13625>
- Hsieh et al., 2012 (ISCAS) / 2015 (IEEE Sensors Journal) – Vehicle color classification under different lighting conditions through color correction – <https://scholar.nycu.edu.tw/en/publications/vehicle-color-classification-under-different-lighting-conditions-/>
- van de Weijer, Gevers, Gijsenij, 2007 – Edge-Based Color Constancy (IEEE TIP 16(9):2207-2214) – <https://thoth.inrialpes.fr/people/vandeweijer/papers/ColorConstancyIP.pdf>
- Hu, Wang, Lin, 2017 – FC4: Fully Convolutional Color Constancy with Confidence-weighted Pooling (CVPR 2017) – <https://openaccess.thecvf.com/content_cvpr_2017/papers/Hu_FC4_Fully_Convolutional_CVPR_2017_paper>
- Afifi, Brown, 2019 – What Else Can Fool Deep Learning? Addressing Color Constancy Errors on Deep Neural Network Performance (ICCV 2019) – <https://arxiv.org/abs/1912.06960>
- Axis Communications (white paper, n.d.) – IR in surveillance (Axis white paper) – <https://whitepapers.axis.com/en-us/ir-in-surveillance>
- wxupjack (GitHub gist, n.d.) – isGrayImg gist (gray/infrared frame detection) – <https://gist.github.com/wxupjack/1b0bfbdd6700f69eb42fad1c86324ddf>
- Wikipedia, accessed 2026 – Chroma subsampling (Wikipedia) – <https://en.wikipedia.org/wiki/Chroma_subsampling>
- Dodge, Karam, 2016 – Understanding How Image Quality Affects Deep Neural Networks – <https://arxiv.org/abs/1604.04004>
- Hendrycks, Dietterich, 2019 – Benchmarking Neural Network Robustness to Common Corruptions and Perturbations – <https://arxiv.org/abs/1903.12261>
- Ultralytics (dataset by G. Russo), 2024 – Carparts Segmentation Dataset (Ultralytics docs / carparts-seg.yaml) – <https://docs.ultralytics.com/datasets/segment/carparts-seg/>
- Guo, Pleiss, Sun, Weinberger, 2017 – On Calibration of Modern Neural Networks – <https://arxiv.org/abs/1706.04599>
- Hendrycks, Gimpel, 2017 – A Baseline for Detecting Misclassified and Out-of-Distribution Examples in Neural Networks – <https://arxiv.org/abs/1610.02136>
- Geifman, El-Yaniv, 2017 – Selective Classification for Deep Neural Networks – <https://arxiv.org/abs/1705.08500>
- Liu, Yan, Ouyang, 2017 – Quality Aware Network for Set to Set Recognition – <https://arxiv.org/abs/1704.03373>
- Gao, Nevatia, 2018 – Revisiting Temporal Modeling for Video-based Person ReID – <https://arxiv.org/abs/1805.02104>
- Laroca, Estevam, Britto Jr., Minetto, Menotti, 2023 – Do We Train on Test Data? The Impact of Near-Duplicates on License Plate Recognition (IJCNN 2023) – <https://arxiv.org/abs/2304.04653>
- scikit-learn developers, accessed 2026 – scikit-learn: StratifiedGroupKFold / model evaluation (balanced accuracy) – <https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.StratifiedGroupKFold.html>
- PyTorch tutorials, accessed 2026 – PyTorch Benchmark recipe (torch.utils.benchmark) – <https://pytorch.org/tutorials/recipes/recipes/benchmark.html>
- Reddi et al., 2019 – MLPerf Inference Benchmark – <https://arxiv.org/abs/1911.02549>
- NVIDIA, accessed 2026 – NVIDIA TensorRT documentation: Best Practices (performance) – <https://docs.nvidia.com/deeplearning/tensorrt/latest/performance/best-practices.html>
