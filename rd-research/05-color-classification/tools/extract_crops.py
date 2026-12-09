"""Vyreze auta z nasich testovacich videi (data/videos) pomocou YOLO + ByteTrack.

Pre kazdy track ulozi JEDEN najvacsi vyrez (nie pri okraji zaberu), aby v teste
nebolo to iste auto viackrat (inak by presnost vysla umelo vysoka).
Vystup: dataset/videos/<video>/<video>_t<track>.jpg
"""
import pathlib
import sys
import cv2
import numpy as np
from ultralytics import YOLO

ROOT = pathlib.Path(__file__).resolve().parents[3]          # koren repa
OUT = pathlib.Path(__file__).resolve().parents[1] / "dataset" / "videos"
VEHICLES = [2, 3, 5, 7]                                       # COCO: car, motorcycle, bus, truck
MIN_W = 70                                                    # mensie vyrezy su na farbu nepouzitelne
EDGE = 4                                                      # px od okraja = auto je orezane

VIDEOS = {  # video: (stride, max snimok, min sirka, conf)
    "video1_dialnica_30fps.mp4": (2, None, MIN_W, 0.35),
    "video2_prijazd_30fps.mp4": (3, None, MIN_W, 0.35),
    "ptz_otocna_test.mp4": (2, None, MIN_W, 0.35),
    # noc 640x360: auta su male a tmave, YOLO ich pri 70 px / 0.35 nenajde vobec.
    # Tieto vyrezy sluzia len na test detektora "noc -> unknown", nie na farbu.
    "nocne_video_360p.mp4": (3, None, 25, 0.15),
}


def main():
    model = YOLO(str(ROOT / "models" / "yolov8n.pt"))
    only = sys.argv[1:]                                       # volitelne: len vybrane videa
    for name, (stride, max_frames, min_w, conf) in VIDEOS.items():
        if only and name not in only:
            continue
        cap = cv2.VideoCapture(str(ROOT / "data" / "videos" / name))
        best = {}                                              # track_id -> (plocha, vyrez)
        i = 0
        while True:
            ok, frame = cap.read()
            if not ok or (max_frames and i >= max_frames):
                break
            if i % stride == 0:
                r = model.track(frame, persist=True, classes=VEHICLES, conf=conf, verbose=False)[0]
                if r.boxes.id is not None:
                    H, W = frame.shape[:2]
                    for (x1, y1, x2, y2), tid in zip(r.boxes.xyxy.int().tolist(), r.boxes.id.int().tolist()):
                        if x2 - x1 < min_w or x1 < EDGE or y1 < EDGE or x2 > W - EDGE or y2 > H - EDGE:
                            continue
                        area = (x2 - x1) * (y2 - y1)
                        if area > best.get(tid, (0,))[0]:
                            best[tid] = (area, frame[y1:y2, x1:x2].copy())
            i += 1
        cap.release()
        model.predictor.trackers[0].reset()                    # nove video = nove track ID
        d = OUT / name.removesuffix(".mp4")
        d.mkdir(parents=True, exist_ok=True)
        for tid, (_, crop) in best.items():
            cv2.imencode(".jpg", crop)[1].tofile(str(d / f"{d.name}_t{tid}.jpg"))  # imwrite nezvlada diakritiku v ceste
        print(name, len(best), "vyrezov")


if __name__ == "__main__":
    main()
