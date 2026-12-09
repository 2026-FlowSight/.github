"""Farba auta z vyrezu z trackera (vystup R&D 05, pre DEV10). Preco takto a cisla: REPORT.md.

    from color import get_color, color_payload
    get_color(crop)                      -> ("silver_gray", 0.83)  alebo ("unknown", ...)
    color_payload(crop, frame)           -> polia do Qdrant payloadu (top-2, slovensky nazov)
    color_payload([crop1, crop2, ...])   -> to iste pre cely track (priemer pravdepodobnosti)

crop = tesny vyrez auta z YOLO boxu (BGR numpy, ako reid_crop v old_demo), frame = cela snimka (nepovinne,
zlepsi rozpoznanie noci a IR).

python color.py --train   natrenuje model na vsetkych anotaciach -> models/color_c8.pkl
python color.py           self-check (assert): nocny prepinac, falosne unknown cez den, rychlost
"""
import pathlib
import pickle
import sys
import time
import cv2
import numpy as np
from methods import ring

HERE = pathlib.Path(__file__).resolve().parent
MODEL = HERE / "models" / "color_c8.pkl"
METHOD = "mnv3s"      # MobileNetV3-Small: mixed 84.6 %, cross 66 %, 6 ms na CPU (REPORT.md sekcia 7). Bez torch: python color.py --train hist_knn
SK = {"white": "biela", "silver_gray": "strieborná/sivá", "black": "čierna", "red": "červená", "blue": "modrá",
      "green": "zelená", "yellow_orange": "žltá/oranžová", "brown_beige": "hnedá/béžová", "unknown": "neznáma"}

MIN_CONF = 0.5        # pod tym "unknown" (ako PP-Vehicle); co to stoji na pokryti: REPORT.md sekcia 7
MIN_SIDE = 24         # px; mensi vyrez nema dost pixelov laku
RING_V = 40           # median jasu okraja vyrezu (cesta okolo auta): noc 9-25, den >= 58
FRAME_V = 50          # priemerny jas snimky: noc ~9, den 96-135
FRAME_CHROMA = 2.0    # priemerna sytost (Lab) snimky: ciernobiela/IR ~0, den >= 3.7

_model = None


def _load():
    global _model
    if _model is None:
        with open(MODEL, "rb") as fh:
            _model = pickle.load(fh)
    return _model


def why_unknown(crop, frame=None):
    """Dovod nehadat farbu ('small' / 'night' / 'ir'), alebo None. Prahy namerane v REPORT.md sekcia 9."""
    h, w = crop.shape[:2]
    if min(h, w) < MIN_SIDE:
        return "small"
    if frame is not None:
        s = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
        if cv2.cvtColor(s, cv2.COLOR_BGR2HSV)[..., 2].mean() < FRAME_V:
            return "night"
        lab = cv2.cvtColor(s, cv2.COLOR_BGR2LAB).astype(np.float32)
        if np.hypot(lab[..., 1] - 128, lab[..., 2] - 128).mean() < FRAME_CHROMA:
            return "ir"
    if np.median(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[..., 2][ring(crop)]) < RING_V:
        return "night"
    return None


def color_payload(crops, frames=None):
    """Jeden vyrez alebo zoznam vyrezov toho isteho tracku -> dict do Qdrant payloadu.
    Pri tracku sa priemeruju pravdepodobnosti cez pouzitelne vyrezy (nocne/male sa preskocia)."""
    if isinstance(crops, np.ndarray):
        crops, frames = [crops], [frames]
    frames = frames or [None] * len(crops)
    ok = [c for c, f in zip(crops, frames) if why_unknown(c, f) is None]
    if not ok:
        return {"color": "unknown", "color_sk": SK["unknown"], "color_conf": 0.0}
    m = _load()
    p = m.proba(ok).mean(0)
    i, j = np.argsort(-p)[:2]
    c = m.names[i] if p[i] >= MIN_CONF else "unknown"
    return {"color": c, "color_sk": SK[c], "color_conf": round(float(p[i]), 3),
            "color_alt": m.names[j], "color_alt_conf": round(float(p[j]), 3)}


def get_color(crop, frame=None):
    """Hlavna funkcia zo zadania: -> (farba, istota). 'unknown' v noci, pri IR, malom vyreze alebo istote < MIN_CONF."""
    p = color_payload(crop, frame)
    return p["color"], p["color_conf"]


def train(method=METHOD):
    """Finalny model = vitazna metoda natrenovana na VSETKYCH anotaciach (RoundaboutHD + nase videa + data/crops).
    Odhad jeho presnosti je CV/cross-domain z compare.py (tam nase videa v treningu neboli)."""
    import compare
    rb, cd = compare.load(compare.SETS["c8"])
    m = compare.METHODS[method][0]().fit(rb[0] + cd[0], rb[1] + cd[1])
    if hasattr(m, "dev"):
        (m.m if hasattr(m, "m") else m.model).to("cpu")
        m.dev = "cpu"
    MODEL.parent.mkdir(exist_ok=True)
    with open(MODEL, "wb") as fh:
        pickle.dump(m, fh)
    print("ulozene", MODEL, "triedy", m.names, "vyrezov", len(rb[0]) + len(cd[0]))


def _selfcheck():
    read = lambda p: cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    day = np.full((90, 160, 3), 120, np.uint8)
    day[..., 2] = 160                                                    # farebna denna snimka
    assert why_unknown(np.zeros((10, 50, 3), np.uint8)) == "small"
    assert why_unknown(np.full((80, 120, 3), 15, np.uint8)) == "night"   # tmavy vyrez aj okolie
    assert why_unknown(np.full((80, 120, 3), 150, np.uint8), np.full((90, 160, 3), 8, np.uint8)) == "night"
    assert why_unknown(np.full((80, 120, 3), 150, np.uint8), np.full((90, 160, 3), 128, np.uint8)) == "ir"
    assert why_unknown(np.full((80, 120, 3), 150, np.uint8), day) is None
    assert get_color(np.full((80, 120, 3), 15, np.uint8)) == ("unknown", 0.0)

    vids = HERE / "dataset" / "videos"
    night = [read(p) for p in sorted((vids / "nocne_video_360p").glob("*.jpg"))]
    days = [read(p) for d in vids.iterdir() if d.is_dir() and not d.name.startswith("nocne") for p in d.glob("*.jpg")]
    if night:   # obrazky nie su v gite (tools/extract_crops.py)
        caught = sum(why_unknown(c) is not None for c in night)
        false_unk = sum(why_unknown(c) is not None for c in days)
        print(f"nocny prepinac (len vyrez): {caught}/{len(night)} nocnych -> unknown, "
              f"cez den falosne unknown {false_unk}/{len(days)}")
        assert caught >= len(night) - 1 and false_unk <= 0.02 * len(days)

    if not MODEL.exists():
        print("model chyba -> python color.py --train"); return
    p = color_payload(days[:3]) if days else color_payload(np.full((80, 120, 3), 150, np.uint8))
    assert set(p) == {"color", "color_sk", "color_conf", "color_alt", "color_alt_conf"} and p["color"] in SK, p
    assert get_color(np.full((10, 50, 3), 200, np.uint8))[0] == "unknown"
    imgs = days[:110] or [np.random.default_rng(0).integers(0, 255, (120, 160, 3), np.uint8)] * 110
    for c in imgs[:10]:
        get_color(c)
    ts = []
    for c in imgs[10:]:
        t = time.perf_counter(); get_color(c); ts.append((time.perf_counter() - t) * 1000)
    print(f"get_color na CPU (prepinac + model): median {np.median(ts):.2f} ms, p95 {np.percentile(ts, 95):.2f} ms")
    assert np.percentile(ts, 95) < 50                                    # DEV12 rozpocet na vyrez
    print("ok", p)


if __name__ == "__main__":
    if "--train" in sys.argv:
        a = sys.argv[sys.argv.index("--train") + 1:]
        train(a[0] if a else METHOD)
    else:
        _selfcheck()
