"""Export CityFlow tracking results, videos and local maps for the dashboard."""

import argparse
import csv
import json
import math
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from fractions import Fraction
from functools import partial
from itertools import combinations
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path[:0] = [str(BASE.parent), str(BASE.parent.parent / "vehicle_mtmc")]

from mot.projection_3d import Projector
from prepare import (
    CAMERAS, CLIP_FPS, DATA, FRAMES, S05_CAMERA_GROUPS, SCENE_CAMERAS,
    S05_PAIR_MEMORY_SUFFIX as PAIR_MEMORY_SUFFIX, S05_TRACKING_SUFFIX as TRACKING_SUFFIX,
    add_clip_arguments, clip_directory, read_camera_offsets, read_clip, run_name_for_scene, sample_annotations,
)
from score import OUT as RESULTS, handoff_sequence, link_status, read_rows
from s05_movements import JUNCTION_CAMERA, OUTPUT_SUFFIX as MOVEMENT_SUFFIX
from university_route import OUTPUT_SUFFIX as UNIVERSITY_SUFFIX

DESTINATION = BASE / "dist"
SCENE = DATA / "metadata" / "validation" / "S02"

# Approximate scene center, camera markers and arrow bearings from
# cam_loc/S02.png and the dataset README.
CENTER = (-90.723723, 42.491916)
CAMERA_MARKERS = {
    "c006": (-90.72348, 42.49200, 90),
    "c009": (-90.72392, 42.49185, 270),
    "c007": (-90.72382, 42.49206, 350),
    "c008": (-90.72366, 42.49186, 170),
}
METERS_LAT = 111_195
S02_BOUNDS = (-90.7305, 42.4887, -90.717, 42.4952)
PLACES = {
    "S02": {
        "label": "Dodge Street",
        "location": "Dodge Street × Century Drive",
        "scheme": "media/s02.png",
    },
    "S01": {
        "label": "Northwest Arterial",
        "location": "Northwest Arterial × John F. Kennedy Road",
        "scheme": "media/S01/camera-layout.png",
    },
    "S05": {
        "label": "University Avenue",
        "location": "University Avenue · dve susedné križovatky",
        "scheme": "media/S05/camera-layout.png",
    },
}
# Markers and headings are estimates from the CityFlow camera sketch and
# projection of a point close to the camera. They are not surveyed coordinates.
MAP_CONFIG = {
    "S01": {
        "center": (-90.723601, 42.525678),
        "bounds": (-90.7275, 42.5235, -90.7200, 42.5285),
        "markers": {
            "c001": (-90.72355, 42.52580, 146, (20, -16)),
            "c002": (-90.72348, 42.52560, 332, (-27, -8)),
            "c003": (-90.72375, 42.52559, 73, (-23, 18)),
            "c004": (-90.72335, 42.52567, 254, (26, 9)),
            "c005": (-90.72351, 42.52543, 6, (0, 23)),
        },
        "labels": (
            ("Northwest Arterial", -90.72465, 42.52529),
            ("John F. Kennedy Rd", -90.72402, 42.52627),
        ),
    },
    "S05": {
        "center": (-90.68445, 42.49880),
        "bounds": (-90.6902, 42.4961, -90.6786, 42.5013),
        "markers": {
            "c025": (-90.68084, 42.49915, 295, (13, 16)),
            "c026": (-90.68165, 42.49909, 257, (0, 17)),
            "c027": (-90.68789, 42.49839, 83, (19, -25)),
            "c028": (-90.68820, 42.49836, 137, (-16, -24)),
        },
        "labels": (
            ("University Avenue", -90.68476, 42.49883),
            ("N Grandview Avenue", -90.68792, 42.49774),
            ("Glen Oak Street", -90.68316, 42.49953),
        ),
    },
}
ROAD_CLASSES = {
    "motorway": "main",
    "trunk": "main",
    "primary": "main",
    "secondary": "local",
    "tertiary": "local",
    "motorway_link": "local",
    "trunk_link": "local",
    "primary_link": "local",
    "residential": "local",
    "unclassified": "local",
    "service": "service",
    "footway": "path",
    "cycleway": "path",
    "path": "path",
}


def meters(lon, lat, center=CENTER):
    center_lon, center_lat = center
    meters_lon = METERS_LAT * math.cos(math.radians(center_lat))
    return [round((lon - center_lon) * meters_lon, 1), round((lat - center_lat) * METERS_LAT, 1)]


def load_map(filename="dubuque.osm", center=CENTER):
    root = ET.parse(BASE / "source" / filename).getroot()
    nodes = {
        node.get("id"): meters(float(node.get("lon")), float(node.get("lat")), center)
        for node in root.findall("node")
    }
    ways, areas = [], []
    for way in root.findall("way"):
        tags = {tag.get("k"): tag.get("v") for tag in way.findall("tag")}
        points = [nodes.get(nd.get("ref")) for nd in way.findall("nd")]
        # Ways that extend beyond the extract may have nodes we can't render.
        if len(points) < 2 or any(point is None for point in points):
            continue
        road_class = ROAD_CLASSES.get(tags.get("highway"))
        if road_class:
            if filename == "s05.osm" and tags.get("name") == "University Avenue":
                road_class = "main"
            ways.append({"kind": road_class, "points": points})
        if points[0] != points[-1] or len(points) < 4:
            continue
        if "building" in tags:
            areas.append({"kind": "building", "points": points})
        elif tags.get("amenity") == "parking":
            areas.append({"kind": "parking", "points": points})
        elif tags.get("landuse") in {"grass", "forest", "meadow"} or tags.get("leisure") == "park":
            areas.append({"kind": "green", "points": points})
    if not any(way["kind"] == "main" for way in ways):
        raise RuntimeError(f"OpenStreetMap extract has no main roads: {filename}")
    return {"ways": ways, "areas": areas}


def project_box(projector, box, center=CENTER, bounds=S02_BOUNDS, correction=None):
    x, y, w, h = box
    point = (x + w / 2, y + h)
    if correction is not None:
        import cv2
        import numpy as np

        matrix, coefficients = correction
        point = cv2.undistortPoints(np.array([[point]], dtype=float), matrix, coefficients, P=matrix)[0, 0]
    lat, lon = projector.project3d(*point)
    west, south, east, north = bounds
    if west <= lon <= east and south <= lat <= north:
        return meters(float(lon), float(lat), center)
    return [None, None]


def make_view(camera, projector, boxes, label):
    offset = camera["offset"]
    frames = [
        [frame - 1, *box, *projector(box)]
        for frame, box in sorted(boxes.items())
    ]
    return {
        "first": round(offset + frames[0][0] / CLIP_FPS, 3),
        "last": round(offset + frames[-1][0] / CLIP_FPS, 3),
        "until": round(offset + (frames[-1][0] + 1) / CLIP_FPS, 3),
        "label": label,
        "frames": frames,
    }


def estimate_short_gaps(frames, projector):
    """Estimate boxes between two observations of the same ID in one camera."""
    estimates = []
    for previous, following in zip(frames, frames[1:]):
        distance = following[0] - previous[0]
        if not 1 < distance <= CLIP_FPS:
            continue
        a, b = previous[1:5], following[1:5]
        if any(min(a[axis], b[axis]) <= 0 or max(a[axis], b[axis]) > 2.5 * min(a[axis], b[axis]) for axis in (2, 3)):
            continue
        dx = (b[0] + b[2] / 2 - a[0] - a[2] / 2) / max(a[2], b[2])
        dy = (b[1] + b[3] / 2 - a[1] - a[3] / 2) / max(a[3], b[3])
        if math.hypot(dx, dy) > 1.8:
            continue
        for step in range(1, distance):
            box = [round(start + (end - start) * step / distance, 1) for start, end in zip(a, b)]
            estimates.append([previous[0] + step, *box, *projector(box), True])
    return estimates


def focus_time(views, cameras):
    best = None
    for first, second in combinations((camera for camera in cameras if camera["id"] in views), 2):
        rows = {row[0]: row for row in views[second["id"]]["frames"]}
        for row in views[first["id"]]["frames"]:
            scene_time = first["offset"] + row[0] / CLIP_FPS
            other_frame = round((scene_time - second["offset"]) * CLIP_FPS)
            match = rows.get(other_frame)
            if match is None:
                continue
            other_time = second["offset"] + other_frame / CLIP_FPS
            size = min(row[3] * row[4], match[3] * match[4])
            candidate = (size, max(scene_time, other_time))
            if best is None or candidate > best:
                best = candidate
    if best is not None:
        return round(best[1] + 0.02, 3)
    return min(view["first"] for view in views.values())


def read_run(directory, cameras, projectors, preferred_id=None, show_estimates=False, frames=FRAMES):
    camera_ids = [camera["id"] for camera in cameras]
    predictions = {
        cam: read_rows(directory / f"{index}_{cam}" / "mtmc.txt", frames)[1]
        for index, cam in enumerate(camera_ids)
    }
    directions_file = directory / "lane_directions.json"
    match_details = json.loads(directions_file.read_text()) if directions_file.exists() else {}
    handoffs = match_details.get("handoffs", {})
    directions = match_details.get("links", {})
    road_details = match_details.get("road_movements", {})
    movements = road_details.get("tracks", {})
    tracking = match_details.get("tracking")
    evaluation = json.loads((directory / "metrics.json").read_text())

    def track_view(camera, tracker_id, label):
        cam = camera["id"]
        projector = projectors[cam]
        view = make_view(camera, projector, predictions[cam][tracker_id], label)
        view["direction"] = directions.get(str(tracker_id), {}).get(cam)
        if movement := movements.get(str(tracker_id), {}).get(cam):
            view["movement"] = movement
        if tracking is not None:
            estimates = tracking["estimates"].get(str(tracker_id), {}).get(cam, [])
            view["estimates"] = [[frame, *box, *projector(box), True] for frame, *box in estimates]
            if estimates:
                first_estimate = camera["offset"] + estimates[0][0] / CLIP_FPS
                if first_estimate < view["first"]:
                    view["visibleFrom"] = round(first_estimate, 3)
                view["until"] = round(max(view["until"], camera["offset"] + (estimates[-1][0] + 1) / CLIP_FPS), 3)
        elif show_estimates:
            view["estimates"] = estimate_short_gaps(view["frames"], projector)
        return view

    vehicles = []
    with (directory / "cross_camera_links.csv").open(newline="") as file:
        for link in csv.DictReader(file):
            tracker_id = int(link["tracker_id"])
            views = {}
            for camera in cameras:
                cam = camera["id"]
                if tracker_id not in predictions[cam]:
                    continue
                label = int(link[f"{cam}_gt_id"]) if link[f"{cam}_gt_id"] else None
                view = track_view(camera, tracker_id, label)
                view["matches"] = int(link[f"{cam}_matched_frames_for_id"])
                views[cam] = view
            sequence = [
                {
                    **handoff,
                    "arrival": views[handoff["to"]]["first"],
                    "status": link_status([views[handoff["from"]]["label"], views[handoff["to"]]["label"]]),
                }
                for handoff in handoff_sequence(handoffs.get(str(tracker_id)))
            ]
            if sequence:
                source = views[sequence[0]["from"]]
                focus = round(max(source["first"], source["until"] - 1), 3)
            else:
                focus = focus_time(views, cameras)
            vehicles.append({
                "id": tracker_id, "status": link["result"], "views": views,
                "focus": focus, "handoffs": sequence,
            })

    local_vehicles = []
    if road_details:
        linked_ids = {vehicle["id"] for vehicle in vehicles}
        for camera in cameras:
            cam = camera["id"]
            if tracking is None and cam != JUNCTION_CAMERA:
                continue
            for tracker_id in sorted(predictions[cam]):
                if tracker_id in linked_ids:
                    continue
                movement = movements.get(str(tracker_id), {}).get(cam)
                if tracking is None and (not movement or {movement["entry"], movement["exit"]} != {"north", "south"}):
                    continue
                label = evaluation.get("local_annotations", {}).get(cam, {}).get(str(tracker_id))
                view = track_view(camera, tracker_id, label)
                local_vehicles.append({
                    "id": tracker_id, "status": "local", "views": {cam: view},
                    "focus": round((view["first"] + view["last"]) / 2, 3), "handoffs": [],
                })

    if not vehicles:
        preferred_id = local_vehicles[0]["id"] if local_vehicles else None
    elif not any(vehicle["id"] == preferred_id for vehicle in vehicles):
        preferred_id = max(vehicles, key=lambda vehicle: (
            vehicle["status"] == "correct",
            len(vehicle["views"]),
            sum(len(view["frames"]) for view in vehicle["views"].values()),
        ))["id"]
    shared = evaluation.get("annotated_ids_visible_in_multiple_cameras")
    if shared is None:
        shared = evaluation["annotated_ids_visible_in_both_cameras"]
    return {
        "cameras": camera_ids,
        "vehicles": vehicles,
        **({"localVehicles": local_vehicles} if local_vehicles else {}),
        "initialId": preferred_id,
        "metrics": {
            "shared": shared,
            "found": evaluation["correctly_linked_unique_annotated_ids"],
            "proposed": evaluation["predicted_cross_camera_links"],
            "correct": evaluation["correct_links"],
            "wrong": evaluation["wrong_links"],
            "unverified": evaluation["unverified_links"],
            "sharedAll": evaluation.get("annotated_ids_visible_in_all_cameras"),
            "foundAll": evaluation.get("correctly_linked_all_camera_annotated_ids"),
            "handoffs": evaluation.get("handoffs"),
            **({"junctions": evaluation["junctions"]} if "junctions" in evaluation else {}),
            **({"cameraPair": evaluation["camera_pair"]} if "camera_pair" in evaluation else {}),
            **({"stationaryRemoved": sum(road_details["parked_by_camera"].values())} if road_details else {}),
            **({"fragmentsReconnected": sum(stats["reconnected"] for stats in tracking["by_camera"].values())}
               if tracking is not None else {}),
        },
    }


def read_references(cameras, projectors, data=DATA, frames=FRAMES):
    references = defaultdict(dict)
    for camera in cameras:
        cam = camera["id"]
        if data != DATA or cam in CAMERAS:
            _, tracks = read_rows(data / f"{cam}_gt.txt", frames)
        else:
            tracks = defaultdict(dict)
            with (SCENE / cam / "gt" / "gt.txt").open(newline="") as file:
                for row in sample_annotations(csv.reader(file)):
                    frame, label, *box = map(int, row[:6])
                    if frame in tracks[label]:
                        raise ValueError(f"Duplicate annotation for {cam}, frame {frame}, vehicle {label}")
                    tracks[label][frame] = box
        for label, boxes in tracks.items():
            references[label][cam] = make_view(camera, projectors[cam], boxes, label)
    return references


def export_s02():
    offsets = read_camera_offsets()

    projectors, cameras = {}, []
    for cam, (lon, lat, heading) in CAMERA_MARKERS.items():
        source = DATA / f"{cam}.mp4"
        video = f"media/{cam}.mp4"
        calibration = DATA / f"{cam}_calibration.txt"
        if cam not in CAMERAS:
            calibration = SCENE / cam / "calibration.txt"
            if not all(path.is_file() for path in (source, calibration, SCENE / cam / "gt" / "gt.txt")):
                continue
        width, height = prepare_dashboard_video(source, DESTINATION / video)
        projectors[cam] = partial(project_box, Projector(calibration))
        cameras.append({
            "id": cam, "offset": float(offsets[cam]), "marker": meters(lon, lat), "heading": heading,
            "width": width, "height": height, "file": video,
        })

    model_cameras = [camera for camera in cameras if camera["id"] in CAMERAS]
    preferred_id = int(json.loads((RESULTS / "example.json").read_text())["tracker_id"])
    baseline = read_run(RESULTS, model_cameras, projectors, preferred_id)
    if not baseline["vehicles"]:
        raise RuntimeError(f"No cross-camera links found in {RESULTS}.")
    runs = {"baseline": baseline}
    for name in ("lanes", "handoff"):
        directory = RESULTS.with_name(f"run_{name}")
        if (directory / "metrics.json").exists():
            run = read_run(directory, model_cameras, projectors, preferred_id)
            if run["vehicles"]:
                runs[name] = run
    cameras_by_id = {camera["id"]: camera for camera in cameras}
    if all(cam in cameras_by_id for cam in SCENE_CAMERAS):
        all_cameras = [cameras_by_id[cam] for cam in SCENE_CAMERAS]
        for name, output, show_estimates in (
            ("four", "run_four", False),
            ("fourHandoff", "run_four_handoff", False),
            ("continuity", "run_four_continuity", True),
            ("continuityHandoff", "run_four_continuity_handoff", True),
        ):
            directory = RESULTS.with_name(output)
            if (directory / "metrics.json").is_file():
                run = read_run(directory, all_cameras, projectors, show_estimates=show_estimates)
                if run["vehicles"]:
                    runs[name] = run
    payload = {
        "fps": CLIP_FPS, "frames": FRAMES, "cameras": cameras, "runs": runs,
        "modelCameras": list(CAMERAS), "references": read_references(cameras, projectors),
    }
    shutil.copyfile(DATA / "metadata" / "cam_loc" / "S02.png", DESTINATION / PLACES["S02"]["scheme"])
    write_asset("S02Map", load_map())
    write_asset("S02Data", payload)
    for name, run in runs.items():
        print(f"{name}: {len(run['vehicles'])} vehicle links exported to {DESTINATION}")
    print(f"{len(cameras)} cameras and {len(payload['references'])} annotated IDs")


def write_asset(name, value):
    output = DESTINATION / f"{name}.js"
    temporary = output.with_suffix(".tmp")
    temporary.write_text(f"window.{name} = " + json.dumps(value, separators=(",", ":")) + ";\n")
    temporary.replace(output)


def prepare_dashboard_video(source, target):
    raw = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height", "-of", "csv=p=0", source,
    ], text=True)
    width, height = map(int, raw.strip().split(","))
    if target.is_file() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns:
        return width, height
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".part.mp4")
    try:
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-nostdin", "-i", source,
            "-an", "-vf", f"scale=-2:{min(height, 720)}",
            "-threads", "2", "-c:v", "libx264", "-preset", "fast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", temporary,
        ], check=True)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"{target.name}: dashboard video ready", flush=True)
    return width, height


def prepare_media(scene, clip, start=0):
    data = clip_directory(scene, start, clip["frames"])
    destination = DESTINATION / "media" / data.name
    scheme = "S0345" if scene == "S05" else scene
    layout = DESTINATION / PLACES[scene]["scheme"]
    if data.name == scene or not layout.is_file():
        layout.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(clip_directory(scene) / "metadata" / "cam_loc" / f"{scheme}.png", layout)
    return {
        cam: prepare_dashboard_video(data / f"{cam}.mp4", destination / f"{cam}.mp4")
        for cam in clip["cameras"]
    }

def projection_for(calibration, center, bounds):
    fields = dict(line.split(":", 1) for line in calibration.read_text().splitlines() if ":" in line)
    correction = None
    if "Intrinsic parameter matrix" in fields and "Distortion coefficients" in fields:
        import numpy as np

        matrix = np.array([np.fromstring(row, sep=" ") for row in fields["Intrinsic parameter matrix"].split(";")])
        coefficients = np.fromstring(fields["Distortion coefficients"], sep=" ")
        correction = (matrix, coefficients)
    return partial(project_box, Projector(calibration), center=center, bounds=bounds, correction=correction)


def export_place(scene, clip, dimensions, annotations_only=False, start=0):
    frames = clip["frames"]
    data = clip_directory(scene, start, frames)
    config = MAP_CONFIG[scene]
    center, bounds = config["center"], config["bounds"]
    cameras, projectors = [], {}
    for cam in clip["cameras"]:
        calibration = data / f"{cam}_calibration.txt"
        projector = projection_for(calibration, center, bounds)
        projectors[cam] = projector
        lon, lat, heading, label_offset = config["markers"][cam]
        width, height = dimensions[cam]
        cameras.append({
            "id": cam, "offset": float(Fraction(clip["offsets"][cam])),
            "marker": meters(lon, lat, center), "heading": heading, "labelOffset": label_offset,
            "width": width, "height": height, "file": f"media/{data.name}/{cam}.mp4",
        })

    runs = {}
    if not annotations_only:
        result = RESULTS.with_name(run_name_for_scene(scene, start, frames))
        folders = [("continuity", result), ("continuityHandoff", result.with_name(result.name + "_handoff"))]
        if scene == "S05":
            folders.extend((name, result.with_name(result.name + suffix)) for name, suffix in (
                ("universityRoute", UNIVERSITY_SUFFIX), ("s05Movements", MOVEMENT_SUFFIX), ("s05Tracking", TRACKING_SUFFIX),
                ("s05PairMemory", PAIR_MEMORY_SUFFIX),
            ))
        for name, directory in folders:
            if not (directory / "metrics.json").is_file():
                continue
            run = read_run(directory, cameras, projectors, show_estimates=True, frames=frames)
            if scene == "S05":
                crossings = [
                    vehicle for vehicle in run["vehicles"]
                    if vehicle["status"] == "correct"
                    and all(vehicle["views"].keys() & set(group) for group in S05_CAMERA_GROUPS)
                ]
                if crossings:
                    run["initialId"] = max(crossings, key=lambda vehicle: len(vehicle["views"]))["id"]
            runs[name] = run
            print(f"{data.name} {name}: {len(run['vehicles'])} vehicle links exported")
        if not runs:
            raise ValueError(f"No scored runs for {data.name}")
    refs = read_references(cameras, projectors, data, frames)
    print(f"{data.name}: {len(cameras)} cameras and {len(refs)} annotated IDs")
    if data.name == scene or not (DESTINATION / f"{scene}Map.js").is_file():
        basemap = load_map(f"{scene.lower()}.osm", center)
        basemap["labels"] = [(name, meters(lon, lat, center)) for name, lon, lat in config["labels"]]
        basemap["bounds"] = [meters(*bounds[:2], center), meters(*bounds[2:], center)]
        write_asset(f"{scene}Map", basemap)
    write_asset(f"{data.name}Data", {
        "fps": CLIP_FPS, "frames": frames, "cameras": cameras, "runs": runs,
        "modelCameras": clip["cameras"], "references": refs,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_clip_arguments(parser)
    parser.add_argument("--annotations-only", action="store_true", help="preview a new scene while its model run is in progress")
    args = parser.parse_args()
    clip_directory(args.scene, args.start, args.frames)
    if args.scene == "S02":
        export_s02()
    else:
        clip = read_clip(args.scene, args.start, args.frames)
        dimensions = prepare_media(args.scene, clip, args.start)
        export_place(args.scene, clip, dimensions, args.annotations_only, args.start)
    places = {}
    for scene, place in PLACES.items():
        if not (DESTINATION / f"{scene}Map.js").is_file() or not (DESTINATION / place["scheme"]).is_file():
            continue
        clips = [{"asset": scene, "start": 0, "frames": FRAMES}] if (DESTINATION / f"{scene}Data.js").is_file() else []
        if scene == "S05":
            for path in DESTINATION.glob("S05_*Data.js"):
                asset = path.stem.removesuffix("Data")
                if match := re.fullmatch(r"S05_(\d+)(?:_(\d+)f)?", asset):
                    clips.append({
                        "asset": asset, "start": int(match[1]),
                        "frames": int(match[2]) if match[2] else FRAMES,
                    })
            clips.sort(key=lambda clip: (clip["frames"] != FRAMES, clip["start"], clip["frames"]))
        if clips:
            places[scene] = {**place, "clips": clips}
    write_asset("DashboardPlaces", places)


if __name__ == "__main__":
    main()
