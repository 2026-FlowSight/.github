"""Prezentacia k ulohe R&D 05 -> prezentacia_uloha.pptx (bez obrazkov vyrezov: NDA). Cisla z REPORT.md / results/metrics_c8.json."""
from pathlib import Path
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
from pptx.util import Inches, Pt

OUT = Path(__file__).resolve().parent.parent / "prezentacia_uloha.pptx"
prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.33), Inches(7.5)


def slide(title, bullets=None, table=None, notes="", size=20, bh=5.5):
    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = title
    s.shapes.title.text_frame.paragraphs[0].font.size = Pt(30)
    top = 1.4
    if bullets:
        tf = s.shapes.add_textbox(Inches(0.6), Inches(top), Inches(12.1), Inches(bh)).text_frame
        tf.word_wrap = True
        for i, b in enumerate(bullets):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text, p.font.size, p.space_after = "• " + b, Pt(size), Pt(6)
    if table:
        t = s.shapes.add_table(len(table), len(table[0]), Inches(0.6), Inches(top), Inches(12.1), Inches(0.55 * len(table))).table
        for r, row in enumerate(table):
            for c, v in enumerate(row):
                t.cell(r, c).text = v
                f = t.cell(r, c).text_frame.paragraphs[0].font
                f.size, f.bold = Pt(18), r == 0
    s.notes_slide.notes_text_frame.text = notes
    return s


slide("1. Zadanie z Jiry: SCRUM-9 – Klasifikátor farieb a features", [
    "Úloha 5 (R&D, sprint 1): Ako z výrezu auta opísať farbu a iné features (napr. typ kolesá, poškodenie)? Čo všetko vieme povedať o aute z jeho výrezu, aby to pomohlo pri identifikácii a vyhľadávaní v DB? Pozrieť sa, ako to robia iné systémy",
    "Čo treba: preštudovať papers o Vehicle Color Recognition a Feature Extraction; vyskúšať HSV analýzu alebo malý klasifikátor (MobileNet); zistiť, aké kategórie farieb sú najlepšie (8 základných, alebo „svetlá/tmavá“)",
    "Podklady: data/crops, data/frames, RoundaboutHD_ReID_subset",
    "Report: aká metóda je najpresnejšia a najrýchlejšia?",
    "Výstup: funkcia get_color(crop) + porovnanie metód",
    "Navyše: DEV10 (≥ 8 farieb, ≥ 80 % na jasných, farba v Qdrant payloade), DEV12 (< 50 ms), pokyn kapitána: nenáročné, len CPU",
], size=19, notes=(
    "Toto je zadanie úlohy SCRUM-9 (text je z README úlohy v repozitári rd-research/05-color-classification, rovnaký názov ako v Jire). "
    "Ide o to, aby sme z výrezu auta, ktorý dostaneme z detektora, vedeli povedať farbu a uložiť ju do Qdrantu ako payload. Vďaka tomu sa dá v databáze filtrovať: "
    "napríklad 'červené auto, ktoré prešlo o 15:00'. Výstup je funkcia get_color(crop) a porovnanie metód. "
    "K tomu sú dve podmienky z ostatných úloh (DEV10 a DEV12) a pokyn kapitána z 2. 11.: výpočet nesmie byť náročný a musí bežať na CPU."))

slide("2. Čo sme spravili – postup", [
    "Prieskum praxe: Axis (7 farieb), Milestone (8), Hikvision/Dahua (11–12), BriefCam, PP-Vehicle → všetci majú prah istoty a v noci farbu nehlásia",
    "Literatúra: 4 rodiny metód – pravidlá v HSV, histogram + klasické ML, doučená CNN (MobileNet), CLIP",
    "Dáta: RoundaboutHD 821 áut (3 257 výrezov) + naše videá 433 denných a 8 nočných výrezov + data/crops 46",
    "Anotácie: 1 300 výrezov označili 2 AI anotátori naslepo, nezhodu rozhodol tretí (zhoda 93,8 %)",
    "Porovnanie 19 metód na 3 protokoloch (CV po identitách, cross-domain, mixed) + meranie času na CPU",
    "Výber: MobileNetV3-Small (~6 ms), záloha bez torch: histogram + kNN (1,4 ms)",
    "Hotová funkcia get_color(crop) + payload pre Qdrant + prepínač pre noc + REPORT.md + tieto slajdy",
], size=19, notes=(
    "Postupovali sme tak, že sme najprv zistili, ako to robia iní: komerčné systémy majú 7 až 12 farieb a všetky vracajú 'neznáme', keď si nie sú istí alebo je tma. "
    "Potom sme si zozbierali dáta. Problém bol, že naše výrezy sú malé a z kompresovaného videa, 62 % z nich je slabej kvality, preto sme pridali verejný dataset RoundaboutHD. "
    "Označenie farieb urobili dvaja AI anotátori nezávisle a pri nezhode rozhodoval tretí. Pozor: anotácie nie sú od ľudí, preto je v zozname ďalších krokov ručná kontrola asi 100 z nich. "
    "Potom sme porovnali 19 metód a vybrali tú, ktorá spĺňa limity a je najlepšia."))

slide("3. Ako sme meriali (aby čísla boli férové)", [
    "Kategórie: white, silver_gray, black, red, blue, green, yellow_orange, brown_beige + unknown (noc, IR, malý výrez, istota < 0,5) + druhá najpravdepodobnejšia farba",
    "CV: 5-fold po identitách – rovnaké auto nikdy nie je v tréningu aj v teste",
    "cross: tréning na RoundaboutHD → test na našich kamerách (najhorší prípad: nová kamera)",
    "mixed: RoundaboutHD + 4/5 našich výrezov → test na 1/5 (odhad nasadeného modelu, hlavné číslo)",
    "Okrem presnosti aj makro-F1 s 95 % intervalom a čas na CPU (median, p95)",
    "Testovacia sada: 475 našich výrezov; 8 výrezov bez väčšiny anotátorov sme vyradili",
], notes=(
    "Dôležité je, ako sa meria. Keby sme to vyskúšali na tých istých autách, na ktorých sa model učil, vyšlo by to prehnane dobre. "
    "Preto CV delíme podľa identity auta. Druhý test, cross, je najprísnejší: model nikdy nevidel naše kamery. Tretí test, mixed, je najbližšie realite: do tréningu dáme časť našich výrezov. "
    "Hlavné číslo, ktoré uvádzame, je mixed. Kategórie sme zvolili 8, ako Milestone, plus unknown. Variant 'svetlá/tmavá' by stratil informáciu pri hľadaní (červené vs. modré auto)."))

s = slide("4. Porovnanie metód: presnosť (mixed) a čas", notes=(
    "Graf ukazuje presnosť v teste mixed. Pravidlové metódy, vrátane HSV prahov z návrhu DEV10, majú len 30 až 50 %: výrezy z kompresovaného videa majú malú sýtosť, takže všetko padá do modrej. "
    "Histogram + kNN dáva 81 % za 1,4 ms. MobileNetV3-Small 85 % za 6 ms, MobileNetV3-Large 87 % za 9 ms. CLIP je zlý (59 %) aj pomalý (65 ms), nespĺňa limit 50 ms. "
    "Rozdiel mnv3s vs. hist_knn v mixed je v rámci šumu, ale v CV (92 vs. 85 %) a cross-domain (66 vs. 51 %) je jasný, preto sme vybrali CNN."))
cd = CategoryChartData()
cd.categories = ["mnv3l", "mnv3s (vybraná)", "hist_knn (záloha)", "CLIP sonda", "mean_palette", "mean_learned", "hsv_sural", "hsv_rules"]
cd.add_series("Presnosť mixed (%)", (87.4, 84.6, 81.3, 58.7, 49.5, 43.8, 42.3, 30.5))
ch = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(0.6), Inches(1.4), Inches(7.6), Inches(5.6), cd).chart
ch.has_legend = False
ch.plots[0].has_data_labels = True
ch.plots[0].data_labels.font.size = Pt(14)
ch.plots[0].data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
ch.category_axis.reverse_order = True
ch.category_axis.tick_labels.font.size = Pt(14)
ch.value_axis.maximum_scale = 100
ch.value_axis.visible = False
tf = s.shapes.add_textbox(Inches(8.5), Inches(1.5), Inches(4.4), Inches(5.5)).text_frame
tf.word_wrap = True
for i, b in enumerate([
    "Čas modelu na CPU:", "mnv3s 6,1 ms", "mnv3l 8,9 ms", "hist_knn 1,4 ms", "CLIP 64,5 ms", "pravidlá 0,3–0,7 ms", "",
    "Limit DEV12: 50 ms", "CLIP ho nespĺňa; ostatné áno", "",
    "HSV prahy označia ako modré 79 % čiernych a 60 % bielych áut"]):
    p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
    p.text, p.font.size = b, Pt(17)

slide("5. Čo sme vybrali a prečo (alternatívy)", [
    "Vybrané: MobileNetV3-Small – 92,0 % CV, 84,6 % mixed, 66,1 % cross; celý get_color 6,6 ms median, 7,5 ms p95; 1 vlákno 5,6 ms; model 6,3 MB",
    "Alternatíva 1: histogram + kNN – 1,4 ms, nepotrebuje torch → ZÁLOHA (python color.py --train hist_knn); horšia pri novej kamere (51 % cross)",
    "Alternatíva 2: MobileNetV3-Large – o 2,8 pp lepšia v mixed, ale pomalšia (8,9 ms) a rozdiel je v šume → nepotrebujeme",
    "Alternatíva 3: CLIP – nepotrebuje tréning, ale 65 ms a 59 % → nespĺňa DEV12 ani presnosť",
    "Alternatíva 4: HSV pravidlá (návrh DEV10) – najrýchlejšie, ale 30–50 % → nepoužiteľné",
    "Pôvodne vyhral hist_knn: CNN som pokladal za príliš ťažkú pre CPU. Meranie ukázalo, že stíha ~6 ms, tak sme prepli",
], size=19, notes=(
    "Rozhodnutie nie je zadarmo, preto uvádzame alternatívy. Najrýchlejšia presná metóda je histogram + kNN (1,4 ms), najpresnejšia je MobileNetV3-Large (87 %). "
    "Vybrali sme MobileNetV3-Small, lebo je pri novej kamere výrazne odolnejšia (cross 66 % proti 51 %), stále je hlboko pod limitom 50 ms a beží na CPU aj na jednom vlákne. "
    "Large je o málo presnejšia, ale rozdiel je v šume merania. Ak by niekto nechcel závislosť na torch, zapneme zálohu hist_knn jedným príkazom. "
    "Čestne: pôvodne som vybral hist_knn, lebo som predpokladal, že CNN je pre CPU príliš ťažká. Zmeral som to a ukázalo sa, že nie."))

slide("6. Presnosť po farbách (nasadený mnv3s, mixed)", table=[
    ["Farba", "n v teste", "recall", "precision", "poznámka"],
    ["red", "45", "100 %", "97,8 %", "najľahšia, výrazný odtieň"],
    ["white", "92", "93,5 %", "93,5 %", "občas sivá"],
    ["silver_gray", "153", "88,9 %", "93,8 %", "mýli sa s čiernou, bielou"],
    ["black", "98", "74,5 %", "73,0 %", "s modrou (21 zámen)"],
    ["blue", "73", "71,2 %", "68,4 %", "s čiernou (20): tmavomodré v tieni"],
    ["yellow_orange", "8", "87,5 %", "77,8 %", "málo dát"],
    ["green / brown_beige", "3 / 3", "100 % / 0 %", "100 % / 0 %", "neoveriteľné (3 výrezy)"],
], notes=(
    "Celkovo 84,6 %, na jasných farbách 97,4 % (117 výrezov, interval 94 až 100 %). Slabé miesto je čierna a modrá: naše kamery majú modrý nádych, takže tmavé autá v tieni sa zamenia. "
    "Druhá hranica je sivá voči čiernej a bielej, kde je rozdiel len v jase. To sa zhoduje s literatúrou. "
    "Zelená a hnedá/béžová majú v našich videách po 3 výrezoch, takže o nich nevieme povedať nič spoľahlivé. Treba viac dát z Pezinku."))

slide("7. Čo sme zistili", [
    "HSV pravidlá nefungujú na kompresované malé výrezy: 30–50 % presnosť, histogram + klasické ML ich porazí o 25–50 pp",
    "Najväčší problém je doménový posun: naše kamery majú modrý nádych; model trénovaný len na verejných dátach má 66 % (hist_knn 51 %), s našimi výrezmi 85 %",
    "StandardScaler škodí histogramom (SVM na cudzej kamere sa zrútil), bez neho je to stabilné",
    "Agregácia cez track pomáha: hist_knn +3 pp, mnv3s +1,1 pp",
    "White-balance a výrez oblasti (ROI) merateľne nepomohli",
    "62 % našich výrezov je nízkej kvality (pri RoundaboutHD 4 %) → 13,5 % výrezov dostane unknown",
    "Noc: prepínač podľa jasu okraja výrezu a snímky chytil 7 z 8 nočných výrezov a 0 zo 433 denných omylom",
], size=19, notes=(
    "Najdôležitejší poznatok je, že samotná metóda nie je hlavný problém. Hlavný problém je, že kamery v Pezinku vyzerajú inak ako verejné dáta. "
    "Preto sa oplatí označiť aspoň pár stoviek výrezov z každej novej kamery. "
    "Druhý poznatok: jednoduché pravidlá, ktoré sú v návrhu DEV10, nestačia. Tretí: unknown pri 13,5 % výrezov nie je chyba, ale úmyselná vlastnosť: pri nízkej istote radšej nič neuložíme, "
    "pričom druhá najpravdepodobnejšia farba (color_alt) sa uloží aj tak, takže vyhľadávanie funguje."))

slide("8. Čo get_color robí a čo ďalej", [
    "Vstup: výrez auta (BGR obrázok z detektora). Výstup: (farba, istota) alebo unknown",
    "Vnútri: kontrola noci/IR/veľkosti → zmenšenie výrezu → MobileNetV3-Small → 8 pravdepodobností → prah 0,5",
    "Qdrant payload: color, color_sk, color_conf, color_alt, color_alt_conf (+ index na color) – funkcia color_payload()",
    "Splnené ciele: ≥ 8 farieb ✔, 97,4 % na jasných (cieľ 80 %) ✔, 6,6 ms (limit 50) ✔, len CPU ✔",
    "Ďalej: ručne skontrolovať ~100 anotácií, označiť vzorku z Pezinku, zmerať latenciu na stanici, export do ONNX, zapojiť do DEV10",
    "Neskôr: typ karosérie, smer jazdy z trackera, ReID embedding ako vstup farby",
    "Git: nič nie je pushnuté, čakáme na pokyn",
], size=19, notes=(
    "Funkcia sa volá z color.py: get_color(crop). Najprv skontroluje, či nie je noc alebo IR (vtedy farbu nehlásime), potom model vráti 8 pravdepodobností a ak najväčšia nedosiahne 0,5, výsledok je unknown. "
    "Pre Qdrant sa používa color_payload(), ktorý vráti pripravený slovník. Všetky ciele z DEV10 a DEV12 sú splnené, ale overené len na našich videách, nie na živých kamerách v Pezinku. "
    "Zostáva ručne skontrolovať anotácie, lebo ich robili AI anotátori. Model je pickle torch objektu, na produkciu by sa mal exportovať do ONNX. Nič sme nepushli do gitu."))

prs.save(OUT)
print("ok", OUT)
