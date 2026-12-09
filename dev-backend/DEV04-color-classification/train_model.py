"""Train and save the frozen regional HSV model for calibrated project sources."""

import argparse
import hashlib
from pathlib import Path

from color_classifier import HSVColorClassifier
from evaluate import AUTHOR_LABELS, fit_classifier, load_samples, split_video_tracks


# data/videos/RoundaboutHD/kamera*_hd_1min.mp4 = first 900 frames (15 fps); crop names use the same frame numbers
DEMO_FRAMES = 900


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path, help="local R&D labels.csv")
    parser.add_argument("output", type=Path, help="output NPZ model for local inference")
    parser.add_argument("--demo-safe", action="store_true",
                        help="RoundaboutHD only, without the vehicles that appear in the 1-minute demo clips")
    args = parser.parse_args()
    roundabout, videos = load_samples(args.labels, need_training=True, roundabout_cv=args.demo_safe)
    extra = {}
    if args.demo_safe:
        demo = {sample.vehicle for sample in roundabout if sample.frame < DEMO_FRAMES}
        held_out = [sample for sample in roundabout if sample.vehicle in demo]
        roundabout = [sample for sample in roundabout if sample.vehicle not in demo]
        calibration = []
        scope = f"RoundaboutHD only; {len(demo)} vehicles seen before frame {DEMO_FRAMES} (demo clips) excluded"
    else:
        calibration, _ = split_video_tracks(videos)
        scope = "RoundaboutHD plus first 60 percent of track IDs per calibrated video"
    training = roundabout + calibration
    model = fit_classifier(training, regional=True)
    if args.demo_safe:
        hits = sum(model.classify(sample.image) == sample.color for sample in held_out)
        extra = {"demo_vehicles_excluded": sorted(demo, key=int),
                 "demo_vehicle_crops_correct": f"{hits}/{len(held_out)}"}
        print(f"Demo-clip vehicles, never seen in training: {hits}/{len(held_out)} crops correct")
    membership = "\n".join(sorted(f"{sample.source}:{sample.key}" for sample in calibration))
    model.save(args.output, metadata={
        "labels_sha256": hashlib.sha256(args.labels.read_bytes()).hexdigest(),
        "author_labels_sha256": hashlib.sha256(AUTHOR_LABELS.read_bytes()).hexdigest(),
        "roundabout_color_truth": "dataset authors (Vehicle_statistic.xlsx), trucks by cab color",
        "calibration_membership_sha256": hashlib.sha256(membership.encode()).hexdigest(),
        "calibration_tracks": len(calibration),
        "roundabout_crops": len(roundabout),
        "scope": scope,
        **extra,
        "calibration_input_sources": sorted({sample.source for sample in calibration}),
        "split_version": "track-id-60-10-30-v1",
        "dataset_attribution": {
            "name": "RoundaboutHD",
            "doi": "10.15125/BATH-01574",
            "declared_license": "MIT",
            "source": "https://researchdata.bath.ac.uk/1574/",
        },
    })
    restored = HSVColorClassifier.load(args.output)
    probe = training[0].image
    if restored.classify(probe) != model.classify(probe):
        raise RuntimeError("Model round-trip prediction differs")
    print(f"Saved {args.output.name}: {len(training)} training rows, {len(calibration)} calibration tracks")


if __name__ == "__main__":
    main()
