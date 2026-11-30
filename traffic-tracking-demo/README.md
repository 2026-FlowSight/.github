# Sledovanie premávky z viacerých kamier

Dashboard prehráva synchronizované klipy CityFlowV2 zo scén S01, S02 a S05. Zobrazuje ID vozidiel, časovú os každej kamery, ich približnú trasu a kontrolu prechodov podľa anotácií. Priečinok `mac_demo` obsahuje kód a výsledky 17 behov.

## Spustenie dashboardu na Macu

1. V Termináli sa presuň do tohto priečinka a priprav závislosti.

   ```bash
   brew install uv ffmpeg
   ./setup-upstream.sh
   uv venv --python 3.11 .venv
   uv pip install --python .venv/bin/python -r mac_demo/requirements-dashboard.txt
   ```

2. Stiahni AIC22 Track 1 Dataset ako ZIP. Skript z archívu pripraví videá, anotácie a mapové podklady pre všetkých päť úsekov, potom načíta uložené výsledky. [Oficiálny archív CityFlowV2](https://www.aicitychallenge.org/2022-track1-download/)

   ```bash
   .venv/bin/python mac_demo/build_dashboard.py --archive "~/Downloads/AIC22_Track1_MTMC_Tracking.zip"
   .venv/bin/python mac_demo/dashboard/serve.py --port 8767 --open
   ```

   Ak máš pôvodné klipy pripravené, môžeš použiť `.venv/bin/python mac_demo/build_dashboard.py --prepared-data /cesta/k/mac_demo/data`. Stiahneš si tak archív iba pri novej inštalácii.

3. V dashboarde vyber **S05 → 0:00–6:22,4 → Výsledky modelu → Pamäť medzi c025 a c026**. Prechod pôvodného ID326 je v tomto behu pod **ID113**. [Dashboard s ID113](http://127.0.0.1:8767/?scene=S05&clip=S05_0_1912f&mode=tracker&run=s05PairMemory&id=113)

## Výsledky S05

| Správne prepojenia podľa anotácií | Súvislé sledovanie | Pamäť medzi c025 a c026 |
| --- | ---: | ---: |
| c026 → c025 | 3 | 15 |
| c025 → c026 | 18 | 23 |
| Celkovo na dvojici | 21 zo 72 | 38 zo 72 |

Podrobné výsledky sú v `mac_demo/run_*/metrics.json`, `cross_camera_links.csv` a v exportoch `mtmc.txt` pre jednotlivé kamery. [Výsledky dlhého behu S05](mac_demo/run_s05_0_1912f_continuity_pair_memory/metrics.json)

## Nový beh trackera

Na spracovanie videa treba aj plné závislosti a váhy. `uv` používa Python 3.11 a kompilácia `cython-bbox` potrebuje Xcode Command Line Tools.

```bash
uv pip install --python .venv/bin/python -r mac_demo/requirements-mac.txt
```

- Ulož `yolov5s.pt` z vydania v6.1 ako `mac_demo/models/yolov5s-v6.1.pt`. [YOLOv5 v6.1](https://github.com/ultralytics/yolov5/releases/tag/v6.1)
- Z archívu autora ulož `opts.yaml` a `net_19.pth` do `mac_demo/models/resnet50_mixstyle/`. [Váhy ResNet50](https://drive.google.com/file/d/1STbsacssLtlHpUesNzuTeUPrfMlWbSKu/view)

Po príprave klipov spusti tieto príkazy z tohto priečinka.

```bash
.venv/bin/python -u mac_demo/run_demo.py --scene S05 --duration 382.4
.venv/bin/python mac_demo/match_lanes.py --scene S05 --duration 382.4 --handoff --s05-pair-memory
.venv/bin/python mac_demo/score.py --scene S05 --duration 382.4 --results-dir mac_demo/run_s05_0_1912f_continuity_pair_memory
.venv/bin/python mac_demo/dashboard/export_data.py --scene S05 --duration 382.4
```

Príkaz `run_demo.py --scene S05 --duration 382.4 --smoke` spracuje prvých 100 snímok každej kamery a uloží ich do samostatného priečinka. Podrobnosti ďalších režimov nájdeš v [návode k trackeru](mac_demo/README.md) a [návode k dashboardu](mac_demo/dashboard/README.md).

## Zdroje

- Videá, pôvodné anotácie a kalibrácie sa pripravia lokálne z oficiálneho archívu podľa [licencie CityFlowV2](https://www.aicitychallenge.org/wp-content/uploads/2022/02/Dataset-License-AIC2022.pdf).
- Kód trackera sa inštaluje z [vehicle_mtmc](https://github.com/regob/vehicle_mtmc) na commite `39c2f2fe1f623d28783c29a3b8c5822efa9467dc`. Lokálne zmeny sú v `mac_demo/patches`.
- Mapové výrezy v `mac_demo/dashboard/source` sú © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) pod licenciou [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
