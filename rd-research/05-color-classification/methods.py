"""Porovnavane metody urcenia farby auta z vyrezu (BGR numpy, ako v old_demo/detection_reid.py).

Kazda metoda: fit(imgs, labels) (pri pravidlach nic nerobi) a predict(imgs) -> [(farba, istota)].
Trenovane metody sa ucia take triedy, ake dostanu; pravidlove vracaju jemne farby (FINE),
ktore compare.py zluci na hodnotiacu sadu tried.
"""
import time
import cv2
import numpy as np
from skimage.color import deltaE_ciede2000

FINE = ["white", "silver", "gray", "black", "red", "blue", "green", "yellow",
        "orange", "brown", "beige", "gold", "purple", "pink"]


# ---------------------------------------------------------------- predspracovanie

def body_roi(crop, roi=(0.15, 0.2, 0.85, 0.85)):
    """Stredova cast vyrezu (x1, y1, x2, y2 ako podiel). Okraje = pozadie a cesta,
    spodok = kolesa a tien. Okna su v strede, tie musi zvladnut samotna metoda."""
    h, w = crop.shape[:2]
    x1, y1, x2, y2 = roi
    return crop[int(y1 * h):max(int(y2 * h), int(y1 * h) + 1), int(x1 * w):max(int(x2 * w), int(x1 * w) + 1)]


def prep(crop, roi, size=48):
    return cv2.resize(body_roi(crop, roi) if roi else crop, (size, size), interpolation=cv2.INTER_AREA)


# ---------------------------------------------------------------- 1) priemer -> paleta

# Lab hodnoty (skimage: L 0-100) typickych lakov - rucne, z RAL/beznych tonov aut
PALETTE = {
    "white": (92, 0, 2), "silver": (72, 0, -2), "gray": (45, 0, -1), "black": (15, 0, 0),
    "red": (42, 58, 35), "blue": (35, 10, -45), "green": (40, -35, 20), "yellow": (85, 0, 80),
    "orange": (62, 45, 65), "brown": (35, 15, 25), "beige": (78, 3, 18), "gold": (68, 5, 35),
    "purple": (32, 35, -30), "pink": (70, 40, 0),
}


def to_lab(bgr_pixels):
    """uint8 BGR (N,3) -> skimage Lab (L 0-100, a/b -128..127)."""
    lab = cv2.cvtColor(bgr_pixels.reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    return np.c_[lab[:, 0] * 100 / 255, lab[:, 1] - 128, lab[:, 2] - 128]


def nearest(lab, names, protos):
    d = deltaE_ciede2000(np.repeat(lab[None], len(protos), 0), protos)
    i = np.argsort(d)
    return names[i[0]], float(1 - d[i[0]] / (d[i[0]] + d[i[1]] + 1e-6))


class MeanPalette:
    """Baseline: priemerna farba ROI -> najblizsia farba palety (CIEDE2000).
    learned=True: namiesto rucnej palety priemer Lab kazdej triedy z trenovacich dat."""
    def __init__(self, roi=(0.15, 0.2, 0.85, 0.85), learned=False):
        self.roi, self.learned = roi, learned
        self.names, self.protos = list(PALETTE), np.array(list(PALETTE.values()), np.float32)

    def feat(self, crop):
        return to_lab(prep(crop, self.roi, 24).reshape(-1, 3)).mean(0)

    def fit(self, imgs, y):
        if self.learned:
            f, y = np.array([self.feat(c) for c in imgs]), np.array(y)
            self.names = sorted(set(y))
            self.protos = np.array([np.median(f[y == n], 0) for n in self.names], np.float32)
        return self

    def predict(self, imgs):
        return [nearest(self.feat(c), self.names, self.protos) for c in imgs]


# ---------------------------------------------------------------- 2) HSV pravidla (hlasovanie pixelov)

def hsv_pixel_classes(hsv, t):
    """Kazdemu pixelu priradi jemnu farbu podla pevnych prahov (OpenCV H 0-180, S/V 0-255)."""
    h, s, v = hsv[..., 0].astype(int), hsv[..., 1].astype(int), hsv[..., 2].astype(int)
    out = np.full(h.shape, "gray", object)
    if t.get("sural"):   # Sural et al. 2002: prah sytosti klesa s jasom, th(V) = 1 - 0.8 V/255
        achro = s / 255 < 1 - 0.8 * v / 255
    else:
        achro = s < t["s_achro"]
    out[achro & (v >= t["v_white"])] = "white"
    out[achro & (v < t["v_white"]) & (v >= t["v_silver"])] = "silver"
    chroma = ~achro
    hue = np.select([(h < 8) | (h >= 165), h < 20, h < 34, h < 85, h < 130], ["red", "orange", "yellow", "green", "blue"], "purple")
    out[chroma] = hue[chroma]
    warm = chroma & (h >= 5) & (h < 30)
    out[warm & (v < 150)] = "brown"
    out[warm & (s < 110) & (v >= 150)] = "beige"
    out[v < t["v_black"]] = "black"                     # tma prebije vsetko (okna, pneu, cierny lak)
    return out


class HSVRules:
    """Klasika z literatury aj z DEV10: kazdy pixel ROI -> farba podla prahov v HSV, vyhra najcastejsia.
    Farebne pixely (lak) prehravaju s achromatickymi (okna, cesta, tiene), preto:
    ak je farebnych pixelov aspon `chroma_min`, vyhra najcastejsia FAREBNA trieda."""
    T = {"s_achro": 50, "v_white": 185, "v_silver": 120, "v_black": 50}

    def __init__(self, roi=(0.15, 0.2, 0.85, 0.85), chroma_min=0.2, t=None):
        self.roi, self.chroma_min, self.t = roi, chroma_min, t or self.T

    def fit(self, imgs, y):
        return self

    def predict_one(self, crop):
        cls = hsv_pixel_classes(cv2.cvtColor(prep(crop, self.roi, 32), cv2.COLOR_BGR2HSV), self.t).ravel()
        names, counts = np.unique(cls, return_counts=True)
        frac = dict(zip(names, counts / cls.size))
        colored = {k: f for k, f in frac.items() if k not in ("white", "silver", "gray", "black")}
        if sum(colored.values()) >= self.chroma_min:
            k = max(colored, key=colored.get)
            return k, colored[k] / sum(colored.values())
        k = max(frac, key=frac.get)
        return k, frac[k]

    def predict(self, imgs):
        return [self.predict_one(c) for c in imgs]


# ---------------------------------------------------------------- 3) k-means dominantna farba v Lab

class KMeansLab:
    """K zhlukov v Lab (k-means, OpenCV), dominantny = najvacsi zhluk po odstraneni
    velmi tmavych (okna/pneu) ak netvoria vacsinu; farba -> najblizsi prototyp (CIEDE2000).
    learned=True: prototypy = median dominantnej farby tried z trenovacich dat."""
    def __init__(self, k=3, roi=(0.15, 0.2, 0.85, 0.85), learned=True):
        self.k, self.roi, self.learned = k, roi, learned
        self.names, self.protos = list(PALETTE), np.array(list(PALETTE.values()), np.float32)

    def feat(self, crop):
        lab = to_lab(prep(crop, self.roi, 24).reshape(-1, 3)).astype(np.float32)
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0)
        _, lbl, centers = cv2.kmeans(lab, self.k, None, crit, 2, cv2.KMEANS_PP_CENTERS)
        sizes = np.bincount(lbl.ravel(), minlength=self.k) / len(lbl)
        order = np.argsort(-sizes)
        return centers[order[0]]

    def fit(self, imgs, y):
        if self.learned:
            f, y = np.array([self.feat(c) for c in imgs]), np.array(y)
            self.names = sorted(set(y))
            self.protos = np.array([np.median(f[y == n], 0) for n in self.names], np.float32)
        return self

    def predict(self, imgs):
        return [nearest(self.feat(c), self.names, self.protos) for c in imgs]


# ---------------------------------------------------------------- 4) histogram + klasicke ML

def ring(crop):
    """Maska okraja vyrezu (8 % kratsej strany, min 2 px) = vacsinou cesta okolo auta."""
    h, w = crop.shape[:2]
    b = max(2, int(0.08 * min(h, w)))
    m = np.ones((h, w), bool)
    m[b:-b, b:-b] = False
    return m


def white_balance(crop):
    """Vyvazenie bielej podla cesty: kanaly sa preskaluju tak, aby median okraja bol neutralny (sivy).
    Proti modremu nadychu nasich kamier (cierna ma na videu b* -12, na RoundaboutHD -6.5)."""
    med = np.median(crop[ring(crop)].astype(np.float32), 0) + 1
    return np.clip(crop * (med.mean() / med), 0, 255).astype(np.uint8)


def color_hist(crop, roi=(0.15, 0.2, 0.85, 0.85)):
    """HSV 12x4x4 + Lab a*b* 8x8 + L 8 = 264 cisiel, normalizovane na sucet 1 v kazdej casti."""
    im = prep(crop, roi, 48)
    hsv, lab = cv2.cvtColor(im, cv2.COLOR_BGR2HSV), cv2.cvtColor(im, cv2.COLOR_BGR2LAB)
    parts = [cv2.calcHist([hsv], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256]),
             cv2.calcHist([lab], [1, 2], None, [8, 8], [64, 192, 64, 192]),   # a,b okolo neutralnej 128
             cv2.calcHist([lab], [0], None, [8], [0, 256])]
    return np.concatenate([p.ravel() / max(p.sum(), 1) for p in parts]).astype(np.float32)


class HistML:
    """Farebny histogram ROI + klasifikator zo scikit-learn / xgboost."""
    def __init__(self, kind="svm", roi=(0.15, 0.2, 0.85, 0.85), scale=True, wb=False):
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler, FunctionTransformer
        self.kind, self.roi, self.wb = kind, roi, wb
        sqrt = FunctionTransformer(np.sqrt)          # Hellingerova transformacia: lepsie pre histogramy
        if kind == "svm":
            from sklearn.svm import SVC
            # scale=False: StandardScaler nafukuje zriedkave biny -> na cudzej kamere sa SVM zrutil (REPORT.md)
            self.clf = make_pipeline(sqrt, *[StandardScaler()] * scale,
                                     SVC(C=10, gamma="scale", class_weight="balanced", probability=True))
        elif kind == "knn":
            from sklearn.neighbors import KNeighborsClassifier
            self.clf = make_pipeline(sqrt, KNeighborsClassifier(7, weights="distance"))
        elif kind == "logreg":
            from sklearn.linear_model import LogisticRegression
            self.clf = make_pipeline(sqrt, StandardScaler(), LogisticRegression(C=1, max_iter=3000, class_weight="balanced"))
        elif kind == "xgb":
            from xgboost import XGBClassifier
            self.clf = XGBClassifier(n_estimators=300, max_depth=4, learning_rate=0.1, subsample=0.8, colsample_bytree=0.5, n_jobs=4)

    def fit(self, imgs, y):
        X = self._feat(imgs)
        if self.kind == "xgb":
            from sklearn.utils.class_weight import compute_sample_weight
            self.names = sorted(set(y))
            self.clf.fit(X, [self.names.index(v) for v in y], sample_weight=compute_sample_weight("balanced", y))
        else:
            self.clf.fit(X, y)
            self.names = list(self.clf.classes_)
        return self

    def _feat(self, imgs):
        return np.array([color_hist(white_balance(c) if self.wb else c, self.roi) for c in imgs])

    def proba(self, imgs):
        return self.clf.predict_proba(self._feat(imgs))

    def predict(self, imgs):
        return top1(self.names, self.proba(imgs))


# ---------------------------------------------------------------- 5) CNN (MobileNetV3, doucenie)

class CNN:
    """Predtrenovana MobileNetV3 (ImageNet, torchvision) doucena na nase triedy.
    Augmentacia NEMENI odtien (hue) - to by menilo spravnu odpoved."""
    def __init__(self, arch="mobilenet_v3_small", size=128, epochs=15, device=None):
        import torch
        self.arch, self.size, self.epochs = arch, size, epochs
        self.dev = device or ("cuda" if torch.cuda.is_available() else "cpu")

    def _tensor(self, crops, train=False):
        import torch
        out = []
        for c in crops:
            im = cv2.cvtColor(cv2.resize(c, (self.size, self.size), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
            out.append(im)
        return torch.from_numpy(np.stack(out)).permute(0, 3, 1, 2).float() / 255

    @staticmethod
    def _norm(x):
        # az PO augmentacii: ColorJitter oreze hodnoty na [0, 1] a znicil by uz normalizovany vstup
        return (x - x.new_tensor([0.485, 0.456, 0.406])[:, None, None]) / x.new_tensor([0.229, 0.224, 0.225])[:, None, None]

    def fit(self, imgs, y):
        import torch
        import torchvision
        from torchvision.transforms import v2 as T
        self.names = sorted(set(y))
        yi = torch.tensor([self.names.index(v) for v in y])
        m = getattr(torchvision.models, self.arch)(weights="DEFAULT")
        m.classifier[-1] = torch.nn.Linear(m.classifier[-1].in_features, len(self.names))
        m = m.to(self.dev)
        X = self._tensor(imgs)
        aug = T.Compose([T.RandomResizedCrop(self.size, scale=(0.6, 1), ratio=(0.75, 1.33), antialias=True),
                         T.RandomHorizontalFlip(), T.ColorJitter(brightness=0.25, contrast=0.2)])
        w = torch.bincount(yi, minlength=len(self.names)).float()
        w = (w.sum() / (len(w) * w.clamp(min=1))).sqrt().to(self.dev)   # odmocnina vah = jemne vyvazenie tried
        lossf = torch.nn.CrossEntropyLoss(weight=w, label_smoothing=0.1)
        opt = torch.optim.AdamW(m.parameters(), lr=1e-3, weight_decay=1e-4)
        steps = self.epochs * ((len(X) + 63) // 64)
        sched = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=steps)
        m.train()
        for _ in range(self.epochs):
            perm = torch.randperm(len(X))
            for i in range(0, len(X), 64):
                b = perm[i:i + 64]
                xb = self._norm(torch.stack([aug(x) for x in X[b]]).to(self.dev))
                loss = lossf(m(xb), yi[b].to(self.dev))
                opt.zero_grad(); loss.backward(); opt.step(); sched.step()
        self.m = m.eval()
        return self

    def proba(self, imgs):
        import torch
        with torch.no_grad():
            return np.concatenate([torch.softmax(self.m(self._norm(self._tensor(imgs[i:i + 128]).to(self.dev))), 1).cpu().numpy()
                                   for i in range(0, len(imgs), 128)])

    def predict(self, imgs):
        return top1(self.names, self.proba(imgs))


# ---------------------------------------------------------------- 6) CLIP (zero-shot a linear probe)

class CLIP:
    """OpenAI CLIP ViT-B/32 cez open_clip. zero_shot: porovna obrazok s textom
    'a photo of a {farba} car' (ziadne trenovanie). probe: logisticka regresia nad embeddingom."""
    def __init__(self, mode="zero_shot", device=None):
        import torch
        import open_clip
        self.mode = mode
        self.dev = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model, _, self.pre = open_clip.create_model_and_transforms("ViT-B-32", pretrained="openai", device=self.dev)
        self.tok = open_clip.get_tokenizer("ViT-B-32")
        self.model.eval()

    def embed(self, imgs):
        import torch
        from PIL import Image
        out = []
        with torch.no_grad():
            for i in range(0, len(imgs), 64):
                x = torch.stack([self.pre(Image.fromarray(cv2.cvtColor(c, cv2.COLOR_BGR2RGB))) for c in imgs[i:i + 64]]).to(self.dev)
                e = self.model.encode_image(x)
                out.append((e / e.norm(dim=-1, keepdim=True)).float().cpu().numpy())
        return np.concatenate(out)

    def fit(self, imgs, y):
        import torch
        self.names = sorted(set(y))
        if self.mode == "probe":
            from sklearn.linear_model import LogisticRegression
            self.clf = LogisticRegression(C=2, max_iter=3000, class_weight="balanced").fit(self.embed(imgs), y)
            self.names = list(self.clf.classes_)
        else:
            words = {n: n.replace("_", " or ") for n in self.names}   # zlucene triedy napr. "silver_gray"
            with torch.no_grad():
                t = self.model.encode_text(self.tok([f"a photo of a {words[n]} car" for n in self.names]).to(self.dev))
            self.text = (t / t.norm(dim=-1, keepdim=True)).float().cpu().numpy()
        return self

    def proba(self, imgs):
        E = self.embed(imgs)
        if self.mode == "probe":
            return self.clf.predict_proba(E)
        z = 100 * E @ self.text.T
        P = np.exp(z - z.max(1, keepdims=True))
        return P / P.sum(1, keepdims=True)

    def predict(self, imgs):
        return top1(self.names, self.proba(imgs))


def top1(names, P):
    """Riadky pravdepodobnosti (N, triedy) -> [(farba, istota)]."""
    return [(names[i], float(p[i])) for p, i in zip(P, P.argmax(1))]


def latency(method, imgs, warmup=10, n=200):
    """Median a p95 casu na 1 vyrez (batch 1, ako v realnom pipeline), v ms."""
    for c in imgs[:warmup]:
        method.predict([c])
    ts = []
    for c in imgs[:n]:
        t = time.perf_counter(); method.predict([c]); ts.append((time.perf_counter() - t) * 1000)
    return float(np.median(ts)), float(np.percentile(ts, 95))
