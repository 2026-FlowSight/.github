"""Transfer recent views and arrival evidence between the two University Avenue cameras."""

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from math import exp

import cv2
import numpy as np

from mot.appearance import track_similarity
from mot.tracklet_processing import split_tracklet
from prepare import CLIP_FPS
from prepare import S05_PAIR_MEMORY_SUFFIX as OUTPUT_SUFFIX
from s05_tracking import follow_visible_vehicle, occupied_boxes
from university_route import ground_positions


CAMERA_PAIR = ("c026", "c025")  # west to east
CALIBRATION_SECONDS = 120
MIN_VISUAL_SIMILARITY = 0.52
MATCH_MARGIN = 0.035


@dataclass
class RoadView:
    camera: str
    track: object
    appearance: object
    offset: int
    road: dict
    arrival_speed: float
    departure_speed: float

    @property
    def start(self):
        return self.offset + self.track.frames[0]

    @property
    def release(self):
        return self.offset + self.track.frames[-1] + 1


def edge_speed(road, frames):
    points = np.array([road[frame] for frame in frames])
    indices = np.asarray(frames)
    if len(indices) < 4:
        return 0.0
    seconds = np.diff(indices, n=1) / CLIP_FPS
    motion = np.diff(points[:, 0])
    speeds = motion / seconds
    usable = (seconds <= 1.2) & (np.abs(speeds) <= 35)
    return float(np.median(speeds[usable])) if usable.any() else 0.0


def road_view(camera, track, appearance, projector, offset):
    points = ground_positions(projector, track.bboxes)
    x, y = points.T
    clock = round(offset * CLIP_FPS)
    road = {
        clock + frame: point for frame, point, along, north in zip(track.frames, points, x, y)
        if 35 <= along <= 335 and abs(north - (0.164 * along - 5)) <= 18
    }
    keys = sorted(road)
    edge = 6 * CLIP_FPS
    head = [frame for frame in keys if frame < clock + track.frames[0] + edge]
    tail = [frame for frame in keys if frame > clock + track.frames[-1] - edge]
    return RoadView(camera, track, appearance, clock, road, edge_speed(road, head), edge_speed(road, tail))


def common_road_points(first, second, end=None):
    frames = sorted(first.road.keys() & second.road.keys())
    if end is not None:
        frames = [frame for frame in frames if frame < end]
    return np.array([first.road[frame] for frame in frames]), np.array([second.road[frame] for frame in frames])


def registration(west, east):
    """Estimate the relative projection shift from moving, similar-looking tracks."""
    displacements = []
    cutoff = CALIBRATION_SECONDS * CLIP_FPS
    for first in west:
        if first.start >= cutoff:
            continue
        for second in east:
            if second.start >= min(cutoff, first.release) or first.start >= second.release:
                continue
            a, b = common_road_points(first, second, cutoff)
            if len(a) < 5:
                continue
            motion_a, motion_b = a[-1, 0] - a[0, 0], b[-1, 0] - b[0, 0]
            if motion_a * motion_b < 4 or min(abs(motion_a), abs(motion_b)) < 2:
                continue
            difference = b - a
            center = np.median(difference, axis=0)
            if np.any(np.abs(center) > [40, 7]) or np.any(np.median(np.abs(difference - center), axis=0) > [5, 3]):
                continue
            if track_similarity(first.appearance, second.appearance) >= 0.62:
                displacements.append(center)
    if not displacements:
        return np.zeros(2), 0
    values = np.array(displacements)
    neighbors = np.all(np.abs(values[:, None, :] - values[None, :, :]) <= [6, 3], axis=2)
    support = neighbors[int(neighbors.sum(axis=1).argmax())]
    return (np.median(values[support], axis=0), int(support.sum())) if support.sum() >= 4 else (np.zeros(2), 0)


def lateral(delta):
    return delta[..., 1] - 0.164 * delta[..., 0]


def route_support(source, target, direction, correction):
    """Check the arrival against a simultaneous sighting or a travel window."""
    if direction * source.departure_speed < -2 or direction * target.arrival_speed < -2:
        return 0.0
    first, second = common_road_points(source, target)
    if len(first) >= 4:
        delta = second - first - correction
        along = float(np.median(np.abs(delta[:, 0])))
        side = float(np.median(np.abs(lateral(delta))))
        if along > 11 or side > 5.5:
            return 0.0
        return exp(-0.5 * ((along / 8) ** 2 + (side / 4) ** 2))

    if not source.road or not target.road:
        return 0.0
    departure, arrival = max(source.road), min(target.road)
    if departure < source.release - 2 * CLIP_FPS or arrival > target.start + 3 * CLIP_FPS:
        return 0.0
    gap = (arrival - departure) / CLIP_FPS
    if not 0 <= gap <= 12:
        return 0.0
    delta = target.road[arrival] - source.road[departure] - correction
    distance, side = direction * delta[0], abs(lateral(delta))
    if side > 6 or not -8 <= distance <= 9 + 26 * gap:
        return 0.0
    speeds = [direction * speed for speed in (source.departure_speed, target.arrival_speed) if direction * speed > 2]
    if not speeds:
        return 0.0
    travel = gap * np.mean(speeds)
    deviation = (distance - travel) / (9 + 0.45 * travel)
    return exp(-0.5 * (deviation ** 2 + (side / 5) ** 2))


def crops_at_edge(view, video, occupied, *, arrival):
    track = view.track
    edge = track.frames[0] if arrival else track.frames[-1]
    samples = [
        (frame, box) for frame, box, confidence in zip(track.frames, track.bboxes, track.conf)
        if abs(frame - edge) <= 4 * CLIP_FPS and confidence >= 0.45
    ]
    if not samples:
        samples = [(edge, track.bboxes[0 if arrival else -1])]
    indices = np.linspace(0, len(samples) - 1, min(4, len(samples)), dtype=int)
    chosen = [samples[index] for index in indices]
    limit = 0 if arrival else len(video.gray)
    followed = follow_visible_vehicle(track, video, occupied, limit, backwards=arrival, allow_turns=True)
    if followed:
        chosen.append(followed[len(followed) // 2])
        if len(followed) >= 4:
            chosen.append(followed[-1])
    return chosen


def crop_descriptor(image, box):
    x, y, width, height = box
    left = max(0, round(x + 0.16 * width))
    right = min(image.shape[1], round(x + 0.84 * width))
    top = max(0, round(y + 0.15 * height))
    bottom = min(image.shape[0], round(y + 0.83 * height))
    if right - left < 8 or bottom - top < 7:
        return None
    crop = cv2.resize(image[top:bottom, left:right], (32, 32), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    bins = np.where(hsv[:, 1] >= 48, hsv[:, 0] // 15, 12 + hsv[:, 2] // 32)
    histogram = np.bincount(bins, minlength=20).astype(np.float32)
    return np.sqrt(histogram / histogram.sum()), float(np.log(width / height))


def recent_descriptors(needed, all_tracks, data, videos):
    signatures = defaultdict(list)
    for camera in CAMERA_PAIR:
        requests = defaultdict(list)
        occupied = occupied_boxes(all_tracks[camera], videos[camera])
        for (identity, arrival), view in needed.items():
            if view.camera == camera:
                for frame, box in crops_at_edge(view, videos[camera], occupied, arrival=arrival):
                    requests[frame].append(((identity, arrival), box))
        if not requests:
            continue
        capture = cv2.VideoCapture(str(data / f"{camera}.mp4"))
        previous = -1
        try:
            for frame, samples in sorted(requests.items()):
                for _ in range(frame - previous):
                    if not capture.grab():
                        raise ValueError(f"Could not read {camera} at frame {frame}")
                ok, image = capture.retrieve()
                if not ok:
                    raise ValueError(f"Could not decode {camera} at frame {frame}")
                previous = frame
                for key, box in samples:
                    if descriptor := crop_descriptor(image, box):
                        signatures[key].append(descriptor)
        finally:
            capture.release()
    return signatures


def edge_gallery(track, arrival):
    gallery = getattr(track, "appearance_gallery", None)
    if gallery is None or not len(gallery):
        return np.asarray([track.mean_feature])
    return gallery[:5] if arrival else gallery[-5:]


def appearance_support(source, target, descriptors):
    earlier = source.appearance
    later = target.appearance
    pairs = edge_gallery(earlier, False) @ edge_gallery(later, True).T
    best = np.sort(pairs, axis=None)[-2:].mean()
    deep = 0.55 * float(best) + 0.45 * track_similarity(earlier, later)
    first = descriptors[id(source.track), False]
    second = descriptors[id(target.track), True]
    if not first or not second:
        return deep
    colour = np.array([[a @ b for b, _ in second] for a, _ in first])
    shape = np.array([[exp(-abs(a - b)) for _, b in second] for _, a in first])
    # A crop match can support a rear or side view within the recent sequence.
    surface = float(np.sort(0.8 * colour + 0.2 * shape, axis=None)[-2:].mean())
    return 0.85 * deep + 0.15 * surface


def transfer_memory(by_camera, handoffs, links, appearances, videos, cameras, offsets, projectors, data):
    """Join a chain ending in one camera to a compatible chain entering the next."""
    chains = defaultdict(list)
    observations = dict(zip(cameras, by_camera))
    road = {camera: [] for camera in CAMERA_PAIR}
    calibration = {camera: [] for camera in CAMERA_PAIR}
    for camera, tracks in observations.items():
        for track in tracks:
            first = offsets[camera] + track.frames[0] / CLIP_FPS
            chains[track.track_id].append((first, camera, track))
            if camera in road and id(track) in appearances:
                original = appearances[id(track)]
                local = road_view(camera, track, original, projectors[camera], offsets[camera])
                road[camera].append(local)
                # The original observations still include frames before the exclusive handoff.
                if offsets[camera] + original.frames[0] / CLIP_FPS < CALIBRATION_SECONDS:
                    calibration[camera].append(local if track is original else road_view(
                        camera, original, original, projectors[camera], offsets[camera],
                    ))
    for chain in chains.values():
        chain.sort(key=lambda item: item[0])
    shift, samples = registration(*[calibration[camera] for camera in CAMERA_PAIR])
    candidates, needed = [], {}
    for direction, pair in ((1, CAMERA_PAIR), (-1, CAMERA_PAIR[::-1])):
        for source in road[pair[0]]:
            source_id = source.track.track_id
            if chains[source_id][-1][2] is not source.track:
                continue
            occupied_cameras = {camera for _, camera, _ in chains[source_id]}
            for target in road[pair[1]]:
                target_id = target.track.track_id
                if target.start <= source.start or target.start > source.release + 20 * CLIP_FPS:
                    continue
                if chains[target_id][0][2] is not target.track:
                    continue
                if occupied_cameras & {camera for _, camera, _ in chains[target_id]}:
                    continue
                cut = bisect_left(target.track.frames, source.release - target.offset)
                if len(target.track.frames) - cut < CLIP_FPS:
                    continue
                gap = target.offset + target.track.frames[cut] - source.release
                if not 0 <= gap <= 20 * CLIP_FPS:
                    continue
                support = route_support(source, target, direction, direction * shift)
                if support < 0.40:
                    continue
                candidates.append((source, target, cut, gap, support, direction))
                needed[id(source.track), False] = source
                needed[id(target.track), True] = target
    descriptors = recent_descriptors(needed, observations, data, videos)
    proposals, targets = defaultdict(list), defaultdict(list)
    for source, target, cut, gap, support, direction in candidates:
        appearance = appearance_support(source, target, descriptors)
        score = 0.65 * appearance + 0.35 * support
        if appearance >= MIN_VISUAL_SIMILARITY and score >= 0.58:
            edge = (score, source, target, cut, gap, direction)
            proposals[source.track.track_id].append(edge)
            targets[target.track.track_id].append(edge)

    def best(options):
        ordered = sorted(options, key=lambda edge: edge[0], reverse=True)
        return ordered[0] if len(ordered) == 1 or ordered[0][0] - ordered[1][0] >= MATCH_MARGIN else None

    chosen = []
    for options in proposals.values():
        edge = best(options)
        if edge is not None and best(targets[edge[2].track.track_id]) is edge:
            chosen.append(edge)

    count, used = 0, set()
    next_id = max(chains, default=-1) + 1
    for _, source, target, cut, gap, direction in sorted(chosen, key=lambda edge: edge[0], reverse=True):
        source_id, target_id = source.track.track_id, target.track.track_id
        if source_id in used or target_id in used:
            continue
        if cut:
            prefix, suffix = split_tracklet(target.track, cut, next_id)
            next_id += 1
            local = observations[target.camera]
            local[local.index(target.track)] = suffix
            local.append(prefix)
            suffix.track_id = source_id
        for _, _, track in chains[target_id]:
            track.track_id = source_id
        movement = "eastbound" if direction > 0 else "westbound"
        handoffs.setdefault(source_id, []).append({
            "from": source.camera, "to": target.camera, "gap_seconds": gap / CLIP_FPS,
            "earlier_destination_frames": cut, "route": "Pamäť vzhľadu a času",
        })
        handoffs[source_id].extend(handoffs.pop(target_id, ()))
        combined = links.setdefault(source_id, {})
        combined.update(links.pop(target_id, {}))
        combined.update({source.camera: movement, target.camera: movement})
        used.update((source_id, target_id))
        count += 1
    return {
        "cameras": list(CAMERA_PAIR),
        "links_added": count,
        "calibration_seconds": CALIBRATION_SECONDS,
        "projection_samples": samples,
        "projection_shift_m": shift.round(2).tolist(),
    }
