"""3 slajdy na stretnutie -> slides.pptx (bez obrazkov vyrezov: NDA). Cisla su z results/metrics_c8.json."""
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt

OUT = Path(__file__).resolve().parent.parent / "slides.pptx"
prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.33), Inches(7.5)


def slide(title, bullets=None, table=None, size=20):
    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = title
    s.shapes.title.text_frame.paragraphs[0].font.size = Pt(32)
    top = 1.5
    if bullets:
        tf = s.shapes.add_textbox(Inches(0.6), Inches(top), Inches(12.1), Inches(2.6 if table else 5.5)).text_frame
        tf.word_wrap = True
        for i, b in enumerate(bullets):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text, p.font.size, p.space_after = "• " + b, Pt(size), Pt(6)
        top += 2.7 if table else 0
    if table:
        t = s.shapes.add_table(len(table), len(table[0]), Inches(0.6), Inches(top), Inches(12.1), Inches(0.4 * len(table))).table
        for r, row in enumerate(table):
            for c, v in enumerate(row):
                t.cell(r, c).text = v
                t.cell(r, c).text_frame.paragraphs[0].font.size = Pt(16)
                t.cell(r, c).text_frame.paragraphs[0].font.bold = r == 0


slide("R&D 05: farba auta – čo sme skúmali", [
    "Cieľ: get_color(crop) pre Qdrant payload (DEV10), 8+ farieb, ≥ 80 % na jasných farbách, < 50 ms, len CPU (pokyn kapitána)",
    "Ako to robia iní: Axis 7 farieb, Milestone 8, Hikvision/Dahua 11–12; všetci majú prah istoty a v noci farbu nehlásia",
    "Skúšali sme 19 metód: HSV pravidlá, priemer/k-means do palety, histogram + kNN/SVM/XGBoost, MobileNetV3-S/L a CLIP; všetkým sme zmerali latenciu na CPU",
    "Dáta: RoundaboutHD (821 áut) + naše videá (433) + data/crops (46), označené 2 AI anotátormi naslepo + rozhodca; zhoda 94 %",
    "Hodnotenie: 5-fold po identitách (rovnaké auto nie je v tréningu aj teste), makro-F1, cross-domain a mixed test",
])

slide("Výsledky: MobileNetV3-Small, ~6 ms na CPU", table=[
    ["Metóda", "CV acc", "cross acc", "mixed acc", "CPU ms"],
    ["mnv3s (vybraná)", "92,0 %", "66,1 %", "84,6 %", "6,1"],
    ["mnv3l", "93,2 %", "69,1 %", "87,4 %", "8,9"],
    ["hist_knn (záloha bez torch)", "84,7 %", "50,7 %", "81,3 %", "1,4"],
    ["CLIP sonda", "72,7 %", "41,7 %", "58,7 %", "64,5"],
    ["HSV pravidlá (návrh DEV10)", "32,6 %", "30,5 %", "30,5 %", "0,5"],
], bullets=[
    "Na jasných farbách 97,4 % (n = 117) → DEV10 cieľ ≥ 80 % splnený; všetky výrezy 84,6 % (CI 81,3–87,6). Voči hist_knn je rozdiel v mixed v šume, v CV a cross-domain jasný",
    "Hlavné riziko: doménový posun. Tréning len na RoundaboutHD → 66 % (hist_knn 51 %) na našich kamerách (modrý nádych). S našimi výrezmi v tréningu 85 %",
    "Zriedkavé farby (zelená, hnedá) nedá overiť: v našich videách 3 výrezy každá",
], size=18)

slide("Ako to zapojiť a čo ďalej", [
    "color.py: get_color(crop) → (farba, istota) alebo unknown (noc, IR, malý výrez, istota < 0,5); celý get_color 6,6 ms median, 7,5 ms p95 (1 vlákno 5,6 ms)",
    "Qdrant payload: color, color_sk, color_conf, color_alt, color_alt_conf + payload index na color",
    "Noc: prepínač podľa jasu okraja výrezu a snímky – 7/8 nočných chytil, 0/433 denných omylom",
    "Čo ďalej: ručne skontrolovať ~100 anotácií; označiť vzorku z kamier v Pezinku (nová kamera = cross-domain 66 % bez nej)",
    "Neskôr: 10-farebná sada, typ karosérie, smer jazdy z trackera, ReID embedding ako vstup farby",
    "Git: nič nie je pushnuté, čakáme na pokyn",
])

prs.save(OUT)
print("ok", OUT)
