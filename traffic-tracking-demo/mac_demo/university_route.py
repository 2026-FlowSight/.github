"""Fit and apply a travel-time preference for University Avenue in CityFlow S05."""

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from prepare import (
    CLIP_FPS, DATA, S05_CAMERAS, S05_UNIVERSITY_CAMERAS as CAMERAS, SOURCE_FPS, SECONDS,
    clip_directory, read_camera_offsets,
)

sys.path.insert(0, str(DATA.parent.parent / "vehicle_mtmc"))

from mot.appearance import track_similarity
from mot.projection_3d import Projector


DATA_S05 = DATA / "S05"
PROFILE = DATA_S05 / "university_avenue.json"
OUTPUT_SUFFIX = "_university"
DIRECTION_NAMES = {1: "eastbound", -1: "westbound"}
METERS_LATITUDE = 111_195
CENTER_LATITUDE, CENTER_LONGITUDE = 42.49880, -90.68445
METERS_LONGITUDE = METERS_LATITUDE * math.cos(math.radians(CENTER_LATITUDE))


@dataclass(frozen=True)
class Endpoint:
    direction: int
    east: float


def ground_positions(projector, boxes):
    boxes = np.asarray(boxes, dtype=float)
    pixels = np.column_stack((boxes[:, 0] + boxes[:, 2] / 2, boxes[:, 1] + boxes[:, 3], np.ones(len(boxes))))
    world = pixels @ projector.inv_homography.T
    with np.errstate(divide="ignore", invalid="ignore"):
        east = (world[:, 1] / world[:, 2] - CENTER_LONGITUDE) * METERS_LONGITUDE
        north = (world[:, 0] / world[:, 2] - CENTER_LATITUDE) * METERS_LATITUDE
    return np.column_stack((east, north))


def road_endpoints(projector, frames, boxes, fps, east_limit=250):
    east, north = ground_positions(projector, boxes).T
    # Approximation of the University Avenue centerline between the cameras,
    # from the local map. The width allows for both lanes and projection error.
    with np.errstate(invalid="ignore"):
        on_road = (east >= -310) & (east <= east_limit) & (np.abs(north - (0.164 * east - 5)) <= 16)
    time = np.asarray(frames) / fps
    step = max(1, round(0.8 * fps))
    if len(time) <= step:
        return None, None
    with np.errstate(invalid="ignore"):
        motion = east[step:] - east[:-step]
        usable = on_road[step:] & on_road[:-step] & (time[step:] - time[:-step] <= 1.6)
        usable &= np.abs(motion) >= 2.5

    def endpoint(edge, window):
        movements = motion[usable & window]
        if on_road[edge].sum() < 2 or len(movements) < 3:
            return None
        passed_east = np.count_nonzero(movements > 0)
        passed_west = len(movements) - passed_east
        if max(passed_east, passed_west) < 0.8 * len(movements):
            return None
        return Endpoint(1 if passed_east > passed_west else -1, float(np.median(east[edge][on_road[edge]])))

    return (
        endpoint(slice(0, 3), time[step:] <= time[0] + 10),
        endpoint(slice(-3, None), time[:-step] >= time[-1] - 10),
    )


def transfer_distance(departure, arrival, direction):
    if departure and arrival and departure.direction == arrival.direction == direction:
        return (arrival.east - departure.east) * direction
    return 0


def annotations_file(camera):
    return DATA_S05 / "metadata" / "validation" / "S05" / camera / "gt" / "gt.txt"


def calibration_tracks(camera, offset, minimum_start, excluded_ids):
    by_id = defaultdict(list)
    labels = annotations_file(camera)
    with labels.open(newline="") as file:
        for row in csv.reader(file):
            frame, identity, *box = map(int, row[:6])
            if identity not in excluded_ids:
                by_id[identity].append((frame - 1, box))
    projector = Projector(labels.parent.parent / "calibration.txt")
    records = {}
    for identity, rows in by_id.items():
        frames, boxes = zip(*sorted(rows))
        start = frames[0] / SOURCE_FPS + offset
        if start >= minimum_start:
            entry, exit = road_endpoints(projector, frames, boxes, SOURCE_FPS)
            records[identity] = (start, (frames[-1] + 1) / SOURCE_FPS + offset, entry, exit)
    return records


def fit_profile(start=0):
    output = clip_directory("S05", start) / PROFILE.name
    minimum_start = start + SECONDS
    offsets = read_camera_offsets(DATA_S05, "S05")
    excluded_ids = set()
    if start:
        # Exclude vehicles already present in any of the four cameras before the calibration interval.
        for cam in S05_CAMERAS:
            with annotations_file(cam).open(newline="") as file:
                first_frame = math.ceil((minimum_start - offsets[cam]) * SOURCE_FPS)
                excluded_ids.update(int(row[1]) for row in csv.reader(file) if int(row[0]) - 1 < first_frame)
    tracks = {cam: calibration_tracks(cam, float(offsets[cam]), minimum_start, excluded_ids) for cam in CAMERAS}
    pairs = ((CAMERAS, 1), (CAMERAS[::-1], -1))
    profile = {}
    for (origin, target), direction in pairs:
        first, second = tracks[origin], tracks[target]
        speeds = []
        for identity in first.keys() & second.keys():
            _, release, _, departure = first[identity]
            arrival, _, entrance, _ = second[identity]
            distance = transfer_distance(departure, entrance, direction)
            gap = arrival - release
            if gap > 0 and distance > 0:
                speed = distance / gap
                if 1 <= speed <= 35:
                    speeds.append(speed)
        if len(speeds) < 5:
            raise ValueError(f"Insufficient S05 calibration passages from {origin} to {target}")
        log_speeds = np.log(speeds)
        median = float(np.median(log_speeds))
        spread = max(0.35, 1.4826 * float(np.median(np.abs(log_speeds - median))))
        profile[DIRECTION_NAMES[direction]] = {"log_speed": median, "spread": spread, "samples": len(speeds)}
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(profile, indent=2) + "\n")
    temporary.replace(output)
    print(json.dumps(profile, indent=2))


def preferred_handoffs(tracks, cameras, offsets, layout, data=DATA_S05):
    """Compare the two cameras using their road motion and multiple vehicle views."""
    profile = json.loads((data / PROFILE.name).read_text())
    by_camera = {}
    motion = {}
    directions = {}
    for cam in CAMERAS:
        local = by_camera[cam] = tracks[cameras.index(cam)]
        projector = Projector(data / f"{cam}_calibration.txt")
        for track in local:
            entry, exit = motion[id(track)] = road_endpoints(projector, track.frames, track.bboxes, CLIP_FPS)
            if entry and exit and entry.direction == exit.direction:
                directions[id(track)] = DIRECTION_NAMES[entry.direction]
    candidates = defaultdict(list)
    for pair, sign in ((CAMERAS, 1), (CAMERAS[::-1], -1)):
        origin, target = pair
        learned = profile[DIRECTION_NAMES[sign]]
        limit = layout.dtmax[cameras.index(origin)][cameras.index(target)]
        for first in by_camera[origin]:
            release = offsets[origin] + (first.frames[-1] + 1) / CLIP_FPS
            for second in by_camera[target]:
                gap = float(offsets[target] + second.frames[0] / CLIP_FPS - release)
                distance = transfer_distance(motion[id(first)][1], motion[id(second)][0], sign)
                if not (0 < gap <= limit and distance > 0):
                    continue
                z = (math.log(distance / gap) - learned["log_speed"]) / learned["spread"]
                time_support = math.exp(-0.5 * z * z)
                if time_support < 0.1:
                    continue
                galleries = [getattr(track, "appearance_gallery", None) for track in (first, second)]
                if not all(gallery is not None and len(gallery) >= 2 for gallery in galleries):
                    continue
                appearance = track_similarity(first, second)
                score = appearance + 0.12 * time_support
                if appearance >= 0.5 and score >= 0.57:
                    item = (score, id(first), id(second))
                    candidates[id(first)].append(item)
                    candidates[id(second)].append(item)

    # A preferred pair must win at both cameras. Similar-looking alternatives
    # within the margin fall back to the regular matcher.
    best = {}
    for track, options in candidates.items():
        options.sort(reverse=True)
        if len(options) == 1 or options[0][0] - options[1][0] >= 0.05:
            best[track] = options[0]
    selection = {
        source: destination for _, source, destination in best.values()
        if best.get(source) == best.get(destination)
    }
    return selection, directions, profile


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=int, default=0, help="S05 evaluation start in source seconds")
    fit_profile(parser.parse_args().start)
