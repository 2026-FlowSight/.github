"""Text na prednes + tabulky vysledkov -> prezentacia_text.docx. Cisla tabulky 1 sa citaju z results/metrics_c8.json."""
import json
from pathlib import Path
from docx import Document
from docx.shared import Pt

HERE = Path(__file__).resolve().parent.parent
OUT = HERE / "prezentacia_text.docx"
M = json.loads((HERE / "results" / "metrics_c8.json").read_text(encoding="utf-8"))

METHODS = [  # nazov, skupina, co robi
    ("mean_palette", "pravidlá", "priemerná farba auta → najbližšia farba ručnej palety"),
    ("mean_learned", "pravidlá", "priemerná farba → paleta zistená z príkladov"),
    ("hsv_rules", "pravidlá", "pevné HSV pravidlá pre každý pixel (návrh DEV10)"),
    ("hsv_sural", "pravidlá", "HSV pravidlá, hranica sivá/farebná podľa jasu (Sural 2002)"),
    ("kmeans_palette", "pravidlá", "najväčšia skupina podobných pixelov → paleta"),
    ("kmeans_learned", "pravidlá", "to isté s paletou z príkladov"),
    ("hist_knn", "histogram + ML", "najpodobnejšie známe autá, hlasovanie (ZÁLOHA)"),
    ("hist_logreg", "histogram + ML", "logistická regresia"),
    ("hist_svm", "histogram + ML", "SVM (hranice medzi farbami), so StandardScaler"),
    ("hist_svm_full", "histogram + ML", "ako hist_svm, ale celý výrez aj s cestou"),
    ("hist_xgb", "histogram + ML", "XGBoost (veľa rozhodovacích stromov)"),
    ("hist_svm_ns", "histogram + ML", "SVM bez StandardScaler"),
    ("hist_knn_wb", "histogram + ML", "hist_knn + odstránenie modrého nádychu"),
    ("hist_svm_ns_wb", "histogram + ML", "hist_svm_ns + odstránenie modrého nádychu"),
    ("hist_xgb_wb", "histogram + ML", "hist_xgb + odstránenie modrého nádychu"),
    ("mnv3s", "neurónová sieť", "MobileNetV3-Small, doučená (VYBRANÁ)"),
    ("mnv3l", "neurónová sieť", "MobileNetV3-Large, doučená"),
    ("clip_zs", "veľký model", "CLIP bez učenia („je to červené auto?“)"),
    ("clip_probe", "veľký model", "CLIP + malý naučený klasifikátor"),
]

TEXT = [
    ("Úloha", "Mal som úlohu SCRUM-9, Klasifikátor farieb a features. Cieľ bol zistiť, ako z výrezu auta, ktorý dostaneme "
     "z detektora YOLO, určiť jeho farbu, aby sa dala uložiť do databázy Qdrant a dalo sa podľa nej hľadať, napríklad "
     "„všetky červené autá medzi 15:00 a 16:00“. Výstupom mala byť funkcia get_color a porovnanie metód: ktorá je "
     "najpresnejšia a najrýchlejšia. Podmienky boli aspoň 8 farieb, aspoň 80 % správne pri jasných farbách, menej ako "
     "50 milisekúnd na auto, a podľa pokynu kapitána to musí bežať len na procesore, nie na grafickej karte."),
    ("Ako to robia iní", "Najprv som pozrel, ako to robia komerčné kamerové systémy: Axis má 7 farieb, Milestone, ktorý "
     "používa Pezinok, má 8, Hikvision a Dahua 11 až 12. Všetky majú spoločné to, že keď si nie sú isté alebo je noc, "
     "farbu nehlásia. Preto som zobral 8 farieb, ako Milestone, plus možnosť „neznáma“."),
    ("Dáta a anotácie", "Použil som verejný dataset RoundaboutHD s 821 autami z kruhového objazdu, 433 áut z našich "
     "videí a 46 výrezov z repozitára. Aby sa dalo merať, každé auto potrebuje správnu farbu, teda anotáciu. Tú urobili "
     "tri nezávislé inštancie AI modelu Claude naslepo: dve označili všetky autá, a keď sa nezhodli, rozhodla tretia. "
     "Zhodli sa v 94 % prípadov. Ručnú kontrolu vzorky človekom mám v ďalších krokoch."),
    ("Porovnanie metód", "Porovnal som 19 metód zo štyroch skupín. Prvá sú ručné pravidlá, napríklad podľa odtieňa, "
     "sýtosti a jasu, teda HSV. Druhá je histogram farieb, čiže koľko pixelov má akú farbu, so strojovým učením. Tretia "
     "je malá neurónová sieť MobileNet. Štvrtá je veľký model CLIP. Testoval som tak, aby to isté auto nikdy nebolo v "
     "učení aj v teste, a zvlášť som meral, ako to funguje na našich kamerách z Pezinka."),
    ("Výsledky (tabuľka 1)", "Ručné pravidlá majú len 30 až 50 %, lebo naše výrezy sú malé a z kompresovaného videa, "
     "farby sú vyblednuté a pravidlá skoro všetko označia ako modré. CLIP má 59 % a je pomalý, 65 milisekúnd. Histogram "
     "s metódou najbližších susedov má 81 % za 1,4 milisekundy. MobileNetV3-Small má 85 %, pri autách s jasnou farbou "
     "97 %, a trvá 6 milisekúnd na procesore."),
    ("Čo som vybral a prečo", "Vybral som MobileNetV3-Small. Spĺňa všetky podmienky a pri novej kamere je výrazne lepší "
     "ako histogram, 66 oproti 51 %. Väčšia verzia Large je len o necelé 3 body lepšia, čo je v rámci chyby merania, a je "
     "pomalšia. Histogram s najbližšími susedmi som nechal ako zálohu, ak by sme nechceli používať neurónovú sieť. "
     "Pôvodne som vybral práve histogram, lebo som predpokladal, že neurónová sieť bude na procesore pomalá. Zmeral som "
     "to, vyšlo 6 milisekúnd, tak som rozhodnutie zmenil."),
    ("Po farbách (tabuľka 2)", "Najlepšie rozpozná červenú, bielu a sivú. Najčastejšia chyba je zámena čiernej a modrej, "
     "lebo kamery v Pezinku majú modrý nádych a tmavé auto v tieni vyzerá modro. Zelené a hnedé autá sú v našich videách "
     "len po troch, takže tie sa overiť nedajú."),
    ("Hlavné zistenie", "Najväčší problém nie je metóda, ale rozdiel medzi kamerami. Model, ktorý naše kamery nevidel, má "
     "len 66 %, s našimi autami v učení 85 %. Z každej novej kamery preto treba označiť pár stoviek áut."),
    ("Čo to vie teraz", "Funkcia get_color dostane výrez auta a vráti farbu a istotu, napríklad „biela, 84 %“. Ak je noc, "
     "infračervená kamera, príliš malý výrez alebo istota pod 50 %, vráti „neznáma“, a zároveň uloží druhú "
     "najpravdepodobnejšiu farbu, aby sa dalo hľadať aj vtedy. Noc rozpozná: zo 8 nočných záberov zachytil 7 a ani jeden "
     "z 433 denných omylom nevyradil. Výsledok je pripravený na uloženie do Qdrantu."),
    ("Ďalšie kroky", "Ručne skontrolovať asi 100 anotácií, označiť autá z ďalších kamier v Pezinku, zmerať rýchlosť priamo "
     "na ich počítači a zapojiť funkciu do úlohy DEV10."),
]

COLORS = [
    ["Farba", "Áut v teste", "Recall", "Precision", "Poznámka"],
    ["červená", "45", "100 %", "97,8 %", "najľahšia"],
    ["biela", "92", "93,5 %", "93,5 %", ""],
    ["strieborná/sivá", "153", "88,9 %", "93,8 %", "občas čierna alebo biela"],
    ["čierna", "98", "74,5 %", "73,0 %", "zamieňa s modrou"],
    ["modrá", "73", "71,2 %", "68,4 %", "zamieňa s čiernou"],
    ["žltá/oranžová", "8", "87,5 %", "77,8 %", "málo dát"],
    ["zelená", "3", "100 %", "100 %", "príliš málo dát, neoveriteľné"],
    ["hnedá/béžová", "3", "0 %", "0 %", "príliš málo dát, neoveriteľné"],
]

GOALS = [
    ["Cieľ", "Požiadavka", "Dosiahnuté", "Splnené"],
    ["Počet farieb (DEV10)", "aspoň 8", "8 + „neznáma“", "áno"],
    ["Presnosť na jasných farbách (DEV10)", "aspoň 80 %", "97,4 % (117 áut)", "áno"],
    ["Presnosť na všetkých našich výrezoch", "–", "84,6 % (interval 81,3–87,6 %)", "–"],
    ["Rýchlosť (DEV12)", "menej ako 50 ms", "6,6 ms (celá funkcia get_color)", "áno"],
    ["Pokyn kapitána", "len CPU, nenáročné", "len CPU, aj 1 jadro 5,6 ms, model 6,3 MB", "áno"],
    ["Farba v Qdrante (DEV10)", "payload", "funkcia color_payload() pripravená", "pripravené, nezapojené"],
]

QA = [
    ("Kto robil anotácie?", "Tri nezávislé inštancie AI modelu Claude Sonnet 5.5 naslepo, väčšinové hlasovanie. Ručná kontrola vzorky je naplánovaná."),
    ("Prečo nie len HSV pravidlá?", "Na našich malých a kompresovaných výrezoch majú len 30–50 %, napríklad 79 % čiernych áut označia ako modré."),
    ("Beží to na CPU?", "Áno, 6,6 ms na auto na notebooku, aj na jednom jadre 5,6 ms. Záloha bez neurónovej siete má 1,4 ms."),
    ("Čo keď je noc?", "Funkcia vráti „neznáma“. Prepínač zachytil 7 z 8 nočných záberov a žiadny denný omylom."),
    ("Prečo nie väčší model?", "MobileNetV3-Large je lepšia len o 2,8 bodu, čo je v rámci chyby merania, a je pomalšia."),
    ("Je to v gite?", "Zatiaľ nie, pushnem po dohode."),
]


def table(doc, rows, widths=None):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Light Grid Accent 1"
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            cell = t.cell(r, c)
            cell.text = str(v)
            for p in cell.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(9)
                    run.font.bold = r == 0
    doc.add_paragraph()


def pct(v, part):
    x = v.get(part, {}).get("acc")
    return f"{x * 100:.1f} %".replace(".", ",") if x is not None else "–"


doc = Document()
doc.styles["Normal"].font.size = Pt(11)
doc.add_heading("R&D 05: Klasifikátor farieb – text na prezentáciu", 0)
doc.add_paragraph("Časť A je text na prečítanie (asi 2 minúty). Časť B sú tabuľky výsledkov. Časť C sú možné otázky.")

doc.add_heading("A. Čo povedať", 1)
for head, txt in TEXT:
    doc.add_heading(head, 2)
    doc.add_paragraph(txt)

doc.add_heading("B. Tabuľky výsledkov", 1)
doc.add_heading("Tabuľka 1: Všetkých 19 metód (zoradené podľa presnosti na našich kamerách)", 2)
doc.add_paragraph(
    "CV = presnosť pri teste po autách na všetkých dátach. Nová kamera = učenie len na verejných dátach, test na Pezinku. "
    "Naše kamery = učenie aj s časťou našich áut, test na zvyšku (hlavné číslo). CPU ms = čas na jedno auto (median).")
rows = [["#", "Metóda", "Skupina", "Čo robí", "CV", "Nová kamera", "Naše kamery", "CPU ms"]]
order = sorted(METHODS, key=lambda m: -M[m[0]]["mixed"]["acc"])
for i, (name, grp, what) in enumerate(order, 1):
    v = M[name]
    ms = f"{v['latency']['cpu_ms'][0]:.1f}".replace(".", ",")
    rows.append([i, name, grp, what, pct(v, "cv"), pct(v, "cross"), pct(v, "mixed"), ms])
table(doc, rows)

doc.add_heading("Tabuľka 2: Presnosť po farbách (vybraná metóda MobileNetV3-Small)", 2)
doc.add_paragraph("Recall = z áut tejto farby koľko určil správne. Precision = keď povedal túto farbu, koľkokrát mal pravdu.")
table(doc, COLORS)

doc.add_heading("Tabuľka 3: Splnenie cieľov", 2)
table(doc, GOALS)

doc.add_heading("C. Možné otázky a odpovede", 1)
for q, a in QA:
    p = doc.add_paragraph()
    p.add_run(q + " ").bold = True
    p.add_run(a)

doc.save(OUT)
print("ok", OUT)
