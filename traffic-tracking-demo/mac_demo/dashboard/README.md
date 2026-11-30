# Sledovanie vozidiel v CityFlowV2

Po [príprave dát a exporte dashboardu](../../README.md#spustenie-dashboardu-na-macu) vo Finderi dvakrát klikni na `spusti-dashboard.command`. Dashboard sa otvorí v predvolenom prehliadači. Nechaj otvorené okno Terminálu, kým dashboard používaš. Prehrávanie aj mapa fungujú offline.

- V prepínači **Miesto** vyber **S01** pre Northwest Arterial × John F. Kennedy Road, **S02** pre Dodge Street × Century Drive alebo **S05** pre dve križovatky na University Avenue. Všetky záznamy na danom mieste používajú spoločný čas.
- Zobrazenie **Anotácie CityFlow** označuje všetky vozidlá, ktoré dataset anotoval v aktuálnej snímke každej kamery. Kliknutím na rámček vyberieš jeho trasu na mape pri rovnakom čase. Výber v zozname **ID vozidla** preskočí na prvý výskyt v klipoch.
- V zobrazení **Výsledky modelu** vyber **Pamäť a prechody**. Pod časovou osou vidíš prechody vybraného ID s kontrolou podľa CityFlow. Kliknutie na prechod preskočí na jeho začiatok v cieľovej kamere.
- Na S02 môžeš porovnať pôvodný výsledok s verziou **So smerom jazdy**. Pri **ID 38** vidíš, že z dvojice anotácií **134 / 111** vzniklo správne spojenie **134 / 134**.
- Pod videami má každá kamera vlastný riadok na spoločnej časovej osi. Farebný úsek označuje výskyt vybraného auta. Kliknutie na riadok preskočí na jeho prvý výskyt v danej kamere. Keď je vybratá hlavná časová os, šípky posúvajú o jednu snímku.
- Pod riadkami vidíš prestávky alebo prekrytia medzi súvislými pozorovaniami v rôznych kamerách. Z výsledku modelu môžeš prejsť na anotácie potvrdeného auta tlačidlom **Anotácie ID**.
- V párovaní **Pamäť vzhľadu** prerušovaný rámček, úsek časovej osi a čiara na mape označujú odhad počas krátkeho výpadku. Tlačidlo **Preskočiť na odhad** otvorí prvý taký úsek pre vybrané ID.
- Na mape farba spája záber so zodpovedajúcou stopou a šípky ukazujú smer jazdy. Plný bod s bielym okrajom ukazuje polohu auta v aktuálnom čase. Prázdny kruh označuje jeho poslednú známu polohu.
- Filter **Chybné** zobrazí potvrdené chyby aktuálnej verzie.

S01 a S02 majú dvojminútové klipy. S05 má aj súvislý klip 0:00–6:22,4. S01 má päť kamier a spoločný výrez od času 2,235 s. S02 a S05 používajú po štyri kamery a klipy od začiatku jednotlivých záznamov. CityFlow označuje iba časť premávky. Tabuľka ukazuje výsledky podľa vybraného párovania a počíta každé správne prepojené anotované auto raz. Prehrávanie používa časové posuny z datasetu. Trasa je odhad pozorovaných bodov z kalibrácie kamier. Medzi zábermi ostávajú nepozorované úseky prázdne. Približné polohy a smery kamier vychádzajú zo schémy CityFlowV2 pod tlačidlom **Schéma kamier**.

Ak chceš server spustiť ručne, z koreňového priečinka projektu zadaj príkaz:

```bash
.venv/bin/python mac_demo/dashboard/serve.py
```

Potom otvor adresu, ktorú vypíše terminál. Po novom behu trackera a vyhodnotení obnovíš údaje dashboardu príkazom `.venv/bin/python mac_demo/dashboard/export_data.py --scene S01`. Rovnaký príkaz funguje aj pre S02 a S05.

Videá a schémy kamier pochádzajú z [CityFlowV2](https://www.aicitychallenge.org/2022-track1-download/). Výrezy mapových podkladov v `source/` sú z [OpenStreetMap](https://www.openstreetmap.org/copyright) pod licenciou [ODbL](https://opendatacommons.org/licenses/odbl/1-0/).
