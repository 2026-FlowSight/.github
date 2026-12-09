# Nezávislá revízia DEV04

Claude Opus 5.5 s úsilím high vykonal dve revízie cez MCP agent-link dňa 17. novembra 2026.

Prvá revízia `claude-a7b27b` vyžiadala reprodukovateľný výber metód, širšiu validáciu s intervalmi neistoty, explicitný výber klasifikátora a uložený model. Druhá revízia `claude-75a8fc` po zapracovaní zmien uviedla verdikt **APPROVED** pre lokálny DEV04 na referenčných zdrojoch, s najsilnejším podkladom pre príjazdovú kameru.

Reviewer zopakoval 9 testov, skontroloval zhodu hashov piatich JSON reportov so zdrojovým kódom a anotáciami a načítal uložené NPZ. Overil odmietnutie pickle polí, neplatného tvaru príznakov, konfliktu model/fallback a chýbajúcej kolekcie. Pri UUID bode potvrdil zachovanie embeddingu aj ostatných metadát. Uložený model zopakoval 26/28 jasných a 100/131 všetkých správne.

Záverečné pripomienky sú zapracované do IMPLEMENTATION.md. PTZ má neoverenú presnosť, diaľnica malú vzorku a zriedkavé farby nedostatočné testovacie zastúpenie. Funkčný test syntetických farieb je oddelený od hodnotenia uloženého modelu na skutočných vozidlách. Artefakt eviduje vstupné kalibračné zdroje. Hodnotenia majú retrospektívny exploratívny charakter.

Schválený rozsah zahŕňa klasifikátor ôsmich kategórií, NPZ, payload adaptér, aktualizáciu existujúceho Qdrant bodu a CLI. Integrácia DEV01 a kalibrácia Pezinka vyžadujú príslušný kód a čerstvé lokálne dáta. Qdrant klient počas testov vydal upozornenie zo svojho interného SQLite overenia, testy prešli.

## Záverečná priama revízia

Claude Opus 5.5 (high) dňa 17. novembra 2026 priamo skontroloval finálne súbory po premenovaní kľúča na `calibration_input_sources` a pregenerovaní modelu. Verdikt: **APPROVED** pre lokálny DEV04 v rovnakom rozsahu.

- Testy: `python -m unittest -v test_dev04` prešlo 9/9 so systémovým Python 3.13.1 a izolovaným qdrant-client 1.20.0.
- Hashe: SHA-256 súborov `evaluate.py`, `color_classifier.py` a `labels.csv` sa zhodujú s provenienciou všetkých piatich JSON v `results/`.
- Model: NPZ sa načíta s `allow_pickle=False`, má 3 490 riadkov × 168 príznakov float32. Manifest obsahuje `calibration_input_sources` a hash labels aj kalibračného členstva sa zhoduje. Uložený model zopakoval 26/28 jasných a 100/131 všetkých výrezov, kľúče testu zodpovedajú `calibrated-video.json`.
- Reprodukcia: `--blocked-video-cv --require regional-hsv-knn` vrátil kód 0 a JSON bajtovo zhodný s uloženým (102/110, Wilson 86,3–96,3 %). `--select` zopakoval presne 26 z 28 kandidátov vrátane zafixovaného variantu (25/28, 81/129). Kandidáti `regional-logit-roundabout1-local1` a `histogram-logit-roundabout1-local1` sa líšili o jeden výrez. Uložený JSON sme neprepísali.
- CLI: Zápis na disk s reálnym NPZ na UUID bode zmenil iba `color`, ostatné metadáta a vektor zostali zachované. Kombinácia `--model` a `--fallback-hsv` skončila kódom 2.
- Úprava: Do IMPLEMENTATION.md pribudla poznámka o nedeterminizme dvoch logit ablácií. Kód, model ani výsledky sa nemenili.

## Kontrola SCRUM-28 (24. novembra 2026)

Ide o vlastnú kontrolu autora, nie o nezávislú revíziu.

- Testy: `python -m unittest -v test_dev04` prešlo 12/12 s Python 3.13 a qdrant-client v izolovanom prostredí. Pribudli testy druhej farby, filtra hlavná/druhá farba a identity `R_train_X` = `R_test_X`.
- `benchmark_mixed_split.py` po presune spoločných funkcií do `evaluate.py` dal výsledok zhodný s pôvodným JSON, okrem hashov kódu a času behu.
- `--vehicle-cv` zopakovaný dvakrát s rovnakými číslami. `train_model.py --demo-safe` overil zhodu predikcie po uložení a načítaní NPZ.
- `--roundabout-cv` teraz delí podľa čísla vozidla a odstraňuje pixelové duplikáty. Starý výsledok 90,8 % bol ovplyvnený únikom, nový je 87,2 %.
- `models/color-regional-v1.npz` sa nemenil.

## Prechod na farby autorov (25. novembra 2026)

Vlastná kontrola autora, nie nezávislá revízia.

- Pravda pre RoundaboutHD = `Vehicle_statistic.xlsx` (nákladiaky podľa farby ťahača, nie nákladu). `build_author_labels.py` spároval všetkých 3 257 výrezov s SCT trackom bez nejednoznačnosti (pri zhode veľkosti vyhráva najbližšia veľkosť).
- Auto = číslo ReID spojené s globálnym ID a SCT trackom. Test overuje, že `R_train_X` a `R_test_X` sú jedno auto.
- Všetky JSON v `results/` a oba modely pregenerované. Starý stav je zálohovaný mimo repozitára. Projektové videá: 26/28 nezmenené, bloková validácia 102/110 → 100/110, vynechané video 59/110 → 61/110, SVM na RoundaboutHD 87,2 % → 85,2 %.
- `--vehicle-cv`: 83,7 % všetkých, 87,7 % jasných, hlasovanie po autách 86,8 %. `cv_preds` pre prezentáciu zopakoval 83,7 % s rovnakými foldmi.
