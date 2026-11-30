"""Prepare synchronized clips from CityFlowV2 scenes."""

import argparse
import csv
import json
import math
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

from dataset import extract_member, open_dataset

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
CAMERAS = ("c006", "c009")
SCENE_CAMERAS = ("c006", "c007", "c008", "c009")
SOURCE_FPS = 10
STRIDE = 2
CLIP_FPS = SOURCE_FPS // STRIDE
SECONDS = 120
FRAMES = SECONDS * CLIP_FPS
ADDITIONAL_SCENES = {"S01": "train", "S05": "validation"}
S01_CAMERAS = tuple(f"c{number:03}" for number in range(1, 6))
S05_CAMERA_GROUPS = (("c025", "c026"), ("c027", "c028"))
S05_CAMERAS = tuple(cam for group in S05_CAMERA_GROUPS for cam in group)
S05_UNIVERSITY_CAMERAS = ("c027", "c026")  # west to east
S05_TRACKING_SUFFIX = "_tracking"
S05_PAIR_MEMORY_SUFFIX = "_pair_memory"


def clip_key(scene, start=0, frames=FRAMES):
    if start < 0 or frames <= 0 or ((start or frames != FRAMES) and scene != "S05"):
        raise ValueError("Custom clip starts and durations are supported only for S05")
    if frames != FRAMES:
        return f"{scene}_{start}_{frames}f"
    return f"{scene}_{start}" if start else scene


def clip_directory(scene, start=0, frames=FRAMES):
    key = clip_key(scene, start, frames)
    if scene == "S02":
        return DATA
    return DATA / key


def read_clip(scene, start=0, frames=FRAMES):
    clip = json.loads((clip_directory(scene, start, frames) / "clip.json").read_text())
    clip.setdefault("frames", FRAMES)
    return clip


def run_name_for_scene(scene, start=0, frames=FRAMES):
    return f"run_{clip_key(scene, start, frames).lower()}_continuity"


def duration_frames(seconds):
    try:
        frames = Fraction(seconds) * CLIP_FPS
    except (ValueError, ZeroDivisionError):
        frames = 0
    if frames <= 0 or frames != int(frames):
        raise argparse.ArgumentTypeError(f"Duration must be a positive multiple of {1 / CLIP_FPS:g} seconds")
    return int(frames)


def add_clip_arguments(parser):
    parser.add_argument("--scene", choices=("S02", *ADDITIONAL_SCENES), default="S02")
    parser.add_argument("--start", type=int, default=0, help="S05 start time in source seconds")
    parser.add_argument("--duration", type=duration_frames, dest="frames", default=FRAMES,
                        help="S05 duration in seconds (default: 120)")


def read_camera_offsets(data=DATA, scene="S02"):
    """Return the dataset's camera offsets in seconds, without rounding."""
    timestamps = data / "metadata" / "cam_timestamp" / f"{scene}.txt"
    return {camera: Fraction(seconds) for camera, seconds in map(str.split, timestamps.read_text().splitlines())}


def sample_annotations(rows, first_frame=0, frames=FRAMES):
    for row in rows:
        source_index = int(row[0]) - 1 - first_frame  # original first frame is numbered 1
        if 0 <= source_index < frames * STRIDE and source_index % STRIDE == 0:
            yield [1 + source_index // STRIDE, *row[1:]]


def prepare_scene_metadata(data=DATA, scene="S02", local_archive=None):
    scheme = "S0345" if scene == "S05" else scene
    names = ("ReadMe.txt", f"cam_timestamp/{scene}.txt", f"cam_loc/{scheme}.png")
    missing = [name for name in names if not (data / "metadata" / name).is_file()]
    if not missing:
        return
    with open_dataset(local_archive) as (remote, archive):
        for name in missing:
            target = data / "metadata" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            extract_member(remote, archive, name, target)


def prepare(cam, force, data=DATA, scene="S02", first_frame=0, metadata_data=None, frames=FRAMES, source=None,
            local_archive=None):
    video = data / f"{cam}.mp4"
    labels = data / f"{cam}_gt.txt"
    calibration = data / f"{cam}_calibration.txt"
    roi = data / f"{cam}_roi.jpg"
    required = (video, calibration, roi) if scene != "S02" else (video, calibration)
    if not force and labels.is_file() and all(path.is_file() and path.stat().st_size for path in required):
        print(f"{cam}: existing clip and annotations", flush=True)
        return
    prefix = f"{ADDITIONAL_SCENES.get(scene, 'validation')}/{scene}/{cam}"
    with tempfile.TemporaryDirectory(dir=data) as tmp:
        tmp = Path(tmp)
        metadata_data = metadata_data or data
        full_gt = metadata_data / "metadata" / prefix / "gt" / "gt.txt"
        full_calib = metadata_data / "metadata" / prefix / "calibration.txt"
        members = [("gt/gt.txt", full_gt), ("calibration.txt", full_calib)]
        if scene != "S02":
            cached_roi = metadata_data / roi.name
            if cached_roi != roi and cached_roi.is_file():
                roi.write_bytes(cached_roi.read_bytes())
            members.append(("roi.jpg", roi))
        missing = [(name, path) for name, path in members if not path.is_file()]
        if missing or source is None:
            with open_dataset(local_archive) as (remote, archive):
                for name, path in missing:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    extract_member(remote, archive, f"{prefix}/{name}", path)
                if source is None:
                    print(f"{cam}: extracting its source video", flush=True)
                    source = tmp / "vdo.avi"
                    extract_member(remote, archive, f"{prefix}/vdo.avi", source)
        calibration.write_bytes(full_calib.read_bytes())
        with full_gt.open(newline="") as src, labels.open("w", newline="") as dst:
            csv.writer(dst).writerows(sample_annotations(csv.reader(src), first_frame, frames))
        rate = subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=avg_frame_rate", "-of", "csv=p=0", source,
        ], text=True).strip()
        if rate != f"{SOURCE_FPS}/1":
            raise ValueError(f"Expected a {SOURCE_FPS} FPS source, found {rate} for {cam}")
        output = tmp / "clip.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-i", source,
            "-map", "0:v:0", "-an",
            "-vf", f"select=gte(n\\,{first_frame})*not(mod(n-{first_frame}\\,{STRIDE})),setpts=N/({CLIP_FPS}*TB)",
            "-r", str(CLIP_FPS), "-frames:v", str(frames), "-threads", "3",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "17",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", output,
        ], check=True)
        frame_count = subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=nb_frames", "-of", "csv=p=0", output,
        ], text=True).strip()
        if int(frame_count) != frames:
            raise ValueError(f"Expected {frames} frames for {cam}, found {frame_count}")
        output.replace(video)
        print(f"{cam}: {frames} frames at {CLIP_FPS} FPS ({frames / CLIP_FPS:g} s)", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all-cameras", action="store_true", help="prepare all four S02 cameras")
    parser.add_argument("--force", action="store_true", help="prepare the clips again")
    add_clip_arguments(parser)
    parser.add_argument("--source-dir", type=Path, help="directory with previously extracted cNNN.avi source videos")
    parser.add_argument("--archive", type=Path, help="local AIC22 Track 1 ZIP archive")
    args = parser.parse_args()
    if args.archive is not None and not args.archive.is_file():
        parser.error(f"Archive not found: {args.archive}")
    scene = args.scene
    data = clip_directory(scene, args.start, args.frames)
    metadata_data = clip_directory(scene)
    data.mkdir(parents=True, exist_ok=True)
    prepare_scene_metadata(metadata_data, scene, args.archive)
    if scene == "S02":
        cameras = SCENE_CAMERAS if args.all_cameras else CAMERAS
        first_frames = dict.fromkeys(cameras, 0)
        force = args.force
    else:
        cameras = S01_CAMERAS if scene == "S01" else S05_CAMERAS
        offsets = read_camera_offsets(metadata_data, scene)
        start = max(offsets[cam] for cam in cameras) + args.start
        first_frames = {cam: math.ceil((start - offsets[cam]) * SOURCE_FPS) for cam in cameras}
        manifest = {
            "cameras": list(cameras),
            "start": str(start),
            "first_frames": first_frames,
            "offsets": {cam: str(offsets[cam] + Fraction(first_frames[cam], SOURCE_FPS) - start) for cam in cameras},
        }
        if args.frames != FRAMES:
            manifest["frames"] = args.frames
        manifest_file = data / "clip.json"
        previous = json.loads(manifest_file.read_text()) if manifest_file.is_file() else None
        existing_base = not args.start and args.frames == FRAMES
        force = args.force or (previous != manifest and (previous is not None or existing_base))
        if force:
            manifest_file.unlink(missing_ok=True)
    sources = {cam: args.source_dir / f"{cam}.avi" if args.source_dir else None for cam in cameras}
    missing_sources = [str(path) for path in sources.values() if path is not None and not path.is_file()]
    if missing_sources:
        parser.error(f"Missing source videos: {', '.join(missing_sources)}")
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [
            pool.submit(prepare, cam, force, data, scene, first_frames[cam], metadata_data, args.frames, sources[cam],
                        args.archive)
            for cam in cameras
        ]
        for result in pending:
            result.result()
    if scene != "S02":
        temporary = manifest_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(manifest, indent=2) + "\n")
        temporary.replace(manifest_file)


if __name__ == "__main__":
    main()
