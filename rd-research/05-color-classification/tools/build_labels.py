"""Zlozi vysledok anotacneho workflowu (2 slepi anotatori + slepy 3. pri nezhode) do labels.csv.

Pouzitie: python tools/build_labels.py <workflow_output.json> [dalsi.json ...]
Pravidlo: zhoda A=B -> farba (2/2); inak 3. anotator, ak sa zhodne s A alebo B -> farba (2/3);
inak 'ambiguous' (do hodnotenia nejde, je to len informacia o tom, ako je trieda tazka).
"""
import csv
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parents[1]
QUAL = ["good", "poor", "unusable"]


def main():
    batches = {}
    for p in sys.argv[1:]:
        data = json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
        for b in data.get("result", data) or []:
            if b:
                batches[b["batch"]] = b                       # neskorsi beh prepise starsi
    manifest = {r["key"]: r for r in csv.DictReader(open(HERE / "dataset" / "label_manifest.csv"))}
    rows, missing = [], []
    for b in batches.values():
        A, B, C = b["A"], b["B"], b.get("C", {})
        for key in sorted(set(A) | set(B)):
            if key not in manifest:
                continue                                       # anotator si vymyslel/preklepol kluc
            votes = [v for v in (A.get(key), B.get(key), C.get(key)) if v]
            cols = [v["color"] for v in votes]
            if len(cols) >= 2 and cols[0] == cols[1]:
                color, agree = cols[0], "2/2"
            elif len(cols) == 3 and cols[2] in cols[:2]:
                color, agree = cols[2], "2/3"
            elif len(cols) < 3 and not (len(cols) >= 2 and cols[0] == cols[1]):
                missing.append(key); continue
            else:
                color, agree = "ambiguous", "0/3"
            win = [v for v in votes if v["color"] == color] or votes
            rows.append({
                "key": key, "source": manifest[key]["source"], "path": manifest[key]["path"],
                "color": color, "agreement": agree, "votes": "|".join(cols),
                "alt": next((v["alt"] for v in win if v["alt"] != "none"), "none"),
                "confidence": min((v["confidence"] for v in win), key=["high", "medium", "low"].index),
                "quality": max((v["quality"] for v in votes), key=QUAL.index),
                "vehicle": win[0]["vehicle"], "two_tone": any(v["two_tone"] for v in win),
            })
    rows.sort(key=lambda r: r["key"])
    with open(HERE / "labels.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, rows[0].keys()); w.writeheader(); w.writerows(rows)
    todo = sorted(set(manifest) - {r["key"] for r in rows})
    print(len(rows), "oznacenych,", len(todo), "chyba (", len(missing), "bez 3. hlasu )")
    (HERE / "dataset" / "label_todo.txt").write_text("\n".join(todo) + "\n")


if __name__ == "__main__":
    main()
