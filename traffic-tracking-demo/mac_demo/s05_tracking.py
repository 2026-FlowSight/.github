"""Reconnect local tracks and suppress repeatedly observed stationary vehicles."""

from bisect import bisect_left
from collections import defaultdict
from copy import copy
from dataclasses import dataclass
from fractions import Fraction
from math import ceil
from types import SimpleNamespace

import cv2
import numpy as np

from prepare import CLIP_FPS, FRAMES
from prepare import S05_TRACKING_SUFFIX as OUTPUT_SUFFIX
from university_route import ground_positions
from s05_movements import CORRIDOR, JUNCTION_CAMERA, movement_filter, stationary
from mot.appearance import sample_gallery, track_similarity
from mot.tracklet_processing import join_tracklets
from tools.metrics import iou


MAX_LOCAL_GAP = 3 * CLIP_FPS
MAX_IMAGE_FOLLOW = 3 * CLIP_FPS
PAIR_IMAGE_FOLLOW = 4 * CLIP_FPS


@dataclass
class VideoFrames:
    gray: np.ndarray
    scale: np.ndarray
    roi: np.ndarray

    @classmethod
    def load(cls, camera, data, frames=FRAMES):
        capture = cv2.VideoCapture(str(data / f"{camera}.mp4"))
        try:
            for index in range(frames):
                ok, image = capture.read()
                if not ok:
                    raise ValueError(f"Incomplete video for {camera}: {index} frames")
                if index == 0:
                    height, width = image.shape[:2]
                    small_width = min(width, 800)
                    small_height = round(height * small_width / width)
                    gray = np.empty((frames, small_height, small_width), dtype=np.uint8)
                frame = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                cv2.resize(frame, (small_width, small_height), dst=gray[index], interpolation=cv2.INTER_AREA)
        finally:
            capture.release()
        mask_path = data / f"{camera}_roi.jpg"
        roi = cv2.imread(str(mask_path), cv2.IMREAD_GRAYSCALE)
        if roi is None:
            raise ValueError(f"Missing detection area for {camera}: {mask_path}")
        roi = cv2.resize(roi, (small_width, small_height), interpolation=cv2.INTER_NEAREST) > 127
        return cls(gray, np.array([small_width / width, small_height / height] * 2), roi)


def box_poses(boxes):
    return np.column_stack((boxes[:, :2] + boxes[:, 2:] / 2, boxes[:, 2:]))


def pose_distance(poses, reference):
    size = np.maximum(np.tile(reference[2:], 2), 1)
    return np.abs(poses - reference) / size


def image_matches(crops, reference):
    """Compare a vehicle-sized patch at a fixed screen location."""
    difference = np.mean(np.abs(crops - reference), axis=-1)
    centered = crops - crops.mean(axis=-1, keepdims=True)
    template = reference - reference.mean()
    energy = np.linalg.norm(centered, axis=-1) * np.linalg.norm(template)
    brightness = np.abs(crops.mean(axis=-1) - reference.mean())
    similarity = (centered @ template) / np.maximum(energy, 1)
    return (similarity >= 0.80) & (difference <= 18) & (brightness <= 15)


@dataclass
class ParkingAnchor:
    pose: np.ndarray
    rows: slice
    columns: slice
    template: np.ndarray

    def matches(self, video, frames):
        crops = video.gray[frames, self.rows, self.columns].reshape(len(frames), -1).astype(np.float32)
        return image_matches(crops, self.template)


def parking_anchors(tracks, video):
    """Find parked vehicles from repeated visible appearance, regardless of track IDs."""
    height, width = video.gray.shape[1:]
    sampled = video.gray[::CLIP_FPS]
    min_sample_count = 18
    anchors = []
    for track in tracks:
        poses = box_poses(np.asarray(track.bboxes) * video.scale)
        frames = np.asarray(track.frames)
        for candidate in range(0, len(frames), CLIP_FPS):
            neighbors = np.flatnonzero(np.abs(frames - frames[candidate]) <= CLIP_FPS)
            if len(neighbors) < 4:
                continue
            nearby = poses[neighbors]
            center = np.median(nearby, axis=0)
            spread = np.quantile(pose_distance(nearby, center), 0.75, axis=0)
            if max(spread[:2]) > 0.16 or max(spread[2:]) > 0.30:
                continue
            reference_index = neighbors[np.argmin(pose_distance(nearby, center).sum(axis=1))]
            frame = int(frames[reference_index])
            if any(
                max(pose_distance(center, anchor.pose)[:2]) <= 0.14
                and anchor.matches(video, [frame])[0]
                for anchor in anchors
            ):
                continue
            cx, cy, w, h = center
            rows = slice(max(0, round(cy - 0.28 * h)), min(height, round(cy + 0.28 * h)))
            columns = slice(max(0, round(cx - 0.32 * w)), min(width, round(cx + 0.32 * w)))
            if rows.stop - rows.start < 7 or columns.stop - columns.start < 9:
                continue
            template = video.gray[frame, rows, columns].ravel().astype(np.float32)
            if template.std() < 7:
                continue
            crops = sampled[:, rows, columns].reshape(len(sampled), -1).astype(np.float32)
            visible = np.flatnonzero(image_matches(crops, template))
            if len(visible) >= min_sample_count and visible[-1] - visible[0] >= 60:
                anchors.append(ParkingAnchor(center, rows, columns, template))
    return anchors


def keep_observations(track, indices):
    """Keep the feature samples belonging to the retained observations."""
    if len(indices) == len(track.frames):
        return track
    result = copy(track)
    for name in ("frames", "bboxes", "conf", "zones", "features"):
        values = getattr(track, name)
        if len(values) == len(track.frames):
            setattr(result, name, [values[index] for index in indices])
    result.static_attributes = {
        key: [values[index] for index in indices] if isinstance(values, list) else values
        for key, values in track.static_attributes.items()
    }
    result.dynamic_attributes = {
        key: [values[index] for index in indices] for key, values in track.dynamic_attributes.items()
    }
    gallery = getattr(track, "appearance_gallery", None)
    if gallery is not None:
        original = SimpleNamespace(conf=track.conf, features=np.arange(len(track.frames)))
        samples = sample_gallery(original, limit=len(gallery))
        if samples is not None and len(samples) == len(gallery):
            retained = np.isin(samples, indices)
            result.appearance_gallery = gallery[retained] if retained.any() else None
            if retained.any():
                mean = gallery[retained].mean(axis=0)
                result._mean_feature = mean / max(np.linalg.norm(mean), 1e-6)
    return result


def moving_sections(poses, frames, indices):
    """Discard isolated boxes left when an occluder briefly changes a parked crop."""
    sections = np.split(indices, np.flatnonzero(np.diff(frames[indices]) > CLIP_FPS) + 1)
    moving = []
    for section in sections:
        if len(section) < CLIP_FPS:
            continue
        xy = poses[section, :2] / np.maximum(np.median(poses[section, 2:], axis=0), 1)
        start = np.median(xy[:3], axis=0)
        end = np.median(xy[-3:], axis=0)
        displacement = np.linalg.norm(end - start)
        path_length = np.linalg.norm(np.diff(xy[::2], axis=0), axis=1).sum()
        if displacement >= max(0.30, 0.35 * path_length):
            moving.extend(section)
    return moving


def remove_parked(tracks, video):
    anchors = parking_anchors(tracks, video)
    active = []
    removed, trimmed = 0, 0
    for track in tracks:
        if stationary(track):
            removed += 1
            continue
        poses = box_poses(np.asarray(track.bboxes) * video.scale)
        frames = np.asarray(track.frames)
        parked = np.zeros(len(frames), dtype=bool)
        for anchor in anchors:
            distance = pose_distance(poses, anchor.pose)
            nearby = np.flatnonzero((distance[:, :2].max(axis=1) <= 0.29) & (distance[:, 2:].max(axis=1) <= 0.55))
            if len(nearby):
                parked[nearby] |= anchor.matches(video, frames[nearby])
        # A few corrupt boxes left around a parked car cannot establish a moving track.
        if parked.any():
            remaining = moving_sections(poses, frames, np.flatnonzero(~parked))
            if len(remaining) < CLIP_FPS:
                removed += 1
                continue
            trimmed += len(frames) - len(remaining)
            track = keep_observations(track, remaining)
        active.append(track)
    return active, removed, trimmed


def edge_motion(points, frames, start):
    indices = slice(0, 6) if start else slice(-6, None)
    coordinates = points[indices]
    times = np.asarray(frames[indices], dtype=float) / CLIP_FPS
    delta = np.diff(coordinates, axis=0) / np.diff(times)[:, None]
    return np.median(delta, axis=0)


def reconnect_tracks(tracks, projector, *, video=None):
    """Join a uniquely supported continuation in the same camera."""
    ordered = sorted(tracks, key=lambda track: track.frames[0])
    locations = {id(track): ground_positions(projector, track.bboxes) for track in ordered}
    successors, predecessors = {}, {}
    verified = turn_connections(ordered, video) if video is not None else {}
    for index, first in enumerate(ordered):
        first_points = locations[id(first)]
        if len(first_points) < 3:
            continue
        departure = edge_motion(first_points, first.frames, start=False)
        for second in ordered[index + 1:]:
            gap_frames = second.frames[0] - first.frames[-1]
            if gap_frames > MAX_LOCAL_GAP:
                break
            if gap_frames <= 0 or len(second.frames) < 3:
                continue
            visual = verified.get((id(first), id(second)))
            if visual is not None:
                successors.setdefault(id(first), []).append((visual, second))
                predecessors.setdefault(id(second), []).append((visual, first))
                continue
            gap = gap_frames / CLIP_FPS
            second_points = locations[id(second)]
            arrival = edge_motion(second_points, second.frames, start=True)
            delta = second_points[0] - first_points[-1]
            if not all(np.isfinite(values).all() for values in (departure, arrival, delta)):
                continue
            error = max(np.linalg.norm(delta - departure * gap), np.linalg.norm(delta - arrival * gap))
            if error > 3.5 + 2.0 * gap or max(np.linalg.norm(departure), np.linalg.norm(arrival)) < 1.0:
                continue
            if np.dot(departure, arrival) < -2.0:
                continue
            relative = pose_distance(box_poses(np.asarray(second.bboxes[:1])), box_poses(np.asarray(first.bboxes[-1:]))[0])[0]
            if relative[:2].max() > 0.35 + gap or relative[2:].max() > 0.45 + 0.5 * gap:
                continue
            similarity = track_similarity(first, second)
            if similarity < 0.68:
                continue
            score = similarity - 0.10 * error / (3.5 + 2.0 * gap) - 0.03 * gap
            successors.setdefault(id(first), []).append((score, second))
            predecessors.setdefault(id(second), []).append((score, first))

    def choice(options):
        ordered_options = sorted(options, key=lambda pair: pair[0], reverse=True)
        if len(options) == 1 or ordered_options[0][0] - ordered_options[1][0] >= 0.045:
            return ordered_options[0][1]
        return None

    chain = {}
    for origin, options in successors.items():
        target = choice(options)
        if target is not None and (source := choice(predecessors[id(target)])) is not None and id(source) == origin:
            chain[origin] = target
    consumed = {id(track) for track in chain.values()}
    result = []
    for first in ordered:
        if id(first) in consumed:
            continue
        result.append(first)
        current = first
        while id(current) in chain:
            current = chain[id(current)]
            counts = len(first.frames), len(current.frames)
            mean = first.mean_feature * counts[0] + current.mean_feature * counts[1]
            samples = [track.appearance_gallery for track in (first, current) if getattr(track, "appearance_gallery", None) is not None]
            if samples:
                gallery = np.concatenate(samples)
                first.appearance_gallery = gallery[np.linspace(0, len(gallery) - 1, min(len(gallery), 12), dtype=int)]
            first._mean_feature = mean / max(np.linalg.norm(mean), 1e-6)
            join_tracklets(first, current)
            first.conf.extend(current.conf)
    return result, len(consumed)


def supported_handoffs(movements, tracks, cameras, offsets, projectors):
    """Require a visible exit at Grandview and a plausible travel time elsewhere."""
    compatible = movement_filter(movements, cameras)
    positions = {}
    by_frame = {}
    for camera, local in zip(cameras, tracks):
        for track in local:
            coordinates = ground_positions(projectors[camera], track.bboxes)
            positions[id(track)] = coordinates
            by_frame[id(track)] = dict(zip(track.frames, coordinates))

    def order(source, target):
        return CORRIDOR.index(cameras[target.cam]) - CORRIDOR.index(cameras[source.cam])

    def overlap_supported(source, target):
        """Keep the shared ID on the source during a corroborated overlap."""
        step = order(source, target)
        if abs(step) != 1 or not compatible(source, target):
            return False
        origin, destination = cameras[source.cam], cameras[target.cam]
        shift = round((offsets[origin] - offsets[destination]) * CLIP_FPS)
        first = by_frame[id(source)]
        second = by_frame[id(target)]
        common = [(point, second[frame + shift]) for frame, point in first.items() if frame + shift in second]
        if len(common) < CLIP_FPS:
            return False
        observed = np.asarray(common)
        observed = observed[np.isfinite(observed).all(axis=(1, 2))]
        if len(observed) < CLIP_FPS:
            return False
        start = np.median(observed[:3], axis=0)
        end = np.median(observed[-3:], axis=0)
        if not np.all((end[:, 0] - start[:, 0]) * step >= 3):
            return False
        delta = observed[:, 1] - observed[:, 0]
        distance = np.linalg.norm(delta, axis=1)
        lateral = np.abs(delta[:, 1] - 0.164 * delta[:, 0])
        return (np.median(distance) <= 18 and np.median(distance[-3:]) <= 12
                and np.median(lateral) <= 7 and track_similarity(source, target) >= 0.68)

    def allowed(source, target):
        if not compatible(source, target):
            return False
        origin, destination = cameras[source.cam], cameras[target.cam]
        if origin == JUNCTION_CAMERA and movements[id(source)].exit != "east":
            return False
        release = offsets[origin] + Fraction(source.frames[-1] + 1, CLIP_FPS)
        first_frame = ceil((release - offsets[destination]) * CLIP_FPS)
        start = bisect_left(target.frames, first_frame)
        if start >= len(target.frames):
            return False
        departure = np.median(positions[id(source)][-3:], axis=0)
        arrival = np.median(positions[id(target)][start:start + 3], axis=0)
        travel_time = float(offsets[destination] + Fraction(target.frames[start], CLIP_FPS) - release)
        if not (np.isfinite(departure).all() and np.isfinite(arrival).all()):
            return True
        if np.any(np.abs([departure, arrival]) > [550, 200]):
            return True
        forward = 1 if order(source, target) > 0 else -1
        distance = forward * (arrival[0] - departure[0])
        # Projection and crop errors can shift an observation by a few meters.
        return -35 <= distance <= 35 + 32 * max(0, travel_time)

    return allowed, overlap_supported


def usable_box(box, video, occupied, *, require_roi=True):
    x, y, w, h = box
    height, width = video.roi.shape
    cx, cy = int(x + w / 2), int(y + h / 2)
    if w <= 0 or h <= 0 or not (0 <= cx < width and 0 <= cy < height):
        return False
    if require_roi and not video.roi[cy, cx]:
        return False
    visible_width = min(width, x + w) - max(0, x)
    visible_height = min(height, y + h) - max(0, y)
    return (visible_width * visible_height >= 0.60 * w * h
            and all(iou(box, other) < 0.45 for other in occupied))


def vehicle_features(gray, box):
    x, y, w, h = box
    height, width = gray.shape
    left, right = max(0, int(x + 0.13 * w)), min(width, int(x + 0.87 * w))
    top, bottom = max(0, int(y + 0.12 * h)), min(height, int(y + 0.84 * h))
    if right - left < 8 or bottom - top < 8:
        return None
    patch = gray[top:bottom, left:right]
    points = cv2.goodFeaturesToTrack(patch, maxCorners=24, qualityLevel=0.015, minDistance=3)
    if points is not None:
        points += np.asarray([left, top], dtype=np.float32)
    return points


def turning_motion(original, updated, box):
    """Estimate translation and scale when the vehicle changes its view."""
    transform, inliers = cv2.estimateAffinePartial2D(
        original, updated, method=cv2.RANSAC, ransacReprojThreshold=2.5, maxIters=80,
    )
    if transform is None:
        return None
    coherent = inliers.ravel().astype(bool)
    if coherent.sum() < max(4, ceil(0.45 * len(original))):
        return None
    span = np.ptp(original[coherent], axis=0)
    if np.any(span < 0.10 * box[2:]):
        return None
    center = box[:2] + box[2:] / 2
    shift = transform[:, :2] @ center + transform[:, 2] - center
    scale = np.linalg.norm(transform[0, :2])
    if not 0.68 <= scale <= 1.38:
        return None
    # A few pixels of noise on a distant car can look like a large scale change.
    scale_weight = min(1.0, span.min() / 24)
    scale = 1 + scale_weight * (np.clip(scale, 0.76, 1.22) - 1)
    return shift, scale, coherent


def translation_motion(original, updated):
    shift = np.median(updated - original, axis=0)
    coherent = np.linalg.norm(updated - original - shift, axis=1) <= 1.9
    if coherent.sum() < 4:
        return None
    before = original[coherent]
    after = updated[coherent]
    radii_before = np.linalg.norm(before - np.median(before, axis=0), axis=1)
    radii_after = np.linalg.norm(after - np.median(after, axis=0), axis=1)
    scale = np.median(radii_after) / max(1.0, np.median(radii_before))
    return shift, np.clip(scale, 0.92, 1.10), coherent


def follow_visible_vehicle(track, video, occupied, limit, *, backwards=False, allow_turns=False):
    """Follow the vehicle texture out from a detected track edge."""
    if len(track.frames) < 4:
        return []
    step = -1 if backwards else 1
    index = 0 if backwards else -1
    edge = track.frames[index]
    max_frames = PAIR_IMAGE_FOLLOW if allow_turns else MAX_IMAGE_FOLLOW
    stop = max(limit - 1, edge - max_frames - 1) if backwards else min(limit, edge + max_frames + 1)
    boxes = np.asarray(track.bboxes) * video.scale
    box = boxes[index].copy()
    velocity = step * edge_motion(box_poses(boxes)[:, :2], track.frames, start=backwards) / CLIP_FPS
    if np.linalg.norm(velocity) < 0.50:
        return []
    points = vehicle_features(video.gray[edge], box)
    flow = {"winSize": (21, 21), "maxLevel": 3} if allow_turns else {"winSize": (15, 15), "maxLevel": 2}
    turn_tolerance = 1.45 if allow_turns else 1.0
    estimates = []
    for frame in range(edge + step, stop, step):
        if points is None or len(points) < 4:
            break
        previous, current = video.gray[frame - step], video.gray[frame]
        next_points, forward, _ = cv2.calcOpticalFlowPyrLK(previous, current, points, None, **flow)
        if next_points is None or not forward.any():
            break
        back, backward, _ = cv2.calcOpticalFlowPyrLK(current, previous, next_points, None, **flow)
        if back is None:
            break
        consistent = forward.ravel().astype(bool) & backward.ravel().astype(bool)
        consistent &= np.linalg.norm(points[:, 0] - back[:, 0], axis=1) <= 1.2
        if consistent.sum() < 4:
            break
        original = points[consistent, 0]
        updated = next_points[consistent, 0]
        motion = turning_motion(original, updated, box) if allow_turns else None
        if motion is None:
            motion = translation_motion(original, updated)
        if motion is None:
            break
        shift, scale, coherent = motion
        speed = np.linalg.norm(velocity)
        tolerance = max(1.9, 1.25 * speed, 0.09 * min(box[2:]))
        if np.linalg.norm(shift) < 0.28 or np.linalg.norm(shift - velocity) > tolerance * turn_tolerance:
            break
        if np.dot(shift, velocity) < -0.4:
            break
        size = box[2:] * scale
        point = box[:2] + (box[2:] - size) / 2 + shift
        box = np.concatenate((point, size))
        if not usable_box(box, video, occupied.get(frame, ()), require_roi=not allow_turns):
            break
        estimates.append((frame, (box / video.scale).round(1).tolist()))
        points = next_points[consistent][coherent]
        if allow_turns and len(points) < 6:
            refreshed = vehicle_features(current, box)
            if refreshed is not None and len(refreshed) > len(points):
                points = refreshed
        velocity = 0.5 * velocity + 0.5 * shift
    return estimates


def continue_motion(track, followed, video, occupied, limit):
    """Keep a moving box through a short break in visual support."""
    recent = [(f, box) for f, box in zip(track.frames[-4:], track.bboxes[-4:])]
    recent = (recent + followed)[-4:]
    frames, boxes = zip(*recent)
    if len(frames) < 3 or frames[-1] == frames[0]:
        return []
    boxes = np.asarray(boxes, dtype=float) * video.scale
    velocity = edge_motion(box_poses(boxes)[:, :2], list(frames), start=False) / CLIP_FPS
    if not np.isfinite(velocity).all() or np.linalg.norm(velocity) < 0.5:
        return []
    position = boxes[-1].copy()
    estimates = []
    for frame in range(frames[-1] + 1, min(limit, frames[-1] + 4)):
        position[:2] += velocity
        if not usable_box(position, video, occupied.get(frame, ())):
            break
        estimates.append((frame, (position / video.scale).round(1).tolist()))
    return estimates


def occupied_boxes(tracks, video):
    by_frame = defaultdict(list)
    for track in tracks:
        for frame, box in zip(track.frames, np.asarray(track.bboxes) * video.scale):
            by_frame[frame].append(box)
    return by_frame


def turn_connections(tracks, video):
    """Reconnect a short gap when visible texture reaches a new track's boxes."""
    starts = defaultdict(list)
    observations = defaultdict(dict)
    for track in tracks:
        if len(track.frames) >= 3:
            starts[track.frames[0]].append(track)
        for frame, box in zip(track.frames, np.asarray(track.bboxes)):
            observations[frame][id(track)] = box

    connections = {}
    for source in tracks:
        edge = source.frames[-1]
        candidates = [target for frame in range(edge + 1, edge + CLIP_FPS + 1) for target in starts[frame]]
        if not candidates:
            continue
        limit = min(len(video.gray), max(target.frames[1] for target in candidates) + 1)
        followed = dict(follow_visible_vehicle(source, video, {}, limit, allow_turns=True))
        for target in candidates:
            evidence = []
            for frame, box in zip(target.frames[:2], target.bboxes[:2]):
                if frame not in followed:
                    break
                expected = followed[frame]
                overlap = iou(expected, box)
                rival = max((iou(expected, other_box) for other, other_box in observations[frame].items()
                             if other != id(target)), default=0)
                evidence.append(overlap if overlap >= rival + 0.20 else 0.0)
            if not evidence or evidence[0] < 0.65:
                continue
            appearance = track_similarity(source, target)
            if len(evidence) == 2:
                # A continuous image path can corroborate two views with weaker descriptor similarity.
                minimum_appearance = 0.35 if min(evidence) >= 0.65 else 0.50
                if evidence[1] < 0.55 or appearance < minimum_appearance:
                    continue
            elif evidence[0] < 0.75 or appearance < 0.50:
                continue
            # Put direct image evidence ahead of extrapolation on the map.
            connections[id(source), id(target)] = 1.0 + 0.35 * np.mean(evidence) + 0.15 * appearance
    return connections


def tracking_estimates(tracks, videos, cameras, offsets, smooth_cameras=()):
    """Fill bounded gaps and follow still-visible vehicles without changing the score."""
    observed_by_id = defaultdict(list)
    occupied_by_camera = {}
    for camera, local in zip(cameras, tracks):
        occupied_by_camera[camera] = occupied_boxes(local, videos[camera])
        for track in local:
            start = offsets[camera] + Fraction(track.frames[0], CLIP_FPS)
            end = offsets[camera] + Fraction(track.frames[-1] + 1, CLIP_FPS)
            observed_by_id[track.track_id].append((start, end, camera, track))
    leading = {}
    first_by_id = defaultdict(list)
    for identity, observations in observed_by_id.items():
        for start, _, camera, track in observations:
            head = []
            if camera in smooth_cameras:
                previous = max((end for _, end, other, _ in observations if other != camera and end <= start),
                               default=offsets[camera])
                lower = max(0, ceil((previous - offsets[camera]) * CLIP_FPS))
                head = follow_visible_vehicle(track, videos[camera], occupied_by_camera[camera], lower,
                                              backwards=True, allow_turns=True)[::-1]
                leading[id(track)] = head
            visible_start = offsets[camera] + Fraction(head[0][0], CLIP_FPS) if head else start
            first_by_id[identity].append((visible_start, camera))
    estimates = defaultdict(dict)
    for camera, local in zip(cameras, tracks):
        video = videos[camera]
        occupied = occupied_by_camera[camera]
        for track in local:
            recovered = list(leading.get(id(track), ()))
            for frame, next_frame, box, next_box in zip(track.frames, track.frames[1:], track.bboxes, track.bboxes[1:]):
                distance = next_frame - frame
                if not 1 < distance <= MAX_LOCAL_GAP:
                    continue
                start, end = np.asarray([box, next_box]) * video.scale
                relative = pose_distance(box_poses(end[None]), box_poses(start[None])[0])[0]
                if relative[:2].max() > 0.6 + distance / CLIP_FPS or relative[2:].max() > 1.0:
                    continue
                for idx in range(1, distance):
                    offset = frame + idx
                    candidate = start + (end - start) * (idx / distance)
                    if usable_box(candidate, video, occupied.get(offset, ())):
                        recovered.append((offset, (candidate / video.scale).round(1).tolist()))
            release = offsets[camera] + Fraction(track.frames[-1] + 1, CLIP_FPS)
            later = [start for start, other in first_by_id[track.track_id] if other != camera and start >= release]
            limit = len(video.gray)
            if later:
                limit = min(limit, int((min(later) - offsets[camera]) * CLIP_FPS))
            if camera in smooth_cameras:
                followed = follow_visible_vehicle(track, video, occupied, limit, allow_turns=True)
                recovered += followed
                recovered += continue_motion(track, followed, video, occupied,
                                             min(limit, track.frames[-1] + 1 + PAIR_IMAGE_FOLLOW))
            else:
                recovered += follow_visible_vehicle(track, video, occupied, limit)
            if recovered:
                estimates[track.track_id][camera] = [[frame, *box] for frame, box in recovered]
    return estimates
