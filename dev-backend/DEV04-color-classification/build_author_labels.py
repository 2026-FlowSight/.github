"""Build per-crop RoundaboutHD colour truth from the dataset authors (Vehicle_statistic.xlsx).

Reid_subset crop <NNNN>_camCC_FFFFFF.jpg is the SCT_GT box of camera CC at frame FFFFFF+1 with the same size
(+-1 px). That SCT track id is the Number row of the camera's sheet in Vehicle_statistic.xlsx, so every crop
gets the authors' colour and category. Authors label trucks by the colour of the
pulling vehicle (tractor unit), not the cargo.
Vehicle = ReID number, merged when two numbers share a Multi_CAM global ID or an SCT track (one car).

One-off generator for data/roundabout_author_labels.csv (needs: pip install openpyxl remotezip).
SCT_GT comes from the official ZIP because data/RoundaboutHD_metadata/kamera2 is a copy of kamera1.
"""

import argparse
from collections import Counter, defaultdict
import csv
from pathlib import Path

from color_classifier import read_crop
from evaluate import AUTHOR_LABELS, COLOR_ALIASES, crop_position

ZIP_URL = "https://huggingface.co/datasets/yl4300/RoundaboutHD/resolve/main/RoundaboutHD.zip"
AUTHOR_COLORS = {
    "Black": "black", "White": "white", "Silver": "silver_gray", "Grey": "silver_gray",
    "Red": "red", "Dark Red": "red", "Blue": "blue", "Dark Blue": "blue", "Green": "green", "Dark Green": "green",
    "Yellow": "yellow_orange", "Orange": "yellow_orange", "Golden": "brown_beige", "Gold": "brown_beige",
    "Brown": "brown_beige",
}  # Teal and multi-colour vehicles ("White Blue Black", ...) have no DEV04 class and stay without color
COLUMNS = ("crop", "number", "camera", "frame", "sct_track", "global_id", "vehicle",
           "author_colour", "category", "color", "ai_color")


def sct_boxes(text: str) -> dict[int, list[tuple]]:
    boxes = defaultdict(list)  # frame -> [(track, x, y, w, h)]
    for line in text.splitlines():
        parts = line.replace(",", " ").split()
        if len(parts) >= 6:
            frame, track, x1, y1, x2, y2 = map(float, parts[:6])
            boxes[int(frame)].append((int(track), x1, y1, x2 - x1, y2 - y1))
    return boxes


def iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    iw = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    ih = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    return iw * ih / (aw * ah + bw * bh - iw * ih + 1e-9)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path, help="R&D 05 labels.csv, with crops resolved relative to it")
    parser.add_argument("metadata", type=Path, help="data/RoundaboutHD_metadata (Vehicle_statistic.xlsx, Multi_CAM GT)")
    args = parser.parse_args()
    import openpyxl
    from remotezip import RemoteZip

    with RemoteZip(ZIP_URL) as archive:  # ~9 MB of the 7 GB archive, read by HTTP range requests
        sct = {camera: sct_boxes(archive.read(f"RoundaboutHD/imagesc00{camera}/SCT/SCT_GT.txt").decode())
               for camera in (1, 2, 3, 4)}

    authors = {}
    for sheet in openpyxl.load_workbook(args.metadata / "Vehicle_statistic.xlsx", data_only=True):
        rows = list(sheet.iter_rows(values_only=True))
        head = [str(name).strip() for name in rows[0]]
        for values in rows[1:]:
            row = dict(zip(head, values))
            if row.get("Number") is not None:
                authors[(int(sheet.title[-3:]), int(row["Number"]))] = (
                    str(row.get("Colour") or "").strip().title(), str(row.get("Category") or "").strip())

    crops = []
    with args.labels.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            if row["source"] != "roundabout":
                continue
            for path in sorted((args.labels.parent / row["path"]).resolve().glob("*.jpg")):
                camera, frame = crop_position(path)
                camera = int(camera[3:])
                height, width = read_crop(path).shape[:2]
                matches = sorted((abs(box[3] - width) + abs(box[4] - height), box) for box in sct[camera].get(frame + 1, [])
                                 if abs(box[3] - width) <= 1 and abs(box[4] - height) <= 1)
                if not matches or (len(matches) > 1 and matches[0][0] == matches[1][0]):
                    raise ValueError(f"{path.name}: no unique SCT box at frame {frame + 1} ({len(matches)} candidates)")
                matches = [matches[0][1]]  # closest size wins; similar-size neighbours occur in a few frames
                if (camera, matches[0][0]) not in authors:
                    raise ValueError(f"{path.name}: SCT track {matches[0][0]} missing in Vehicle_statistic camera {camera}")
                crops.append({"crop": f"{path.parent.name}/{path.name}", "number": int(path.stem.split("_")[0]),
                              "camera": camera, "frame": frame, "sct_track": matches[0][0],
                              "ai_color": COLOR_ALIASES.get(row["color"], row["color"])})

    # SCT track -> Multi_CAM global ID: majority of same-frame boxes with IoU above 0.7
    needed = {(crop["camera"], crop["sct_track"]) for crop in crops}
    global_boxes = defaultdict(list)
    for line in (args.metadata / "Multi_CAM_Ground_Turth.txt").read_text().splitlines():
        parts = line.split()
        if parts:
            global_boxes[(int(parts[0]), int(parts[2]))].append((int(parts[1]), *map(float, parts[3:7])))
    votes = defaultdict(Counter)
    for camera, frames in sct.items():
        for frame, boxes in frames.items():
            for track, *box in boxes:
                if (camera, track) in needed:
                    score, gid = max(((iou(box, other[1:]), other[0]) for other in global_boxes.get((camera, frame), [])),
                                     default=(0.0, None))
                    if score > 0.7:
                        votes[(camera, track)][gid] += 1
    global_id = {key: counter.most_common(1)[0][0] for key, counter in votes.items()}

    parent = {}

    def find(node):
        while parent.setdefault(node, node) != node:
            node = parent[node]
        return node

    for crop in crops:
        key = (crop["camera"], crop["sct_track"])
        parent[find(("track", *key))] = find(("number", crop["number"]))
        if key in global_id:
            parent[find(("global", global_id[key]))] = find(("number", crop["number"]))
    members = defaultdict(set)
    for crop in crops:
        members[find(("number", crop["number"]))].add(crop["number"])
    for crop in crops:
        key = (crop["camera"], crop["sct_track"])
        colour, category = authors[key]
        crop.update(global_id=global_id.get(key, ""), vehicle=min(members[find(("number", crop["number"]))]),
                    author_colour=colour, category=category, color=AUTHOR_COLORS.get(colour, ""))

    AUTHOR_LABELS.parent.mkdir(parents=True, exist_ok=True)
    with AUTHOR_LABELS.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, COLUMNS)
        writer.writeheader()
        writer.writerows(sorted(crops, key=lambda crop: crop["crop"]))
    labeled = [crop for crop in crops if crop["color"]]
    merged = sum(len(numbers) > 1 for numbers in members.values())
    print(f"{len(crops)} crops matched to SCT tracks, {len(labeled)} with a DEV04 color, "
          f"{len(members)} vehicles ({merged} merged from several numbers)")
    agree = [crop for crop in labeled if crop["ai_color"] == crop["color"]]
    print(f"AI annotation agrees with authors on {len(agree)}/{len(labeled)} crops; wrote {AUTHOR_LABELS}")


if __name__ == "__main__":
    main()
