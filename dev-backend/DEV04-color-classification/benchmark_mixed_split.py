"""Compare two training data recipes for the frozen regional HSV + 7-NN."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from sklearn.model_selection import StratifiedGroupKFold

from color_classifier import COLORS, regional_hsv_features
from evaluate import (
    accuracy_metrics, deduplicate_roundabout, estimator, load_samples, ordered_video_tracks, pixel_key, provenance,
)


SEED = 0
VIDEO_BLOCK_TRACKS = 10
PARTITIONS = ("train", "validation", "test")
RECIPES = ("roundabout", "roundabout_plus_video")
DATASETS = ("roundabout", "project_videos")


def split_groups(samples, groups):
    """Use three group folds for training and one each for validation and test."""
    colors = [sample.color for sample in samples]
    splitter = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    fold_assignment = np.full(len(samples), -1, dtype=int)
    for fold, (_, held) in enumerate(splitter.split(np.zeros(len(samples)), colors, groups)):
        fold_assignment[held] = fold
    if np.any(fold_assignment < 0):
        raise RuntimeError("Group split did not assign every sample")
    return {
        "train": np.flatnonzero(fold_assignment >= 2),
        "validation": np.flatnonzero(fold_assignment == 1),
        "test": np.flatnonzero(fold_assignment == 0),
    }


def summarize(samples):
    return {
        "n": len(samples),
        "clear": sum(sample.clear for sample in samples),
        "by_color": dict(Counter(sample.color for sample in samples)),
        "clear_by_color": dict(Counter(sample.color for sample in samples if sample.clear)),
        "by_camera_source": dict(Counter(sample.source for sample in samples)),
    }


def benchmark(labels):
    started = perf_counter()
    original_roundabout, videos = load_samples(labels, need_training=True, roundabout_cv=False)
    roundabout = deduplicate_roundabout(original_roundabout)
    video_samples = []
    video_groups = []
    for source, tracks in ordered_video_tracks(videos).items():
        video_samples.extend(tracks)
        video_groups.extend(f"{source}:block:{index // VIDEO_BLOCK_TRACKS}" for index in range(len(tracks)))
    samples = {"roundabout": roundabout, "project_videos": video_samples}
    groups = {"roundabout": [sample.vehicle for sample in roundabout], "project_videos": video_groups}
    splits = {dataset: split_groups(samples[dataset], groups[dataset]) for dataset in DATASETS}

    group_owner = {}
    pixel_owner = {}
    split_report = {}
    for dataset in DATASETS:
        split_report[dataset] = {}
        for partition, indices in splits[dataset].items():
            part = [samples[dataset][index] for index in indices]
            part_groups = sorted({groups[dataset][index] for index in indices})
            for group in part_groups:
                if group_owner.setdefault((dataset, group), partition) != partition:
                    raise RuntimeError(f"Group crosses partitions: {dataset}/{group}")
            for sample in part:
                if pixel_owner.setdefault(pixel_key(sample), partition) != partition:
                    raise RuntimeError(f"Pixel-identical crops cross partitions: {sample.key}")
            split_report[dataset][partition] = {
                **summarize(part),
                "group_count": len(part_groups),
                "groups": part_groups,
                "sample_keys": sorted({sample.key for sample in part}),
            }

    features = {
        dataset: np.stack([regional_hsv_features(sample.image) for sample in samples[dataset]])
        for dataset in DATASETS
    }
    colors = {dataset: np.asarray([sample.color for sample in samples[dataset]]) for dataset in DATASETS}
    models = {}
    for recipe in RECIPES:
        inputs = ("roundabout",) if recipe == "roundabout" else DATASETS
        x = np.concatenate([features[dataset][splits[dataset]["train"]] for dataset in inputs])
        y = np.concatenate([colors[dataset][splits[dataset]["train"]] for dataset in inputs])
        if set(y) != set(COLORS):
            raise RuntimeError(f"Training recipe omits a color category: {recipe}")
        models[recipe] = estimator("knn").fit(x, y)

    def evaluate(partition):
        results = {}
        for recipe, model in models.items():
            results[recipe] = {}
            for dataset in DATASETS:
                indices = splits[dataset][partition]
                part = [samples[dataset][index] for index in indices]
                predictions = model.predict(features[dataset][indices]).tolist()
                results[recipe][dataset] = accuracy_metrics(part, predictions)
        return results

    validation = evaluate("validation")
    selected = max(RECIPES, key=lambda recipe: validation[recipe]["project_videos"]["all"]["correct"])
    test = evaluate("test")
    return {
        "mode": "mixed_grouped_train_validation_test",
        "model": "regional-hsv-knn",
        "split": {
            "target_percentages": [60, 20, 20],
            "folds": {"train": [2, 3, 4], "validation": [1], "test": [0]},
            "seed": SEED,
            "stratified_by": "color within each dataset",
            "roundabout_group": "vehicle from data/roundabout_author_labels.csv (ReID number merged by Multi_CAM global ID)",
            "roundabout_truth": "dataset authors' color (Vehicle_statistic.xlsx), trucks by cab color",
            "project_video_group": f"{VIDEO_BLOCK_TRACKS} consecutive track IDs by order within each video",
            "group_and_exact_pixel_checks": "pass",
        },
        "input_counts": {
            "roundabout_original": len(original_roundabout),
            "roundabout_exact_duplicates_removed": len(original_roundabout) - len(roundabout),
            "project_video_crops": len(video_samples),
        },
        "partitions": split_report,
        "recipes": {
            "roundabout": ["roundabout/train"],
            "roundabout_plus_video": ["roundabout/train", "project_videos/train"],
        },
        "selection": {
            "criterion": "highest accuracy on all project video validation crops, ties prefer RoundaboutHD only",
            "selected_recipe": selected,
        },
        "validation": validation,
        "test": test,
        "provenance": {
            **provenance(labels, original_roundabout + video_samples),
            "benchmark_script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        },
        "elapsed_seconds": round(perf_counter() - started, 2),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = benchmark(args.labels)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print("Split counts:", {
        source: {part: entry["n"] for part, entry in partitions.items()}
        for source, partitions in report["partitions"].items()
    })
    print("Validation selected:", report["selection"]["selected_recipe"])
    for part in ("validation", "test"):
        for recipe, results in report[part].items():
            for source, metrics in results.items():
                print(part, recipe, source, {
                    name: f"{metrics[name]['correct']}/{metrics[name]['total']}"
                    for name in ("all", "clear")
                })
    print(f"Benchmark: {report['elapsed_seconds']} s")


if __name__ == "__main__":
    main()
