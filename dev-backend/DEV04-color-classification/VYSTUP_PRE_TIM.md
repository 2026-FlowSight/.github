Naša úloha SCRUM-23 / DEV04 bola implementovať klasifikáciu farby vozidla z tesného výrezu kamery. Výsledok sa mal uložiť ako pole `color` do Qdrantu, aby sa dal použiť pri vyhľadávaní vozidiel. Zadanie požadovalo aspoň osem farebných kategórií, nenáročný beh na CPU a minimálne 80 % správnych výsledkov pri jasných farbách.

Lokálny modul je implementovaný, otestovaný a schválený nezávislou revíziou. Je pripravený na napojenie do DEV01. Zápis do lokálneho Qdrantu máme overený. Spoločná pipeline DEV01 a overenie pezinockých kamier zostávajú ďalším krokom.

Najprv sme preverili existujúce výskumné podklady a zopakovali porovnanie metód. Testovali sme pevné a adaptívne HSV pravidlá, histogramy so SVM, kNN a logistickou regresiou aj vplyv tréningových dát RoundaboutHD. Staršie výsledky MobileNetu sa pri opakovaní nepotvrdili, preto sme jeho odporúčanie ďalej neopierali o pôvodné čísla.

Vo finálnom prototype sme zachovali regionálne HSV príznaky a sedem najbližších susedov s hlasovaním podľa vzdialenosti. HSV opisuje odtieň, sýtosť a jas. Výrez rozdelíme na tri oblasti a opíšeme ich histogramami a niekoľkými charakteristikami sýtosti a jasu. Samostatné posúdenie oblastí pomáha pracovať s oknami, tieňmi a pozadím. Nový výrez potom porovnáme s označenými tréningovými príkladmi.

Model podporuje bielu, striebornú/sivú, čiernu, červenú, modrú, zelenú, žltú/oranžovú a hnedú/béžovú. Trénuje sa samostatne a uloží do NPZ. Pri použití sa tento model načíta zo súboru. Má približne 1,1 MB a spracovanie jedného výrezu na našom notebooku trvá približne 3 ms na CPU.

Pri kalibračnom porovnaní sme každé video rozdelili podľa číselného poradia trackov. Prvých 60 % tvorilo kalibráciu, ďalších 10 % medzeru a posledných 30 % hodnotenie. Kalibrácia mala 257 trackov a hodnotená časť 131 trackov. Z nich bolo 28 označených ako jasné. Vývojové porovnanie kandidátov prebehlo v dvoch ďalších rozdeleniach vnútri kalibračnej časti.

| Metóda na rovnakých 28 jasných výrezoch | Správne | Presnosť |
|---|---:|---:|
| Adaptívne HSV pravidlá | 18/28 | 64,3 % |
| HSV histogram + SVM | 22/28 | 78,6 % |
| Regionálne HSV + 7-NN | 26/28 | 92,9 % |

V širšej päťblokovej validácii s medzerami okolo testovacieho bloku sme dosiahli 100/110 jasných správne, teda 90,9 %. Pri započítaní aj nejasných výrezov to bolo 330/430, teda 76,7 %. (Čísla sú prepočítané 25. 11. po prechode RoundaboutHD na farby autorov.) Požiadavka 80 % sa v zadaní vzťahuje na jasné farby.

Výber má kompromis. Lokálne SVM patrilo medzi silné vývojové alternatívy. Lokálna kalibrácia však obsahovala iba jeden zelený a jeden hnedý/béžový track, preto RoundaboutHD poskytuje dôležité tréningové zastúpenie zriedkavých kategórií. Uchovali sme zafixovaný regionálny model a zdokumentovali aj výsledky ostatných možností.

Zistili sme výraznú závislosť od kamery. Pri úplnom vynechaní jedného videa z tréningu dosiahol regionálny model 61/110 jasných správne, teda 55,5 %. Nová kamera preto potrebuje lokálnu kalibráciu a samostatný test. Zo 110 jasných výrezov pochádza 101 z príjazdu a deväť z diaľnice. PTZ nemá jasné testovacie príklady. Presnosť zelenej a hnedej/béžovej zostáva nedostatočne overená.

Tieto čísla sú retrospektívne výsledky na existujúcich AI anotáciách. Videá sme videli už počas predchádzajúcich experimentov. Nominálny 95 % interval pre blokovú validáciu je 84,1–95,0 %, pričom výrezy z rovnakej kamery a možné opakovania vozidla môžu byť závislé. Čerstvé video s ručne overenými farbami poskytne ďalšie nezávislé meranie.

Praktický výstup obsahuje klasifikátor, uložený model, tréningový príkaz, hodnotiace skripty, päť JSON reportov a Qdrant adaptér. Overili sme pridanie farby pri vložení bodu aj aktualizáciu existujúceho bodu. Pôvodný embedding a ostatné metadáta sa zachovajú. CLI vyžaduje explicitný model alebo vedome zvolený jednoduchší HSV variant.

Prešlo deväť automatických testov. Claude Opus 5.5 s úsilím high vykonal tri revízie cez MCP, zopakoval testy a merania, preveril uložený model a zápis do Qdrantu a schválil lokálny DEV04 v uvedenom rozsahu. Po revíziách sme doplnili reprodukovateľný výber metód, uloženie modelu, intervaly neistoty a presnejší popis obmedzení.

Na napojenie do tímovej pipeline treba pri bežnom zápise doplniť `color` do payloadov `vehicles_reid` a `vehicles_dashboard`. Farba sa počíta z najväčšieho kvalitného tesného výrezu vozidla. Pri novom najlepšom výreze sa prepočíta, pri aktualizácii iných pohľadov sa prenesie existujúca farba. V aktuálnom DEV01 je zatiaľ prázdny README. Pre Pezinok následne vykonáme kalibráciu a test na miestnych dátach v prostredí povolenom dohodou s mestom.

V úlohe SCRUM-28 sme preverili únik dát (data leakage), teda situáciu, keď model testujeme na aute, ktoré už videl pri tréningu. V RoundaboutHD je to isté auto pod `R_train_X` aj `R_test_X` a má výrezy z viacerých kamier. Staré delenie podľa kľúča preto mohlo dať iné zábery toho istého auta do tréningu aj testu.

Za správnu farbu v RoundaboutHD odteraz berieme farby od autorov datasetu (`Vehicle_statistic.xlsx`), nie našu AI anotáciu. Nákladné autá majú farbu ťahača (vozidla, ktoré ťahá), nie nákladu za ním. Každý výrez sme cez SCT track spárovali s riadkom autorov. Delíme po celých autách: číslo auta spojené s globálnym ID z viacerých kamier, takže všetky kamery a uhly jedného auta sú spolu v tréningu alebo spolu v teste. Odstránili sme pixelovo totožné kópie a deväť áut, ktoré majú u autorov na rôznych kamerách rôznu farbu. Zostalo 479 áut a 3 051 výrezov. Hodnotíme v piatich kolách: v každom kole sa trénuje na 80 % áut (asi 383) a testuje na zvyšných 20 % (asi 96), každé auto je v teste práve raz a nikdy zároveň v tréningu. Samostatnú validačnú časť nemáme, lebo na RoundaboutHD nič neladíme: metóda a 7 susedov sú pevne dané zo SCRUM-23.

Po oprave úniku je správne 83,7 % všetkých výrezov (s únikom 89,0 %) a 87,7 % jasných. Hlavná alebo druhá farba sedí v 94,4 %. Hlasovanie všetkých výrezov jedného auta dáva 86,8 %. Požiadavka 80 % je splnená.

Pravidlo jednej snímky každých 10 sekúnd by únik neodstránilo. Až 54 % dvojíc výrezov toho istého auta je od seba 10 s a viac a auto sa často vráti na ďalšej kamere. Tréning iba z jednej snímky na auto presnosť zhoršil na 78,7 %. Viac fotiek toho istého auta v tréningu neškodí, škodí to isté auto v tréningu aj v teste.

Uhol záberu odhadujeme z pomeru strán výrezu. Spredu alebo zozadu je presnosť 82,2 %, šikmo 84,3 % a z boku 84,1 %, model teda funguje aj z boku. Pri kamere, ktorú model pri tréningu nevidel, klesne presnosť na 77,8 %. Nová kamera teda potrebuje vlastné overenie.

Model teraz ukladá aj druhú najpravdepodobnejšiu farbu: `color`, `color_conf`, `color_alt` a `color_alt_conf`. Pri istote 0,8 a viac je hlavná farba správne v 92,0 % prípadov. Pri istote 0,5 až 0,8 iba v 62,4 %, ale hlavná alebo druhá v 91,5 %. Vyhľadávanie preto odporúčame podľa hlavnej alebo druhej farby (`color_filter`).

Slabé miesta: nákladné autá majú iba 53,3 %, lebo model hodnotí celý výrez aj s nákladom, autori však iba ťahač. Navrhujeme pri nákladiakoch (typ z DEV06) hodnotiť iba ťahač. Slabé ostávajú aj zelená, hnedá/béžová a žltá/oranžová, lebo u autorov je iba 5, 7 a 7 takých áut. Najčastejšia zámena je strieborná ↔ čierna.

Minútové demo klipy RoundaboutHD obsahujú autá, ktoré pôvodný model videl pri tréningu. Pre demo preto máme pripravený model `color-roundabout-demo-safe.npz` bez týchto áut. Na nich dosahuje 76,9 % správne. Podrobnosti a príkazy sú v IMPLEMENTATION.md v časti SCRUM-28 a čísla v `results/vehicle-cv.json`. Automatických testov je teraz dvanásť a všetky prechádzajú.

Na krátku technickú ukážku možno v priečinku DEV04 spustiť testy a reprodukciu blokovej validácie. Potrebné lokálne dáta sú pri R&D 05 a závislosti sú uvedené v `requirements.txt`.

```powershell
python -m unittest -v test_dev04
python evaluate.py ../../rd-research/05-color-classification/labels.csv --blocked-video-cv --require regional-hsv-knn
python evaluate.py ../../rd-research/05-color-classification/labels.csv --vehicle-cv --output results/vehicle-cv-repeat.json
```
