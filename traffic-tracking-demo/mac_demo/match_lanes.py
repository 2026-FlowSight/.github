"""Re-link saved tracklets with road directions and sequential camera handoffs."""

import argparse
import json
import math
import sys
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

import numpy as np

from prepare import (
    CAMERAS, CLIP_FPS, DATA, SCENE_CAMERAS,
    add_clip_arguments, clip_directory, read_camera_offsets, read_clip, run_name_for_scene,
)

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "vehicle_mtmc"))

from mot.projection_3d import Projector
from mot.appearance import track_similarity
from mot.tracklet_processing import load_tracklets, save_tracklets_txt, split_tracklet
from mtmc.cameras import CameraLayout
from mtmc.mtmc_clustering import mtmc_clustering
from mtmc.multicam_tracklet import get_tracks_by_cams
from s05_movements import OUTPUT_SUFFIX as MOVEMENT_SUFFIX, classify_tracks, movement_filter
from university_route import OUTPUT_SUFFIX, preferred_handoffs


# Dodge Street runs east-northeast through the S02 scene center. The north
# carriageway is westbound and the south carriageway is eastbound.
CENTER_LAT, CENTER_LON = 42.491916, -90.723723
ROAD_BEARING = math.radians(77)
ROAD_AXIS = np.array([math.sin(ROAD_BEARING), math.cos(ROAD_BEARING)])
ROAD_LEFT = np.array([-ROAD_AXIS[1], ROAD_AXIS[0]])
METERS_PER_LATITUDE = 111_195
METERS_PER_LONGITUDE = METERS_PER_LATITUDE * math.cos(math.radians(CENTER_LAT))
UPSTREAM = {"westbound": "c006", "eastbound": "c009"}
ROAD_CAMERA_PAIR = frozenset(CAMERAS)
MAX_CAMERA_OVERLAP = Fraction("1.5")
MIN_FRAMES_AFTER_HANDOFF = 5
MIN_SIMILARITY = 0.5


def street_direction(track, projector, fps):
    """Classify a through movement from repeated motion on its carriageway."""
    boxes = np.asarray(track.bboxes, dtype=float)
    image_points = np.column_stack((boxes[:, 0] + boxes[:, 2] / 2,
                                    boxes[:, 1] + boxes[:, 3], np.ones(len(boxes))))
    world = image_points @ projector.inv_homography.T
    with np.errstate(divide="ignore", invalid="ignore"):
        latlon = world[:, :2] / world[:, 2:3]
    east = (latlon[:, 1] - CENTER_LON) * METERS_PER_LONGITUDE
    north = (latlon[:, 0] - CENTER_LAT) * METERS_PER_LATITUDE
    points = np.column_stack((east, north))
    with np.errstate(invalid="ignore"):
        along, across = points @ ROAD_AXIS, points @ ROAD_LEFT

    # Ignore the turning area around Century Drive and the far horizon where
    # small image errors are amplified by the projection.
    driveable = (
        (np.abs(along) >= 14) & (np.abs(along) <= 150)
        & (np.abs(across) >= 2.5) & (np.abs(across) <= 32)
    )
    step = max(1, round(0.6 * fps))
    votes = Counter()
    for current in range(step, len(boxes)):
        earlier = current - step
        if not (driveable[current] and driveable[earlier]):
            continue
        elapsed = (track.frames[current] - track.frames[earlier]) / fps
        if elapsed > 1.2 or along[current] * along[earlier] < 0:
            continue
        movement = along[current] - along[earlier]
        if abs(movement) < max(2.0, 1.5 * abs(across[current] - across[earlier])):
            continue
        if across[current] > 0 and across[earlier] > 0 and movement < 0:
            votes["westbound"] += 1
        elif across[current] < 0 and across[earlier] < 0 and movement > 0:
            votes["eastbound"] += 1
    if votes:
        direction, support = votes.most_common(1)[0]
        if support >= 3 and support >= 0.8 * votes.total():
            return direction
    return None


def scene_time(track, frame, offsets, cameras=CAMERAS):
    return offsets[cameras[track.cam]] + Fraction(frame, CLIP_FPS)


def plan_handoff(source, destination, directions, offsets, cameras=CAMERAS, overlap_allowed=None):
    """Find the first destination frame at or after the source frame has ended."""
    source_start = scene_time(source, source.frames[0], offsets, cameras)
    destination_start = scene_time(destination, destination.frames[0], offsets, cameras)
    if source_start == destination_start:
        return None
    if destination_start < source_start:
        source, destination = destination, source
        destination_start = source_start
    direction = directions[id(source)]
    source_cam, destination_cam = cameras[source.cam], cameras[destination.cam]
    if (direction and direction == directions[id(destination)]
            and {source_cam, destination_cam} == ROAD_CAMERA_PAIR and source_cam != UPSTREAM[direction]):
        return None

    # Each displayed frame, including the last, occupies one sample interval.
    release = scene_time(source, source.frames[-1] + 1, offsets, cameras)
    if (release - destination_start > MAX_CAMERA_OVERLAP
            and (overlap_allowed is None or not overlap_allowed(source, destination))):
        return None
    earliest_frame = math.ceil((release - offsets[destination_cam]) * CLIP_FPS)
    cut = bisect_left(destination.frames, earliest_frame)
    if len(destination.frames) - cut < MIN_FRAMES_AFTER_HANDOFF:
        return None
    return source, destination, cut, release


def compatibility_filter(directions, rejected, offsets=None, cameras=CAMERAS, movement_allowed=None, overlap_allowed=None):
    def compatible(a, b):
        first, second = directions[id(a)], directions[id(b)]
        if first is not None and second is not None:
            if first != second:
                rejected["opposite_directions"] += 1
                return False
            if {cameras[a.cam], cameras[b.cam]} == ROAD_CAMERA_PAIR:
                upstream, downstream = (a, b) if cameras[a.cam] == UPSTREAM[first] else (b, a)
                if upstream.global_start > downstream.global_end + 0.5:
                    rejected["reversed_camera_order"] += 1
                    return False
        if offsets is not None:
            plan = plan_handoff(a, b, directions, offsets, cameras, overlap_allowed)
            if plan is None:
                rejected["no_sequential_handoff"] += 1
                return False
            if movement_allowed is not None and not movement_allowed(plan[0], plan[1]):
                rejected["incompatible_road_movement"] += 1
                return False
        return True

    return compatible


def assign_after_handoff(linked, camera_tracks, directions, offsets):
    """Keep early destination detections under their own ID until release."""
    handoffs = {}
    next_local_id = len(linked)
    for match in linked:
        if len(match.tracks) != len(CAMERAS):
            continue
        plan = plan_handoff(*match.tracks, directions, offsets)
        if plan is None:
            raise RuntimeError(f"Link {match.id} does not have a valid handoff.")
        source, destination, cut, release = plan
        arrival = scene_time(destination, destination.frames[cut], offsets)
        handoffs[match.id] = {
            "from": CAMERAS[source.cam],
            "to": CAMERAS[destination.cam],
            "gap_seconds": float(arrival - release),
            "earlier_destination_frames": cut,
        }
        if cut:
            prefix, suffix = split_tracklet(destination, cut, next_local_id)
            suffix.track_id = match.id
            output = camera_tracks[destination.cam]
            output[output.index(destination)] = suffix
            output.append(prefix)
            next_local_id += 1
    return handoffs


def assign_sequential_chains(
    linked, layout, directions, offsets, cameras, use_gallery=False, preferred=None, movement_allowed=None,
    overlap_allowed=None, appearances=None,
):
    """Split clusters into ordered chains and keep early frames under separate IDs."""
    by_camera = [[] for _ in cameras]
    handoffs, links = defaultdict(list), defaultdict(dict)
    next_id = len(linked)
    for match in linked:
        members = {id(track) for track in match.tracks}
        successor = {
            source: target for source, target in (preferred or {}).items()
            if source in members and target in members
        }
        predecessor = {target: source for source, target in successor.items()}
        tails = {}
        for track in sorted(match.tracks, key=lambda item: scene_time(item, item.frames[0], offsets, cameras)):
            candidates = []
            for chain_id, source in tails.items():
                if successor.get(id(source), id(track)) != id(track):
                    continue
                if predecessor.get(id(track), id(source)) != id(source):
                    continue
                if directions[id(source)] and directions[id(track)] and directions[id(source)] != directions[id(track)]:
                    continue
                plan = plan_handoff(source, track, directions, offsets, cameras, overlap_allowed)
                if plan is None or plan[0] is not source:
                    continue
                if movement_allowed is not None and not movement_allowed(source, track):
                    continue
                _, _, cut, release = plan
                arrival = scene_time(track, track.frames[cut], offsets, cameras)
                gap = arrival - release
                similarity = track_similarity(source, track) if use_gallery else float(np.dot(source.mean_feature, track.mean_feature))
                if similarity >= MIN_SIMILARITY and gap <= layout.dtmax[source.cam][track.cam]:
                    candidates.append((similarity, -gap, chain_id, cut, source.cam))

            cam = cameras[track.cam]
            output = track
            if candidates:
                _, negative_gap, chain_id, cut, source_index = max(candidates)
                handoffs[chain_id].append({
                    "from": cameras[source_index], "to": cam,
                    "gap_seconds": float(-negative_gap), "earlier_destination_frames": cut,
                })
                if predecessor.get(id(track)) == id(tails[chain_id]):
                    handoffs[chain_id][-1]["route"] = "University Avenue"
                if cut:
                    prefix, output = split_tracklet(track, cut, next_id)
                    by_camera[track.cam].append(prefix)
                    next_id += 1
            elif not tails:
                chain_id = match.id
            else:
                chain_id = next_id
                next_id += 1
            output.track_id = chain_id
            by_camera[track.cam].append(output)
            if appearances is not None:
                appearances[id(output)] = track
            links[chain_id][cam] = directions[id(track)]
            tails[chain_id] = track
    return by_camera, handoffs, {identity: links[identity] for identity in handoffs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--all-cameras", action="store_true", help="re-link the four-camera run")
    parser.add_argument("--continuity", action="store_true", help="compare appearance galleries from the continuity run")
    parser.add_argument("--handoff", action="store_true", help="transfer an ID only after it leaves its source camera")
    add_clip_arguments(parser)
    parser.add_argument("--university-route", action="store_true", help="apply the calibrated S05 University Avenue preference")
    parser.add_argument("--s05-movements", action="store_true", help="apply the S05 road movements and stationary filter")
    parser.add_argument("--s05-tracking", action="store_true", help="reconnect S05 tracks and follow vehicles across detection gaps")
    parser.add_argument("--s05-pair-memory", action="store_true",
                        help="transfer recent appearance and arrival evidence between c025 and c026")
    args = parser.parse_args()
    data = clip_directory(args.scene, args.start, args.frames)
    use_tracking = args.s05_tracking or args.s05_pair_memory
    use_movements = args.s05_movements or use_tracking
    use_university = args.university_route or use_movements
    if use_university and (args.scene != "S05" or not args.handoff):
        parser.error("The University Avenue modes need --scene S05 --handoff")
    additional_scene = args.scene != "S02"
    if additional_scene:
        if not args.handoff:
            parser.error("Use --handoff to re-link an additional scene.")
        clip = read_clip(args.scene, args.start, args.frames)
        cameras = clip["cameras"]
        run_name = run_name_for_scene(args.scene, args.start, args.frames)
        args.continuity = True
        offsets = {cam: Fraction(value) for cam, value in clip["offsets"].items()}
    else:
        cameras = SCENE_CAMERAS if args.all_cameras else CAMERAS
        run_name = "run_four" if args.all_cameras else "run"
        if args.continuity:
            run_name += "_continuity"
        offsets = read_camera_offsets() if args.handoff else None
    source = args.source or BASE / run_name
    suffix = OUTPUT_SUFFIX if args.university_route else "_handoff" if args.handoff else "_lanes"
    if args.s05_movements:
        suffix = MOVEMENT_SUFFIX
    if use_tracking:
        import s05_tracking

        suffix = s05_tracking.OUTPUT_SUFFIX
    if args.s05_pair_memory:
        import s05_pair_memory

        suffix = s05_pair_memory.OUTPUT_SUFFIX
    output_dir = args.output or BASE / (run_name + suffix)
    if output_dir.resolve() == source.resolve():
        parser.error("Use a separate output directory for the lane run.")
    layout = CameraLayout(source / "camera_layout.txt")
    if layout.n_cams != len(cameras):
        parser.error("The configured camera count does not match the source run.")
    tracks, directions = [], {}
    for index, camera in enumerate(cameras):
        local = load_tracklets(source / f"{index}_{camera}" / "mot.pkl")
        if additional_scene:
            directions.update({id(track): None for track in local})
        else:
            projector = Projector(DATA / f"{camera}_calibration.txt")
            for track in local:
                directions[id(track)] = street_direction(track, projector, layout.fps[index])
        tracks.append(local)
    parked, movement_allowed, overlap_allowed = {}, None, None
    tracking_stats, videos = {}, {}
    if use_tracking:
        s05_tracking.cv2.setNumThreads(2)
        projectors = {cam: Projector(data / f"{cam}_calibration.txt") for cam in cameras}
        for index, cam in enumerate(cameras):
            video = videos[cam] = s05_tracking.VideoFrames.load(cam, data, clip["frames"])
            active, removed, trimmed = s05_tracking.remove_parked(tracks[index], video)
            turn_video = video if args.s05_pair_memory and cam in s05_pair_memory.CAMERA_PAIR else None
            tracks[index], joined = s05_tracking.reconnect_tracks(active, projectors[cam], video=turn_video)
            tracking_stats[cam] = {"parked": removed, "trimmed": trimmed, "reconnected": joined}
            print(f"{cam}: removed {removed} parked tracks, reconnected {joined} fragments", flush=True)
        directions = {id(track): None for local in tracks for track in local}
    if use_movements:
        movements, parked = classify_tracks(tracks, cameras, data)
        tracks = [[track for track in local if id(track) not in parked] for local in tracks]
        if use_tracking:
            movement_allowed, overlap_allowed = s05_tracking.supported_handoffs(
                movements, tracks, cameras, offsets, projectors,
            )
        else:
            movement_allowed = movement_filter(movements, cameras)
    rejected = Counter()
    linked = mtmc_clustering(
        tracks, layout, min_sim=MIN_SIMILARITY, linkage="average",
        pair_filter=compatibility_filter(directions, rejected, offsets, cameras, movement_allowed, overlap_allowed),
        use_gallery=args.continuity,
    )
    preferred, profile = {}, None
    if use_university:
        preferred, local_directions, profile = preferred_handoffs(tracks, cameras, offsets, layout, data)
        directions.update(local_directions)

    summary = {
        "tracks_by_direction": {
            camera: dict(Counter(directions[id(track)] or "unknown" for track in local))
            for camera, local in zip(cameras, tracks)
        },
        "links": {
            match.id: {cameras[track.cam]: directions[id(track)] for track in match.tracks}
            for match in linked if len(match.tracks) > 1
        },
        "rejected_candidates_after_time_check": dict(rejected),
    }
    by_camera = get_tracks_by_cams(linked)
    appearances = {} if args.s05_pair_memory else None
    if offsets is not None:
        if args.all_cameras or additional_scene:
            by_camera, summary["handoffs"], summary["links"] = assign_sequential_chains(
                linked, layout, directions, offsets, cameras, use_gallery=args.continuity,
                preferred=preferred, movement_allowed=movement_allowed, overlap_allowed=overlap_allowed,
                appearances=appearances,
            )
        else:
            summary["handoffs"] = assign_after_handoff(linked, by_camera, directions, offsets)
    if args.s05_pair_memory:
        summary["pair_memory"] = s05_pair_memory.transfer_memory(
            by_camera, summary["handoffs"], summary["links"], appearances, videos, cameras, offsets, projectors, data,
        )
        print(f"Added {summary['pair_memory']['links_added']} c025/c026 handoffs from recent views", flush=True)
    if profile is not None:
        summary["university_avenue"] = {
            "pace_by_direction": profile,
            "preferred_pairs": len(preferred),
            "used_pairs": sum(handoff.get("route") == "University Avenue"
                              for chain in summary["handoffs"].values() for handoff in chain),
        }
    if use_movements:
        output_movements, _ = classify_tracks(by_camera, cameras, data)
        movements_by_id = defaultdict(dict)
        for cam, local in zip(cameras, by_camera):
            for track in local:
                movement = output_movements[id(track)]
                if movement.entry or movement.exit:
                    movements_by_id[track.track_id][cam] = asdict(movement)
        parked_counts = Counter(parked.values())
        parked_counts.update({cam: stats["parked"] for cam, stats in tracking_stats.items()})
        summary["road_movements"] = {
            "parked_by_camera": dict(parked_counts),
            "tracks": movements_by_id,
        }
    if use_tracking:
        smooth = s05_pair_memory.CAMERA_PAIR if args.s05_pair_memory else ()
        summary["tracking"] = {
            "by_camera": tracking_stats,
            "estimates": s05_tracking.tracking_estimates(by_camera, videos, cameras, offsets, smooth_cameras=smooth),
        }
    for index, (camera, camera_tracks) in enumerate(zip(cameras, by_camera)):
        output = output_dir / f"{index}_{camera}"
        output.mkdir(parents=True, exist_ok=True)
        save_tracklets_txt(camera_tracks, output / "mtmc.txt")
    (output_dir / "lane_directions.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"Saved {len(summary['links'])} camera links to {output_dir}")


if __name__ == "__main__":
    main()
