"""Render a side-by-side clip of one verified cross-camera match."""

import argparse
import csv
import json
import subprocess

import cv2
import numpy as np

from prepare import CAMERAS, CLIP_FPS, DATA, FRAMES
from score import OUT, read_rows

WIDTH, HEIGHT, HEADER = 800, 450, 40
# From the official cam_timestamp/S02.txt. At 5 FPS these can only be aligned
# to the nearest sample; the frame labels below show original clip times.
OFFSET_SECONDS = (0.0, 0.660)
OFFSETS = [round(offset * CLIP_FPS) for offset in OFFSET_SECONDS]


def shared_frames(views):
    return set.intersection(*(set(frame + offset for frame in track) for track, offset in zip(views, OFFSETS)))


def preview_quality(views, row):
    overlap = shared_frames(views)
    visible_area = [
        min(views[cam][frame - OFFSETS[cam]][2] * views[cam][frame - OFFSETS[cam]][3] for cam in range(2))
        for frame in overlap
    ]
    return max(visible_area, default=0) * min(len(overlap), 25) * min(
        int(row[f"{cam}_matched_frames_for_id"]) / int(row[f"{cam}_pred_frames"]) for cam in CAMERAS
    )


def draw_view(frame, cam, pred_id, index, box):
    height, width = frame.shape[:2]
    frame = cv2.resize(frame, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA)
    canvas = np.full((HEADER + HEIGHT, WIDTH, 3), (14, 23, 33), dtype=np.uint8)
    canvas[HEADER:] = frame
    cv2.putText(canvas, f"{cam}  |  t = {(index - 1) / CLIP_FPS:05.1f} s", (14, 27),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
    if box is not None:
        x, y, w, h = box
        sx, sy = WIDTH / width, HEIGHT / height
        x0, y0 = round(x * sx), round(y * sy) + HEADER
        x1, y1 = round((x + w) * sx), round((y + h) * sy) + HEADER
        color = (80, 229, 255)
        cv2.rectangle(canvas, (x0, y0), (x1, y1), color, 2)
        label_y = max(y0, HEADER + 22)
        cv2.rectangle(canvas, (x0, label_y - 22), (x0 + 100, label_y), color, -1)
        cv2.putText(canvas, f"ID {pred_id}", (x0 + 5, label_y - 5),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.53, (15, 20, 28), 2, cv2.LINE_AA)
    return canvas


def export_observed_segments(pred_id, views):
    """Project only visible points; leave any gaps between cameras unfilled."""
    features = []
    for cam, track, offset in zip(CAMERAS, views, OFFSET_SECONDS):
        first_line = (DATA / f"{cam}_calibration.txt").read_text().splitlines()[0]
        rows = first_line.split(":", 1)[1].split(";")
        inverse = np.linalg.inv(np.array([list(map(float, row.split())) for row in rows]))
        frames = sorted(track)
        positions = []
        for frame in frames:
            x, y, w, h = track[frame]
            p = inverse @ [x + w / 2, y + h, 1]
            lat, lon = p[:2] / p[2]
            positions.append([round(float(lon), 7), round(float(lat), 7)])
        for frames_in_segment in np.split(np.arange(len(frames)), np.where(np.diff(frames) != 1)[0] + 1):
            coordinates = [positions[i] for i in frames_in_segment]
            times = [round(offset + (frames[i] - 1) / CLIP_FPS, 3) for i in frames_in_segment]
            if not coordinates or not np.isfinite(coordinates).all():
                continue
            geometry = (
                {"type": "LineString", "coordinates": coordinates}
                if len(coordinates) > 1 else {"type": "Point", "coordinates": coordinates[0]}
            )
            features.append({
                "type": "Feature",
                "properties": {
                    "tracker_id": pred_id,
                    "camera": cam,
                    "sample_times_s": times,
                    "estimated_from": "bottom center of detected bounding box",
                },
                "geometry": geometry,
            })
    (OUT / "observed_segments.geojson").write_text(json.dumps({
        "type": "FeatureCollection",
        "features": features,
    }, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", type=int, help="choose a verified tracker ID")
    args = parser.parse_args()
    with (OUT / "cross_camera_links.csv").open() as file:
        pairs = [row for row in csv.DictReader(file) if row["result"] == "correct"]
    if args.id is not None:
        pairs = [row for row in pairs if int(row["tracker_id"]) == args.id]
    if not pairs:
        raise SystemExit("No verified pair to render.")

    tracks = [
        read_rows(OUT / f"{i}_{cam}" / "mtmc.txt")[1] for i, cam in enumerate(CAMERAS)
    ]
    row = max(pairs, key=lambda row: preview_quality([view[int(row["tracker_id"])] for view in tracks], row))
    pred_id = int(row["tracker_id"])
    views = [view[pred_id] for view in tracks]
    overlap = shared_frames(views)
    first = max(1 + max(OFFSETS), min(min(track) + offset for track, offset in zip(views, OFFSETS)) - 5)
    last = min(FRAMES + min(OFFSETS), max(max(track) + offset for track, offset in zip(views, OFFSETS)) + 5)
    if overlap:
        hero = max(overlap, key=lambda frame: min(
            views[i][frame - OFFSETS[i]][2] * views[i][frame - OFFSETS[i]][3] for i in range(2)
        ))
    else:
        hero = (first + last) // 2
    first, last = max(first, hero - 35), min(last, hero + 35)
    captures = [cv2.VideoCapture(str(DATA / f"{cam}.mp4")) for cam in CAMERAS]
    rendered = OUT / "same_car.mp4"
    try:
        for capture, offset in zip(captures, OFFSETS):
            if not capture.isOpened() or not capture.set(cv2.CAP_PROP_POS_FRAMES, first - offset - 1):
                raise OSError("Could not open and seek to the example in the source clip.")
        subprocess_args = [
            "ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pixel_format", "bgr24",
            "-video_size", f"{2 * WIDTH}x{HEIGHT + HEADER}", "-framerate", str(CLIP_FPS),
            "-i", "pipe:0", "-an", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", rendered,
        ]
        with subprocess.Popen(subprocess_args, stdin=subprocess.PIPE) as encoder:
            for frame in range(first, last + 1):
                tiles = []
                for i, (capture, cam, offset) in enumerate(zip(captures, CAMERAS, OFFSETS)):
                    ok, image = capture.read()
                    if not ok:
                        raise OSError(f"Could not read frame {frame - offset} from {cam}")
                    tiles.append(draw_view(image, cam, pred_id, frame - offset, views[i].get(frame - offset)))
                combined = np.hstack(tiles)
                encoder.stdin.write(combined.tobytes())
                if frame == hero:
                    cv2.imwrite(str(OUT / "same_car.jpg"), combined)
            encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError("FFmpeg could not encode the example.")
    finally:
        for capture in captures:
            capture.release()
    (OUT / "example.json").write_text(json.dumps(row, indent=2) + "\n")
    export_observed_segments(pred_id, views)
    print(f"{rendered} | tracker ID {pred_id} | annotated vehicle {row[f'{CAMERAS[0]}_gt_id']}")


if __name__ == "__main__":
    main()
