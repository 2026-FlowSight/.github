"""Porovnanie metod farby auta: presnost (krizova validacia po identitach) + cross-domain + rychlost.

python compare.py [--set c8] [--only hist_svm,mnv3s] [--no-latency]

Protokol (preco takto -> REPORT.md, oprava uniku dat SCRUM-28 z 24. 11. 2026):
- RoundaboutHD: R_train_X a R_test_X je TO ISTE auto X, vsetky jeho vyrezy dedia farbu. 5-fold
  StratifiedGroupKFold PO CISLE AUTA: to iste auto nikdy nie je v treningu aj v teste. Pixelovo
  totozne kopie su vyradene, auta s dvoma roznymi farbami v anotaciach tiez.
- Cross-domain: trening na celom RoundaboutHD, test na nasich videach
  (ine kamery, ina krajina, ine svetlo) = realisticky odhad pre nove kamery bez vlastnych dat.
  data/crops su vyrezy z RoundaboutHD klipu (rovnake auta ako v treningu), preto v teste nie su.
- Mixed / local: 5-fold po nasich vyrezoch, skupiny po 10 susednych trackoch v kazdom videu (rozpadnuty
  track toho isteho auta ostane spolu); trening RoundaboutHD + 4/5 nasich (mixed = odhad nasadeneho
  modelu) alebo len 4/5 nasich (local = pomaha RoundaboutHD?).
- Metriky: accuracy, macro-F1 (vsetky farby rovnako dolezite, nie len biela/cierna),
  recall po triedach, 95% CI bootstrapom cez identity, presnost po agregacii cez vsetky vyrezy auta.
- Rychlost: 1 vyrez (batch 1) ako v realnom pipeline, median a p95, CPU aj GPU.
"""
import argparse
import csv
import hashlib
import json
import pathlib
import platform
import time
import cv2
import numpy as np
from collections import Counter, defaultdict
from sklearn.metrics import accuracy_score, f1_score, confusion_matrix, recall_score
from sklearn.model_selection import StratifiedGroupKFold
import methods as M

HERE = pathlib.Path(__file__).resolve().parent
RES = HERE / "results"

# zlucenie jemnych anotacii na hodnotiacu sadu tried
SETS = {
    "fine": {c: c for c in M.FINE},
    "c10": {"white": "white", "silver": "silver", "gray": "gray", "black": "black", "red": "red",
            "blue": "blue", "green": "green", "yellow": "yellow", "gold": "yellow", "orange": "orange",
            "brown": "brown", "beige": "brown"},
    "c8": {"white": "white", "silver": "silver_gray", "gray": "silver_gray", "black": "black",
           "red": "red", "blue": "blue", "green": "green", "yellow": "yellow_orange",
           "gold": "yellow_orange", "orange": "yellow_orange", "brown": "brown_beige", "beige": "brown_beige"},
}

ROI = (0.15, 0.2, 0.85, 0.85)
METHODS = {  # nazov: (tovaren, je pravidlova = vracia jemne farby)
    "mean_palette":   (lambda: M.MeanPalette(ROI), True),
    "mean_learned":   (lambda: M.MeanPalette(ROI, learned=True), False),
    "hsv_rules":      (lambda: M.HSVRules(ROI), True),
    "hsv_sural":      (lambda: M.HSVRules(ROI, t={**M.HSVRules.T, "sural": True}), True),
    "kmeans_palette": (lambda: M.KMeansLab(3, ROI, learned=False), True),
    "kmeans_learned": (lambda: M.KMeansLab(3, ROI, learned=True), False),
    "hist_knn":       (lambda: M.HistML("knn", ROI), False),
    "hist_logreg":    (lambda: M.HistML("logreg", ROI), False),
    "hist_svm":       (lambda: M.HistML("svm", ROI), False),
    "hist_svm_full":  (lambda: M.HistML("svm", None), False),       # ablacia: bez ROI
    "hist_xgb":       (lambda: M.HistML("xgb", ROI), False),
    "hist_svm_ns":    (lambda: M.HistML("svm", ROI, scale=False), False),   # ablacia: bez StandardScaler
    "hist_knn_wb":    (lambda: M.HistML("knn", ROI, wb=True), False),       # + vyvazenie bielej podla cesty
    "hist_svm_ns_wb": (lambda: M.HistML("svm", ROI, scale=False, wb=True), False),
    "hist_xgb_wb":    (lambda: M.HistML("xgb", ROI, wb=True), False),
    "mnv3s":          (lambda: M.CNN("mobilenet_v3_small", 128), False),
    "mnv3l":          (lambda: M.CNN("mobilenet_v3_large", 128), False),
    "clip_zs":        (lambda: M.CLIP("zero_shot"), False),
    "clip_probe":     (lambda: M.CLIP("probe"), False),
}


def read(p):
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)


def vehicle(key):
    """R_train_0012 a R_test_12 -> '12' (to iste auto)."""
    prefix, _, number = key.rpartition("_")
    if prefix not in ("R_train", "R_test") or not number.isdecimal():
        raise ValueError(f"Neznamy kluc RoundaboutHD: {key}")
    return str(int(number))


def track_block(key):
    """V_video2_prijazd_30fps_t123 -> 'V_video2_prijazd_30fps:12' (10 susednych trackov)."""
    video, _, track = key.rpartition("_t")
    return f"{video}:{int(track) // 10}"


DROPPED = {}


def load(cmap):
    """-> roundabout (imgs, y, vehicle ids, files) a nase videa (imgs, y, keys). Bez unknown/ambiguous/unusable."""
    rows = [r for r in csv.DictReader(open(HERE / "labels.csv", encoding="utf-8"))
            if r["color"] in cmap and r["quality"] != "unusable" and r["vehicle"] != "not_vehicle"]
    colors = defaultdict(set)
    for r in rows:
        if r["source"] == "roundabout":
            colors[vehicle(r["key"])].add(cmap[r["color"]])
    conflicts = sorted((v for v, c in colors.items() if len(c) > 1), key=int)
    rb, cd, seen, dupes = ([], [], [], []), ([], [], []), set(), 0
    for r in sorted(rows, key=lambda r: r["key"]):
        y = cmap[r["color"]]
        p = (HERE / r["path"]).resolve()
        if r["source"] == "roundabout":
            v = vehicle(r["key"])
            if v in conflicts:
                continue
            for f in sorted(p.glob("*.jpg")):
                img = read(f)
                digest = (img.shape, hashlib.sha256(img.tobytes()).digest())
                if digest in seen:
                    dupes += 1
                    continue
                seen.add(digest)
                for lst, val in zip(rb, (img, y, v, f.name)):
                    lst.append(val)
        elif r["source"].startswith("video:"):
            for lst, val in zip(cd, (read(p), y, r["key"])):
                lst.append(val)
    DROPPED.update(conflicting_vehicles=conflicts, pixel_duplicates=dupes,
                   data_crops=sum(r["source"] == "data_crops" for r in rows))
    return rb, cd


def metrics(y, pred, labels):
    return {"acc": accuracy_score(y, pred), "macro_f1": f1_score(y, pred, labels=labels, average="macro", zero_division=0),
            "recall": dict(zip(labels, recall_score(y, pred, labels=labels, average=None, zero_division=0).round(3).tolist()))}


def boot_ci(y, pred, groups, labels, n=1000):
    """95% interval macro-F1: prevzorkovanie IDENTIT (nie vyrezov - tie su zavisle)."""
    rng = np.random.default_rng(0)
    by = defaultdict(list)
    for i, g in enumerate(groups):
        by[g].append(i)
    gs = list(by)
    y, pred, vals = np.array(y), np.array(pred), []
    for _ in range(n):
        idx = np.concatenate([by[g] for g in rng.choice(gs, len(gs))])
        vals.append(f1_score(y[idx], pred[idx], labels=labels, average="macro", zero_division=0))
    return [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))]


def aggregate(preds, groups):
    """Hlasovanie vazene istotou cez vsetky vyrezy toho isteho auta (= track v pipeline)."""
    votes = defaultdict(Counter)
    for (lab, conf), g in zip(preds, groups):
        votes[g][lab] += conf
    return {g: v.most_common(1)[0][0] for g, v in votes.items()}


def run(name, cmap, rb, cd, labels):
    make, rule = METHODS[name]
    to = (lambda p: [(cmap.get(l, "other"), c) for l, c in p]) if rule else (lambda p: [(str(l), float(c)) for l, c in p])
    X, y, ids, files = rb
    y, ids = np.array(y), np.array(ids)
    pred = [None] * len(X)
    t0 = time.time()
    for tr, te in StratifiedGroupKFold(5, shuffle=True, random_state=0).split(X, y, ids):
        m = make().fit([X[i] for i in tr], y[tr].tolist())
        for i, p in zip(te, to(m.predict([X[i] for i in te]))):
            pred[i] = p
    cv_s = time.time() - t0
    lab = [p[0] for p in pred]
    agg = aggregate(pred, ids)
    gy = {g: v for g, v in zip(ids, y)}
    out = {"cv": metrics(y, lab, labels), "cv_macro_f1_ci95": boot_ci(y, lab, ids, labels),
           "cv_identity_agg": metrics([gy[g] for g in agg], list(agg.values()), labels),
           "cv_seconds": round(cv_s, 1)}
    out["cv"]["confusion"] = confusion_matrix(y, lab, labels=labels).tolist()
    # cross-domain: trening na vsetkych RoundaboutHD -> nase videa + data/crops
    m = make().fit(X, y.tolist())
    cpred = to(m.predict(cd[0]))
    out["cross"] = metrics(cd[1], [p[0] for p in cpred], labels)
    out["cross"]["confusion"] = confusion_matrix(cd[1], [p[0] for p in cpred], labels=labels).tolist()
    rows = [(k, f, name, "cv", t, p, round(c, 3)) for k, f, t, (p, c) in zip(ids, files, y, pred)]
    rows += [(k, "", name, "cross", t, p, round(c, 3)) for k, t, (p, c) in zip(cd[2], cd[1], cpred)]
    # nase kamery, 5-fold po nasich vyrezoch (1 vyrez = 1 track): mixed = RoundaboutHD + 4/5 nasich
    # (= odhad nasadeneho modelu), local = len 4/5 nasich (pomaha RoundaboutHD vobec?)
    cy, cg = np.array(cd[1]), [track_block(k) for k in cd[2]]
    for mode in ("mixed", "local"):
        if rule:                                   # bez trenovania -> rovnake ako cross
            cp = cpred
        else:
            cp = [None] * len(cy)
            for tr, te in StratifiedGroupKFold(5, shuffle=True, random_state=0).split(cy, cy, cg):
                Xtr, ytr = [cd[0][i] for i in tr], cy[tr].tolist()
                if mode == "mixed":
                    Xtr, ytr = list(X) + Xtr, y.tolist() + ytr
                for i, p in zip(te, to(make().fit(Xtr, ytr).predict([cd[0][i] for i in te]))):
                    cp[i] = p
        out[mode] = metrics(cy, [p[0] for p in cp], labels)
        out[mode]["confusion"] = confusion_matrix(cy, [p[0] for p in cp], labels=labels).tolist()
        out[f"{mode}_macro_f1_ci95"] = boot_ci(cy, [p[0] for p in cp], cg, labels)
        rows += [(k, "", name, mode, t, p, round(c, 3)) for k, t, (p, c) in zip(cd[2], cy, cp)]
    return out, m, rows


def lat(m, imgs, name):
    """Latencia na 1 vyrez; neuronove siete aj na CPU (po presune modelu)."""
    r = {}
    if hasattr(m, "dev") and m.dev == "cuda":
        r["gpu_ms"] = M.latency(m, imgs)
        net = m.m if hasattr(m, "m") else m.model
        net.to("cpu"); m.dev = "cpu"
    r["cpu_ms"] = M.latency(m, imgs, n=100 if name.startswith(("mnv3", "clip")) else 200)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="c8")
    ap.add_argument("--only", default="")
    ap.add_argument("--no-latency", action="store_true")
    a = ap.parse_args()
    cmap = SETS[a.set]
    rb, cd = load(cmap)
    labels = sorted(set(rb[1]))
    RES.mkdir(exist_ok=True)
    fn = RES / f"metrics_{a.set}.json"
    allm = json.loads(fn.read_text()) if fn.exists() else {}
    allm["_data"] = {"set": a.set, "labels": labels, "roundabout_crops": len(rb[0]), "roundabout_vehicles": len(set(rb[2])),
                     "excluded": DROPPED, "split": "SCRUM-28: RoundaboutHD po cisle auta, nase videa po 10 trackoch",
                     "class_ids": Counter({g: v for g, v in zip(rb[2], rb[1])}.values()),
                     "cross_crops": len(cd[0]), "cross_class": Counter(cd[1]), "cpu": platform.processor()}
    names = a.only.split(",") if a.only else list(METHODS)
    pf = RES / f"preds_{a.set}.csv"
    old = [r for r in csv.reader(open(pf, encoding="utf-8"))][1:] if pf.exists() else []
    old = [r for r in old if r[2] not in names]
    for name in names:
        print(name, "...", flush=True)
        out, m, rows = run(name, cmap, rb, cd, labels)
        if not a.no_latency:
            out["latency"] = lat(m, rb[0], name)
        allm[name] = out
        old += rows
        print(f"  cv acc {out['cv']['acc']:.3f} macroF1 {out['cv']['macro_f1']:.3f} {out['cv_macro_f1_ci95']}"
              f" | agg acc {out['cv_identity_agg']['acc']:.3f} | cross acc {out['cross']['acc']:.3f}"
              f" F1 {out['cross']['macro_f1']:.3f} | mixed acc {out['mixed']['acc']:.3f} F1 {out['mixed']['macro_f1']:.3f}"
              f" | local acc {out['local']['acc']:.3f} | {out.get('latency')}", flush=True)
        fn.write_text(json.dumps(allm, indent=1))
        with open(pf, "w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerows([("key", "file", "method", "split", "true", "pred", "conf"), *old])


if __name__ == "__main__":
    main()
