"""Estimate the arms used by a vehicle at the S05 intersections."""

from dataclasses import dataclass

import numpy as np

from prepare import CLIP_FPS
from university_route import DATA_S05, ground_positions, road_endpoints
from mot.projection_3d import Projector


OUTPUT_SUFFIX = "_movements"
CORRIDOR = ("c028", "c027", "c026", "c025")  # University Avenue, west to east
JUNCTION_CAMERA = CORRIDOR[0]
OPPOSITE = {"east": "west", "west": "east", "north": "south", "south": "north"}
# Local coordinates in meters from the University Avenue map. The Grandview
# carriageways spread around the intersection, so their arms have some width.
JUNCTION = np.array([-304.5, -49.0])
BEARINGS = np.array([[1, 0.164], [-1, -0.164], [-0.16, 1], [0.16, -1]], dtype=float)
BEARINGS /= np.linalg.norm(BEARINGS, axis=1)[:, None]
ARMS = tuple(OPPOSITE)
STOP_SECONDS = 60


@dataclass(frozen=True)
class Movement:
    entry: str | None
    exit: str | None


def junction_movement(points, frames):
    """Read the entry and exit of a c028 track from its position and heading."""
    time = np.asarray(frames) / CLIP_FPS
    stride = round(0.8 * CLIP_FPS)
    if len(time) <= stride:
        return Movement(None, None)
    valid = np.isfinite(points).all(axis=1) & (np.abs(points[:, 0] - JUNCTION[0]) <= 65)
    valid &= (points[:, 1] >= -155) & (points[:, 1] <= -22)
    with np.errstate(invalid="ignore"):
        delta = points[stride:] - points[:-stride]
        length = np.linalg.norm(delta, axis=1)
    usable = valid[:-stride] & valid[stride:] & (length >= 1.25) & (time[stride:] - time[:-stride] <= 1.6)

    def arm(edge, window, entry):
        at_edge = valid[edge]
        movement = delta[window & usable]
        if at_edge.sum() < 2 or len(movement) < 3:
            return None
        scores = movement @ BEARINGS.T / np.linalg.norm(movement, axis=1)[:, None]
        votes = np.bincount(scores.argmax(axis=1)[scores.max(axis=1) >= 0.84], minlength=len(ARMS))
        heading = int(votes.argmax())
        if votes[heading] < max(3, 0.75 * len(movement)):
            return None
        name = OPPOSITE[ARMS[heading]] if entry else ARMS[heading]
        axis = BEARINGS[ARMS.index(name)]
        position = np.median(points[edge][at_edge], axis=0) - JUNCTION
        distance = position @ axis
        lateral = np.linalg.norm(position - distance * axis)
        # c028 can see the north approach only close to the center. Require
        # alignment and some reach past the center before resolving that arm.
        reach = {"east": 9, "west": 4, "north": 2, "south": 12}[name]
        return name if distance >= reach and lateral <= 15 else None

    return Movement(
        arm(slice(0, 3), time[stride:] <= time[0] + 5, True),
        arm(slice(-3, None), time[:-stride] >= time[-1] - 5, False),
    )


def stationary(track):
    """Recognize a long, observed stop, with tolerance for detector jitter."""
    frames = np.asarray(track.frames)
    if not len(frames):
        return False
    sections = np.split(frames, np.flatnonzero(np.diff(frames) > 2 * CLIP_FPS) + 1)
    if not any(part[-1] - part[0] >= STOP_SECONDS * CLIP_FPS for part in sections):
        return False
    boxes = np.asarray(track.bboxes, dtype=float)
    poses = np.column_stack((boxes[:, :2] + boxes[:, 2:] / 2, boxes[:, 2:]))
    seconds = frames // CLIP_FPS
    indices, values = [], []
    for second in np.unique(seconds):
        sample = poses[seconds == second]
        if len(sample) >= 3:
            indices.append(second)
            values.append(np.median(sample, axis=0))
    if len(indices) <= STOP_SECONDS:
        return False
    reference = np.median(values, axis=0)
    scale = np.maximum(reference[[2, 3, 2, 3]], 1)
    deviation = np.max(np.abs(values - reference) / scale, axis=1)
    distant = np.asarray(indices)[deviation > 0.20]
    # A pair of consecutive deviations may be a vehicle starting to move.
    # Keep that track, including short departures after a long stop.
    return np.quantile(deviation, 0.9) <= 0.16 and not np.any(np.diff(distant) <= 2)


def classify_tracks(tracks, cameras, data=DATA_S05):
    movements, parked = {}, {}
    for cam, local in zip(cameras, tracks):
        projector = Projector(data / f"{cam}_calibration.txt")
        for track in local:
            if stationary(track):
                parked[id(track)] = cam
            if cam == JUNCTION_CAMERA:
                movement = junction_movement(ground_positions(projector, track.bboxes), track.frames)
            else:
                entry, exit = road_endpoints(projector, track.frames, track.bboxes, CLIP_FPS, east_limit=320)
                movement = Movement(
                    None if entry is None else "west" if entry.direction > 0 else "east",
                    None if exit is None else "east" if exit.direction > 0 else "west",
                )
            movements[id(track)] = movement
    return movements, parked


def movement_filter(movements, cameras):
    def allowed(source, target):
        eastbound = CORRIDOR.index(cameras[target.cam]) > CORRIDOR.index(cameras[source.cam])
        required_exit = "east" if eastbound else "west"
        required_entry = OPPOSITE[required_exit]
        return (movements[id(source)].exit in (None, required_exit)
                and movements[id(target)].entry in (None, required_entry))

    return allowed
