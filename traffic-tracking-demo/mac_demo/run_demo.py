"""Run the vehicle_mtmc pipeline on prepared CityFlow clips."""

import argparse
import json
import os
import shutil
import sys
import time
import warnings
from fractions import Fraction
from pathlib import Path

os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("YOLOv5_AUTOINSTALL", "false")
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
if ffmpeg := shutil.which("ffmpeg"):
    os.environ.setdefault("IMAGEIO_FFMPEG_EXE", ffmpeg)
warnings.filterwarnings("ignore", message=r"`torch\.cuda\.amp\.autocast", category=FutureWarning)

import torch

from prepare import (
    CAMERAS, CLIP_FPS, S05_CAMERA_GROUPS, SCENE_CAMERAS,
    add_clip_arguments, clip_directory, read_camera_offsets, read_clip, run_name_for_scene,
)

BASE = Path(__file__).resolve().parent
REPO = BASE.parent / "vehicle_mtmc"
sys.path.insert(0, str(REPO))

from config.defaults import get_cfg_defaults
from mtmc.cameras import CameraLayout
from mtmc.run_express_mtmc import run_express_mtmc
from tools import log


def write_layout(path, cameras=CAMERAS):
    ids = [SCENE_CAMERAS.index(cam) for cam in cameras]
    layout = CameraLayout(REPO / "config" / "cityflow" / "s02_camera_layout.txt")
    if cameras == SCENE_CAMERAS:
        offsets = read_camera_offsets()
        layout.offset = [float(offsets[cam]) for cam in cameras]
        layout.scales = [1.0] * len(cameras)
    vector = lambda items: " ".join(str(items[i]) for i in ids)
    matrix = lambda items: "\n".join(vector(items[i]) for i in ids)
    path.write_text(
        f"# CityFlow S02: {' '.join(cameras)}\n"
        f"fps\n{' '.join([str(CLIP_FPS)] * len(cameras))}\n\n"
        f"offset\n{vector(layout.offset)}\n\n"
        f"scales\n{vector(layout.scales)}\n\n"
        f"compatibility\n{matrix(layout.compatibility)}\n\n"
        f"dtmin\n{matrix(layout.dtmin)}\n\n"
        f"dtmax\n{matrix(layout.dtmax)}\n"
    )


def write_clip_layout(path, scene, clip):
    cameras = clip["cameras"]
    offsets = [float(Fraction(clip["offsets"][camera])) for camera in cameras]
    if scene == "S01":
        # Use the existing S01 topology and matching window with CityFlowV2 timestamps.
        layout = CameraLayout(REPO / "config" / "cityflow" / "s01_camera_layout.txt")
        compatibility = layout.compatibility
        dtmin, dtmax = layout.dtmin, layout.dtmax
    else:
        # c025/c026 and c027/c028 each share a junction. Allow for red lights
        # between the two University Avenue junctions.
        junction_index = {cam: index for index, group in enumerate(S05_CAMERA_GROUPS) for cam in group}
        compatibility = [[int(a != b) for b in cameras] for a in cameras]
        dtmin = [[-7 if a != b else 0 for b in cameras] for a in cameras]
        dtmax = [
            [0 if a == b else 20 if junction_index[a] == junction_index[b] else 80 for b in cameras]
            for a in cameras
        ]
    sections = (
        ("fps", [[CLIP_FPS] * len(cameras)]),
        ("offset", [offsets]),
        ("scales", [[1] * len(cameras)]),
        ("compatibility", compatibility),
        ("dtmin", dtmin),
        ("dtmax", dtmax),
    )
    body = [f"# CityFlow {scene}: {' '.join(cameras)}"]
    for name, rows in sections:
        body.extend((name, *(" ".join(map(str, row)) for row in rows), ""))
    path.write_text("\n".join(body))


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--threads", type=int, default=5)
    args.add_argument("--cpu", action="store_true", help="disable Apple GPU acceleration for ReID")
    args.add_argument("--all-cameras", action="store_true", help="track all four clips together")
    args.add_argument("--smoke", action="store_true", help="only use the first 100 frames per clip")
    args.add_argument("--continuity", action="store_true", help="recover weak detections and compare multiple views")
    add_clip_arguments(args)
    opts = args.parse_args()
    clip = None
    data = clip_directory(opts.scene, opts.start, opts.frames)
    if opts.scene == "S02":
        cameras = SCENE_CAMERAS if opts.all_cameras else CAMERAS
        output_name = "smoke" if opts.smoke else "run"
        if opts.all_cameras:
            output_name += "_four"
        if opts.continuity:
            output_name += "_continuity"
    else:
        if not (data / "clip.json").is_file():
            args.error(f"Prepare the {opts.scene} clips first")
        clip = read_clip(opts.scene, opts.start, opts.frames)
        cameras = clip["cameras"]
        opts.continuity = True
        output_name = run_name_for_scene(opts.scene, opts.start, opts.frames)
        if opts.smoke:
            output_name = "smoke_" + output_name.removeprefix("run_")
    missing = [cam for cam in cameras if not (data / f"{cam}.mp4").is_file()]
    if missing:
        args.error(f"Prepare the missing clips first: {', '.join(missing)}")
    torch.set_num_threads(opts.threads)
    torch.set_num_interop_threads(1)
    torch.manual_seed(0)
    os.chdir(REPO)
    out = BASE / output_name
    out.mkdir(parents=True, exist_ok=True)
    log.log_init(str(out / "tracker.log"), "INFO", True)
    layout = out / "camera_layout.txt"
    if clip:
        write_clip_layout(layout, opts.scene, clip)
    else:
        write_layout(layout, cameras)

    cfg = get_cfg_defaults()
    cfg.OUTPUT_DIR = str(out)
    cfg.FONT = str(REPO / "assets" / "Hack-Regular.ttf")
    cfg.DEBUG_RUN = opts.smoke
    cfg.SYSTEM.GPU_IDS = []
    models = BASE / "models"
    cfg.MOT.REID_MODEL_OPTS = str(models / "resnet50_mixstyle" / "opts.yaml")
    cfg.MOT.REID_MODEL_CKPT = str(models / "resnet50_mixstyle" / "net_19.pth")
    cfg.MOT.REID_BATCHSIZE = 16
    cfg.MOT.REID_MPS = not opts.cpu and torch.backends.mps.is_available()
    cfg.MOT.DETECTOR = str(models / "yolov5s-v6.1.pt")
    cfg.MOT.TRACKER = "bytetrack_iou"
    cfg.MOT.RECOVER_TRACKS = opts.continuity
    cfg.MOT.TRACKED_CLASSES = [2, 5, 7]
    cfg.MOT.MIN_FRAMES = 5
    cfg.MOT.SHOW = False
    cfg.MTMC.CAMERA_LAYOUT = str(layout)
    cfg.MTMC.MIN_SIM = 0.5
    cfg.MTMC.USE_APPEARANCE_GALLERY = opts.continuity
    cfg.EXPRESS.CAMERAS = [
        {
            "video": str(data / f"{cam}.mp4"),
            "detection_mask": str(data / f"{cam}_roi.jpg" if clip else REPO / "assets" / "cityflow" / f"{cam}_mask.jpg"),
        }
        for cam in cameras
    ]
    # Scoring is a separate step: no ground-truth files are used during inference.
    cfg.freeze()
    start = time.perf_counter()
    with torch.no_grad():
        tracks = run_express_mtmc(cfg)
    elapsed = time.perf_counter() - start
    if not tracks:
        raise RuntimeError("The tracker did not return trajectories; check tracker.log.")
    (out / "runtime.json").write_text(json.dumps({
        "detection_and_tracking_device": "CPU",
        "reid_device": "MPS" if cfg.MOT.REID_MPS else "CPU",
        "threads": opts.threads,
        "seconds_inference_and_clustering": round(elapsed, 2),
        "cameras": cameras,
        "continuity": opts.continuity,
        "multi_camera_ids": sum(len(track.tracks) > 1 for track in tracks),
        "all_camera_ids": sum(len(track.tracks) == len(cameras) for track in tracks),
    }, indent=2) + "\n")
    print(f"Done in {elapsed:.1f}s. Results: {out}", flush=True)


if __name__ == "__main__":
    main()
