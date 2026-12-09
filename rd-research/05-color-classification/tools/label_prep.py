"""Pripravi obrazky na anotaciu farby (1 obrazok = 1 auto).

- RoundaboutHD identita -> pas zo vsetkych jej vyrezov vedla seba (rozne kamery/svetlo,
  anotator vidi to iste auto viackrat -> menej chyb z jedneho zleho zaberu)
- video vyrezy a data/crops -> 1 vyrez
Vystup: dataset/label_imgs/<key>.jpg + dataset/label_manifest.csv (key, source, path)
"""
import csv
import pathlib
import cv2
import numpy as np

HERE = pathlib.Path(__file__).resolve().parents[1]
DS = HERE / "dataset"
OUT = DS / "label_imgs"
H = 220                      # vyska jedneho vyrezu v pase


def read(p):
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)


def write(p, im):
    cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tofile(str(p))


def strip(paths):
    ims = []
    for p in paths:
        im = read(p)
        ims.append(cv2.resize(im, (max(1, round(im.shape[1] * H / im.shape[0])), H)))
        ims.append(np.full((H, 8, 3), 255, np.uint8))  # biely oddelovac
    return np.hstack(ims[:-1])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for d in sorted((DS / "roundabout").iterdir()):
        key = "R_" + d.name
        write(OUT / f"{key}.jpg", strip(sorted(d.glob("*.jpg"))))
        rows.append((key, "roundabout", d.relative_to(HERE).as_posix()))
    for v in sorted((DS / "videos").iterdir()):
        for f in sorted(v.glob("*.jpg")):
            key = "V_" + f.stem
            write(OUT / f"{key}.jpg", read(f))
            rows.append((key, "video:" + v.name, f.relative_to(HERE).as_posix()))
    for f in sorted((HERE.parents[1] / "data" / "crops").glob("*.jpg")):
        key = "C_" + f.stem[:8]
        write(OUT / f"{key}.jpg", read(f))
        rows.append((key, "data_crops", "../../data/crops/" + f.name))
    with open(DS / "label_manifest.csv", "w", newline="") as fh:
        csv.writer(fh).writerows([("key", "source", "path"), *rows])
    print(len(rows), "obrazkov")


if __name__ == "__main__":
    main()
