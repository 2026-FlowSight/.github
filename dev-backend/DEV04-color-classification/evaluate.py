"""Evaluate DEV04 on separate project videos or held-out RoundaboutHD vehicles."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from functools import partial
import hashlib
import json
import math
from pathlib import Path
import platform
from time import perf_counter_ns

import numpy as np

from color_classifier import (
    COLORS, HSVColorClassifier, classify_hsv, hsv_features, new_estimator,
    read_crop, regional_hsv_features,
)


COLOR_ALIASES = {
    "silver": "silver_gray", "gray": "silver_gray",
    "yellow": "yellow_orange", "orange": "yellow_orange", "gold": "yellow_orange",
    "brown": "brown_beige", "beige": "brown_beige",
}
METHODS = ("hsv-fixed", "hsv-adaptive", "hsv-svm")
CALIBRATED_METHOD = "regional-hsv-knn"
MIN_CLEAR_ACCURACY = 0.80
# RoundaboutHD truth: authors' colour per crop and merged vehicle ID, written by build_author_labels.py
AUTHOR_LABELS = Path(__file__).parent / "data" / "roundabout_author_labels.csv"


VIEW_BUCKETS = ((1.2, "front_rear"), (1.6, "diagonal"), (math.inf, "side"))


@dataclass(frozen=True)
class Sample:
    key: str
    source: str
    color: str
    clear: bool
    image: np.ndarray
    vehicle: str = ""
    camera: str = ""
    frame: int = -1
    category: str = ""


def load_author_labels(path: Path = AUTHOR_LABELS) -> dict[str, dict]:
    """crop "<folder>/<file>.jpg" -> authors' color (empty for teal/multi-colour), vehicle and category."""
    with path.open(newline="", encoding="utf-8") as stream:
        return {row["crop"]: row for row in csv.DictReader(stream)}


def crop_position(path: Path) -> tuple[str, int]:
    parts = path.stem.split("_")
    if len(parts) != 3 or not parts[1].startswith("cam") or not parts[2].isdecimal():
        raise ValueError(f"Expected <vehicle>_cam<NN>_<frame>.jpg, got {path.name}")
    return parts[1], int(parts[2])


def pixel_key(sample: Sample):
    return sample.image.shape, hashlib.sha256(sample.image.tobytes()).digest()


def deduplicate_roundabout(samples: list[Sample]) -> list[Sample]:
    unique = {}
    for sample in sorted(samples, key=lambda item: item.key):
        key = pixel_key(sample)
        previous = unique.get(key)
        if previous is not None and (previous.vehicle, previous.color) != (sample.vehicle, sample.color):
            raise ValueError(f"Pixel duplicate disagrees on vehicle ID or color: {sample.key}")
        if previous is None or (sample.clear and not previous.clear):
            unique[key] = sample
    return list(unique.values())


def load_samples(labels: Path, *, need_training: bool, roundabout_cv: bool) -> tuple[list[Sample], list[Sample]]:
    train, test = [], []
    truth = load_author_labels() if need_training or roundabout_cv else {}
    with labels.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            color = COLOR_ALIASES.get(row["color"], row["color"])
            source = row["source"]
            if source == "roundabout" and (need_training or roundabout_cv):
                # Color comes from the RoundaboutHD authors; clear = our AI annotation agrees with them.
                location = (labels.parent / row["path"]).resolve()
                paths = sorted(location.glob("*.jpg"))
                if not paths:
                    raise ValueError(f"No training crops at {location}")
                for path in paths:
                    author = truth.get(f"{location.name}/{path.name}")
                    if author is None:
                        raise ValueError(f"{path.name} missing in {AUTHOR_LABELS.name}; rerun build_author_labels.py")
                    if author["color"]:
                        train.append(Sample(row["key"], source, author["color"], author["color"] == color,
                                            read_crop(path), author["vehicle"], *crop_position(path), author["category"]))
                continue
            if color not in COLORS or row["quality"] == "unusable" or row["vehicle"] == "not_vehicle":
                continue
            clear = row["quality"] == "good" and row["confidence"] == "high" and row["agreement"] == "2/2"
            if not roundabout_cv and source.startswith("video:"):
                path = (labels.parent / row["path"]).resolve()
                test.append(Sample(row["key"], source, color, clear, read_crop(path)))
    if len({sample.key for sample in test}) != len(test):
        raise ValueError("Expected one test crop per vehicle track")
    if roundabout_cv:
        test = train
    if not any(sample.clear for sample in test):
        raise ValueError("Test data must include clear labeled crops")
    return train, test


def ordered_video_tracks(samples: list[Sample]) -> dict[str, list[Sample]]:
    by_source = defaultdict(list)
    for sample in samples:
        prefix, marker, number = sample.key.rpartition("_t")
        if not prefix or not marker or not number.isdecimal():
            raise ValueError(f"Expected a video key ending in _t<number>, got {sample.key!r}")
        by_source[sample.source].append((int(number), sample))

    ordered = {}
    for source, tracks in sorted(by_source.items()):
        tracks.sort(key=lambda item: item[0])
        if len({number for number, _ in tracks}) != len(tracks):
            raise ValueError("Expected distinct numeric track IDs within each video")
        ordered[source] = [sample for _, sample in tracks]
    return ordered


def split_video_tracks(samples: list[Sample]) -> tuple[list[Sample], list[Sample]]:
    """Use 60/10/30 calibration, gap and evaluation by numeric track ID per video."""
    calibration, holdout = [], []
    for tracks in ordered_video_tracks(samples).values():
        calibration.extend(tracks[:len(tracks) * 6 // 10])
        holdout.extend(tracks[len(tracks) * 7 // 10:])
    return calibration, holdout


def fit_classifier(samples: list[Sample], *, regional: bool) -> HSVColorClassifier:
    return HSVColorClassifier(regional=regional).fit(
        (sample.image for sample in samples), [sample.color for sample in samples]
    )


def fit_calibrated_classifier(labels: Path) -> HSVColorClassifier:
    roundabout, video_samples = load_samples(labels, need_training=True, roundabout_cv=False)
    calibration, _ = split_video_tracks(video_samples)
    return fit_classifier(roundabout + calibration, regional=True)


def roundabout_svm_predictions(samples: list[Sample]) -> list[str]:
    from sklearn.model_selection import StratifiedGroupKFold, cross_val_predict

    features = np.stack([hsv_features(sample.image) for sample in samples])
    labels = [sample.color for sample in samples]
    groups = [sample.vehicle for sample in samples]
    folds = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=0)
    return cross_val_predict(new_estimator(), features, labels, groups=groups, cv=folds).tolist()


def wilson_interval(hits: int, total: int) -> list[float] | None:
    if not total:
        return None
    z = 1.959963984540054
    rate = hits / total
    denominator = 1 + z * z / total
    center = (rate + z * z / (2 * total)) / denominator
    radius = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / denominator
    return [center - radius, center + radius]


def count_accuracy(pairs: list[tuple[Sample, str]]) -> dict:
    hits = sum(sample.color == predicted for sample, predicted in pairs)
    return {
        "correct": hits, "total": len(pairs),
        "accuracy": hits / len(pairs) if pairs else None,
        "wilson95": wilson_interval(hits, len(pairs)),
    }


def accuracy_metrics(samples: list[Sample], predictions: list[str]) -> dict:
    if len(samples) != len(predictions):
        raise ValueError("Expected one prediction for each test crop")
    pairs = list(zip(samples, predictions))
    clear = [(sample, predicted) for sample, predicted in pairs if sample.clear]
    return {
        "all": count_accuracy(pairs), "clear": count_accuracy(clear),
        "clear_by_source": {source: count_accuracy([(s, p) for s, p in clear if s.source == source])
                            for source in sorted({s.source for s in samples})},
        "clear_by_color": {color: count_accuracy([(s, p) for s, p in clear if s.color == color])
                           for color in COLORS},
    }


def print_metrics(name: str, metrics: dict, *, detailed: bool = True) -> None:
    clear, all_crops = metrics["clear"], metrics["all"]
    print(f"{name}: clear {clear['correct']}/{clear['total']} ({clear['accuracy'] or 0:.1%}), "
          f"all {all_crops['correct']}/{all_crops['total']} ({all_crops['accuracy'] or 0:.1%})")
    if clear["wilson95"]:
        low, high = clear["wilson95"]
        print(f"  Crop-level Wilson 95% interval {low:.1%} to {high:.1%}")
    if detailed:
        for group in ("clear_by_source", "clear_by_color"):
            for label, score in metrics[group].items():
                print(f"  {label}: {score['correct']}/{score['total']} clear")


def show_accuracy(name: str, samples: list[Sample], predictions: list[str]) -> bool:
    metrics = accuracy_metrics(samples, predictions)
    print_metrics(name, metrics)
    return (metrics["clear"]["accuracy"] or 0) >= MIN_CLEAR_ACCURACY


def sample_keys(samples: list[Sample]) -> list[str]:
    return [f"{sample.source}:{sample.key}" for sample in samples]


def provenance(labels: Path, samples: list[Sample]) -> dict:
    import cv2
    import sklearn

    image_rows = sorted(f"{s.source}:{s.key}:{s.color}:{s.clear}:{s.image.shape}:"
                        f"{hashlib.sha256(s.image.tobytes()).hexdigest()}" for s in samples)
    task_dir = Path(__file__).parent
    return {
        "labels_sha256": hashlib.sha256(labels.read_bytes()).hexdigest(),
        "author_labels_sha256": hashlib.sha256(AUTHOR_LABELS.read_bytes()).hexdigest(),
        "decoded_samples_sha256": hashlib.sha256("\n".join(image_rows).encode()).hexdigest(),
        "code_sha256": {name: hashlib.sha256((task_dir / name).read_bytes()).hexdigest()
                        for name in ("evaluate.py", "color_classifier.py")},
        "versions": {"python": platform.python_version(), "numpy": np.__version__,
                     "opencv": cv2.__version__, "scikit_learn": sklearn.__version__},
        "limitations": [
            "Exploratory analysis of previously inspected project data.",
            "Numeric tracker IDs approximate arrival order and cannot exclude fragmented identities.",
            "Crop-level intervals do not account for shared camera and vehicle dependence.",
            "RoundaboutHD colors are the authors' per-track labels (trucks: cab color); clear means our AI "
            "annotation agrees. Project video labels are AI annotations and some colors have no support.",
        ],
    }


def estimator(algorithm: str):
    from sklearn.linear_model import LogisticRegression
    from sklearn.neighbors import KNeighborsClassifier
    from sklearn.svm import SVC

    constructors = {
        "svm": lambda: SVC(C=10, class_weight="balanced"),
        "knn": lambda: KNeighborsClassifier(n_neighbors=7, weights="distance", algorithm="brute"),
        "logit": lambda: LogisticRegression(C=8, class_weight="balanced", max_iter=500),
    }
    return constructors[algorithm]()


def selection_report(roundabout: list[Sample], videos: list[Sample]) -> dict:
    """Compare candidates exclusively in rolling folds inside the first 60% of tracks."""
    calibration, _ = split_video_tracks(videos)
    folds = []
    for train_fraction, start_fraction, end_fraction in ((0.4, 0.5, 0.75), (0.65, 0.75, 1.0)):
        train, validation = [], []
        for tracks in ordered_video_tracks(calibration).values():
            train.extend(tracks[:int(train_fraction * len(tracks))])
            validation.extend(tracks[int(start_fraction * len(tracks)):int(end_fraction * len(tracks))])
        folds.append((train, validation))

    candidate_results = []
    for adaptive in (False, True):
        validation = [sample for _, held_out in folds for sample in held_out]
        predicted = [classify_hsv(sample.image, adaptive=adaptive) for sample in validation]
        name = "hsv-adaptive" if adaptive else "hsv-fixed"
        metrics = accuracy_metrics(validation, predicted)
        print_metrics(name, metrics, detailed=False)
        candidate_results.append({"name": name, "metrics": metrics})

    all_training = roundabout + calibration
    for feature_name, extract in (("histogram", hsv_features), ("regional", regional_hsv_features)):
        features = {id(sample): extract(sample.image) for sample in all_training}
        for algorithm in ("svm", "knn", "logit"):
            for include_roundabout in (False, True):
                for local_weight in (1, 4):
                    observed, predictions, training_support = [], [], []
                    for local_train, held_out in folds:
                        train = (roundabout if include_roundabout else []) + local_train * local_weight
                        training_support.append(dict(Counter(s.color for s in train)))
                        classifier = estimator(algorithm)
                        classifier.fit(np.stack([features[id(s)] for s in train]), [s.color for s in train])
                        predictions.extend(classifier.predict(np.stack([features[id(s)] for s in held_out])).tolist())
                        observed.extend(held_out)
                    name = f"{feature_name}-{algorithm}-roundabout{int(include_roundabout)}-local{local_weight}"
                    metrics = accuracy_metrics(observed, predictions)
                    print_metrics(name, metrics, detailed=False)
                    candidate_results.append({"name": name, "training_class_support_by_fold": training_support,
                                              "metrics": metrics})
    ranked = sorted(candidate_results, key=lambda r: (r["metrics"]["clear"]["correct"],
                                                     r["metrics"]["all"]["correct"]), reverse=True)
    return {
        "mode": "calibration_only_selection", "frozen_production_method": CALIBRATED_METHOD,
        "calibration_keys": sample_keys(calibration),
        "folds": [{"train_keys": sample_keys(train), "validation_keys": sample_keys(validation)}
                  for train, validation in folds],
        "candidates": ranked,
        "note": "Ranking describes development evidence and does not change the frozen production model.",
    }


def cross_video_report(roundabout: list[Sample], videos: list[Sample], *, leave_one_out: bool) -> dict:
    by_source = ordered_video_tracks(videos)
    folds = []
    if leave_one_out:
        for source, held_out in by_source.items():
            train = [sample for other_source, tracks in by_source.items() if other_source != source for sample in tracks]
            folds.append((source, train, held_out))
    else:
        for fold in range(5):
            train, held_out = [], []
            for tracks in by_source.values():
                start, end = len(tracks) * fold // 5, len(tracks) * (fold + 1) // 5
                gap = math.ceil(len(tracks) * 0.05)
                held_out.extend(tracks[start:end])
                train.extend(tracks[:max(0, start - gap)])
                train.extend(tracks[min(len(tracks), end + gap):])
            folds.append((f"block-{fold + 1}", train, held_out))
    observed, predicted, records = [], [], []
    for name, local_train, held_out in folds:
        classifier = fit_classifier(roundabout + local_train, regional=True)
        predictions = [classifier.classify(s.image) for s in held_out]
        metrics = accuracy_metrics(held_out, predictions)
        print_metrics(name, metrics)
        records.append({"name": name, "train_keys": sample_keys(local_train),
                        "test_keys": sample_keys(held_out), "metrics": metrics})
        observed.extend(held_out)
        predicted.extend(predictions)
    metrics = accuracy_metrics(observed, predicted)
    print_metrics(CALIBRATED_METHOD, metrics)
    return {"mode": "leave_video_out" if leave_one_out else "blocked_video_cv", "method": CALIBRATED_METHOD,
            "folds": records, "metrics": metrics}


def learning_curve_report(roundabout: list[Sample], videos: list[Sample]) -> dict:
    """Describe fixed-model sensitivity to calibration size on the same observed evaluation slice."""
    calibration, held_out = split_video_tracks(videos)
    curves = []
    for fraction in (0, 0.25, 0.5, 1):
        local_train = []
        for tracks in ordered_video_tracks(calibration).values():
            local_train.extend(tracks[:int(len(tracks) * fraction)])
        classifier = fit_classifier(roundabout + local_train, regional=True)
        predictions = [classifier.classify(s.image) for s in held_out]
        metrics = accuracy_metrics(held_out, predictions)
        print_metrics(f"Calibration {fraction:.0%} ({len(local_train)} tracks)", metrics)
        curves.append({"fraction": fraction, "calibration_tracks": len(local_train),
                       "train_keys": sample_keys(local_train), "metrics": metrics})
    return {
        "mode": "calibration_learning_curve", "method": CALIBRATED_METHOD,
        "test_keys": sample_keys(held_out), "curve": curves,
        "note": "Descriptive sensitivity on previously inspected data, not a minimum calibration guarantee.",
    }


def view_of(sample: Sample) -> str:
    """Crop width/height approximates the viewpoint: narrow = front or rear, wide = side."""
    height, width = sample.image.shape[:2]
    return next(name for limit, name in VIEW_BUCKETS if width / height < limit)


def largest_crop_per_vehicle(samples: list[Sample]) -> list[int]:
    largest = {}
    for index in sorted(range(len(samples)), key=lambda i: samples[i].image.shape[0] * samples[i].image.shape[1]):
        largest[samples[index].vehicle] = index
    return sorted(largest.values())


def ranked_metrics(samples: list[Sample], rankings: list, *, detailed: bool = False) -> dict:
    """Top-1 accuracy, and top-2: the true color is the main or the second color."""
    top1 = [(sample, ranking[0][0]) for sample, ranking in zip(samples, rankings)]
    top2 = [(sample, sample.color if sample.color in (ranking[0][0], ranking[1][0]) else ranking[0][0])
            for sample, ranking in zip(samples, rankings)]
    metrics = {
        "top1": count_accuracy(top1), "top2": count_accuracy(top2),
        "clear_top1": count_accuracy([pair for pair in top1 if pair[0].clear]),
        "clear_top2": count_accuracy([pair for pair in top2 if pair[0].clear]),
    }
    if detailed:
        metrics["top1_by_color"] = {color: count_accuracy([pair for pair in top1 if pair[0].color == color])
                                    for color in COLORS}
    return metrics


def grouped_metrics(samples: list[Sample], rankings: list, group) -> dict:
    names = [group(sample) for sample in samples]
    return {name: ranked_metrics([s for s, n in zip(samples, names) if n == name],
                                 [r for r, n in zip(rankings, names) if n == name])
            for name in sorted(set(names))}


def vehicle_vote(samples: list[Sample], rankings: list) -> tuple[list[Sample], list]:
    """One decision per vehicle: sum each color's vote share over all its crops and cameras."""
    score, position, crops = defaultdict(Counter), defaultdict(Counter), Counter()
    for sample, ranking in zip(samples, rankings):
        crops[sample.vehicle] += 1
        for rank, (color, value) in enumerate(ranking):
            score[sample.vehicle][color] += value
            position[sample.vehicle][color] += rank
    representatives = [samples[index] for index in largest_crop_per_vehicle(samples)]
    votes = [[(color, score[s.vehicle][color] / crops[s.vehicle])
              for color in sorted(COLORS, key=lambda c: (-score[s.vehicle][c], position[s.vehicle][c]))]
             for s in representatives]
    return representatives, votes


def confidence_table(samples: list[Sample], rankings: list) -> dict:
    """Accuracy per band of the main color's vote share (color_conf)."""
    table = {}
    for name, low, high in (("below_0.5", 0, 0.5), ("0.5_to_0.8", 0.5, 0.8), ("0.8_and_more", 0.8, math.inf)):
        chosen = [index for index, ranking in enumerate(rankings) if low <= ranking[0][1] < high]
        table[name] = ranked_metrics([samples[i] for i in chosen], [rankings[i] for i in chosen])
    return table


def vehicle_cv_report(samples: list[Sample]) -> dict:
    """RoundaboutHD without identity leakage: whole vehicles are held out, all their cameras together."""
    from sklearn.model_selection import StratifiedGroupKFold

    unique = deduplicate_roundabout(samples)
    colors_of = defaultdict(set)
    for sample in unique:
        colors_of[sample.vehicle].add(sample.color)
    conflicts = sorted((vehicle for vehicle, colors in colors_of.items() if len(colors) > 1), key=int)
    data = [sample for sample in unique if sample.vehicle not in conflicts]
    features = np.stack([regional_hsv_features(sample.image) for sample in data])
    labels = [sample.color for sample in data]
    vehicles = [sample.vehicle for sample in data]

    def one_per_vehicle(train):
        return [train[i] for i in largest_crop_per_vehicle([data[j] for j in train])]

    def cross_rank(groups, *, select_train=list, unseen_camera=False):
        rankings = [None] * len(data)
        folds = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=0)
        for train, test in folds.split(features, labels, groups):
            parts = [(train, test)]
            if unseen_camera:  # train only on the other cameras, so this viewpoint is new to the model
                parts = [([i for i in train if data[i].camera != camera], [i for i in test if data[i].camera == camera])
                         for camera in sorted({data[i].camera for i in test})]
            for train_part, test_part in parts:
                train_part = select_train(train_part)
                model = HSVColorClassifier(regional=True).fit_features(features[train_part], [labels[i] for i in train_part])
                for index, ranking in zip(test_part, model.rank_features(features[test_part])):
                    rankings[index] = ranking
        return rankings

    one = largest_crop_per_vehicle(data)
    results = {}
    for recipe, rankings in (("all_crops", cross_rank(vehicles)),
                             ("one_crop_per_vehicle", cross_rank(vehicles, select_train=one_per_vehicle))):
        voters, votes = vehicle_vote(data, rankings)
        results[recipe] = {
            "every_crop": ranked_metrics(data, rankings, detailed=True),
            "one_crop_per_vehicle": ranked_metrics([data[i] for i in one], [rankings[i] for i in one]),
            "vehicle_vote_all_cameras": ranked_metrics(voters, votes, detailed=True),
            "by_camera": grouped_metrics(data, rankings, lambda s: s.camera),
            "by_view": grouped_metrics(data, rankings, view_of),
            "by_category": grouped_metrics(data, rankings, lambda s: s.category),
            "confidence": confidence_table(data, rankings),
        }
    unseen = cross_rank(vehicles, unseen_camera=True)
    leaky = cross_rank([sample.key for sample in data])
    report = {
        "mode": "vehicle_cv", "method": CALIBRATED_METHOD,
        "truth": "RoundaboutHD authors' Vehicle_statistic.xlsx color of the crop's SCT track, mapped to 8 classes; "
                 "teal and multi-colour excluded; clear = our AI annotation agrees",
        "split": "StratifiedGroupKFold(5, shuffle, seed 0) by vehicle: ReID number merged by Multi_CAM global ID, "
                 "so R_train_X, R_test_X and all cameras of one car stay together",
        "views": "crop width/height below 1.2 front_rear, 1.2 to 1.6 diagonal, 1.6 and more side",
        "data": {
            "crops_loaded": len(samples), "pixel_duplicates_removed": len(samples) - len(unique),
            "conflicting_color_vehicles_excluded": conflicts,
            "crops": len(data), "vehicles": len(set(vehicles)),
            "crops_by_camera": dict(sorted(Counter(s.camera for s in data).items())),
            "crops_by_view": dict(Counter(view_of(s) for s in data)),
            "vehicles_by_color": dict(Counter(s.color for s in (data[i] for i in one))),
        },
        "leak_check_every_crop": {
            "grouped_by_key_old_leaky": ranked_metrics(data, leaky),
            "grouped_by_vehicle_fixed": results["all_crops"]["every_crop"],
        },
        "results": results,
        "unseen_camera": {
            "every_crop": ranked_metrics(data, unseen),
            "by_camera": grouped_metrics(data, unseen, lambda s: s.camera),
            "by_view": grouped_metrics(data, unseen, view_of),
        },
    }

    def show(name, metrics):
        top1, top2 = metrics["top1"], metrics["top2"]
        print(f"{name}: top1 {top1['accuracy']:.1%}, top2 {top2['accuracy']:.1%} (n={top1['total']})")

    print(f"Vehicles {len(set(vehicles))}, crops {len(data)}, excluded conflicting vehicles {len(conflicts)}")
    show("old split by key (leaky), every crop", report["leak_check_every_crop"]["grouped_by_key_old_leaky"])
    for recipe, result in results.items():
        for name in ("every_crop", "one_crop_per_vehicle", "vehicle_vote_all_cameras"):
            show(f"train {recipe} -> {name}", result[name])
        for group in ("by_camera", "by_view"):
            for name, metrics in result[group].items():
                show(f"  {name}", metrics)
    show("unseen camera, every crop", report["unseen_camera"]["every_crop"])
    for name, metrics in report["unseen_camera"]["by_camera"].items():
        show(f"  unseen {name}", metrics)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path, help="R&D 05 labels.csv, with crops resolved relative to it")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--roundabout-cv", action="store_true", help="evaluate held-out vehicle identities within RoundaboutHD")
    scope.add_argument("--vehicle-cv", action="store_true",
                       help="RoundaboutHD regional kNN by whole vehicles: per crop, per vehicle, per camera/view, top-2")
    scope.add_argument("--calibrated-video", action="store_true", help="reserve the later tracks in each calibrated video for testing")
    scope.add_argument("--select", action="store_true", help="compare candidates using calibration-only rolling validation")
    scope.add_argument("--blocked-video-cv", action="store_true", help="five contiguous test blocks with 5%% track gaps")
    scope.add_argument("--leave-video-out", action="store_true", help="test the frozen regional classifier on each unseen video")
    scope.add_argument("--learning-curve", action="store_true", help="describe 0/25/50/100%% calibration size sensitivity")
    parser.add_argument("--methods", nargs="+", choices=(*METHODS, CALIBRATED_METHOD))
    parser.add_argument("--require", choices=(*METHODS, CALIBRATED_METHOD), help="exit 1 unless this method reaches 80%% clear accuracy")
    parser.add_argument("--output", type=Path, help="write JSON metrics, exact evaluation keys and input/code hashes")
    args = parser.parse_args()
    if args.select and (args.require or args.methods):
        parser.error("--select compares the registered development candidates without --methods or --require")
    if args.vehicle_cv and (args.require or args.methods):
        parser.error("--vehicle-cv evaluates the regional kNN without --methods or --require")
    cross_video = args.blocked_video_cv or args.leave_video_out or args.learning_curve
    if args.learning_curve and args.require:
        parser.error("--learning-curve is descriptive and does not support --require")
    if cross_video and args.methods not in (None, [CALIBRATED_METHOD]):
        parser.error("cross-video modes evaluate the frozen regional-hsv-knn method")
    args.methods = args.methods or ([CALIBRATED_METHOD] if cross_video else list(METHODS))
    if args.require and args.require not in args.methods:
        parser.error("--require must name a method enabled by --methods")
    if CALIBRATED_METHOD in args.methods and not (args.calibrated_video or cross_video):
        parser.error(f"{CALIBRATED_METHOD} requires a video calibration or cross-validation scope")

    needs_training = "hsv-svm" in args.methods or CALIBRATED_METHOD in args.methods or args.select
    roundabout_only = args.roundabout_cv or args.vehicle_cv
    train, test = load_samples(args.labels, need_training=needs_training, roundabout_cv=roundabout_only)
    if args.roundabout_cv:
        train = test = deduplicate_roundabout(train)
    report = {"provenance": provenance(args.labels, train if roundabout_only else train + test)}
    report["roundabout_identity_keys"] = sorted(set(sample_keys(train)))
    if args.vehicle_cv:
        report.update(vehicle_cv_report(train))
        save_report(args.output, report)
        return 0
    if args.select:
        report.update(selection_report(train, test))
        save_report(args.output, report)
        return 0
    if cross_video:
        if args.learning_curve:
            report.update(learning_curve_report(train, test))
        else:
            report.update(cross_video_report(train, test, leave_one_out=args.leave_video_out))
        save_report(args.output, report)
        return int(bool(args.require) and (report["metrics"]["clear"]["accuracy"] or 0) < MIN_CLEAR_ACCURACY)

    if args.calibrated_video:
        all_video = test
        calibration, test = split_video_tracks(test)
        train.extend(calibration)
        report["calibration_keys"] = sample_keys(calibration)
        selected_keys = set(sample_keys(calibration + test))
        report["gap_keys"] = [key for key in sample_keys(all_video) if key not in selected_keys]
        train_pixels = {hashlib.sha256(s.image.tobytes()).hexdigest() for s in train}
        report["pixel_identical_test_vs_train"] = sum(hashlib.sha256(s.image.tobytes()).hexdigest() in train_pixels for s in test)
        print(f"Scope: same-video calibration; {len(calibration)} calibration and {len(test)} holdout tracks")
    else:
        print("Scope:", "RoundaboutHD identity-grouped CV" if args.roundabout_cv else "independent project videos")
    if not any(sample.clear for sample in test):
        parser.error("the selected scope has no clear test crops")
    print("Clear label support:", dict(Counter(sample.color for sample in test if sample.clear)))
    report["mode"] = "calibrated_video" if args.calibrated_video else "roundabout_cv" if args.roundabout_cv else "independent_video"
    report["test_keys"] = sample_keys(test)
    report["results"] = {}
    passed = {}
    for name in args.methods:
        if name == "hsv-svm" and args.roundabout_cv:
            predictions = roundabout_svm_predictions(test)
            milliseconds = []
        else:
            if name in ("hsv-svm", CALIBRATED_METHOD):
                classifier = fit_classifier(train, regional=name == CALIBRATED_METHOD)
                classify = classifier.classify
            else:
                classify = partial(classify_hsv, adaptive=name == "hsv-adaptive")
            predictions, milliseconds = [], []
            for sample in test:
                started = perf_counter_ns()
                predictions.append(classify(sample.image))
                milliseconds.append((perf_counter_ns() - started) / 1_000_000)
        metrics = accuracy_metrics(test, predictions)
        print_metrics(name, metrics)
        passed[name] = (metrics["clear"]["accuracy"] or 0) >= MIN_CLEAR_ACCURACY
        if milliseconds:
            p50, p95 = np.percentile(milliseconds, [50, 95])
            metrics["cpu_ms"] = {"p50": float(p50), "p95": float(p95)}
            print(f"  CPU per crop p50/p95: {p50:.3f}/{p95:.3f} ms")
        report["results"][name] = metrics
    save_report(args.output, report)
    return int(args.require is not None and not passed[args.require])


def save_report(output: Path | None, report: dict) -> None:
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
