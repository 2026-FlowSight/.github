"""Check cross-camera links against CityFlow labels after inference."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import motmetrics as mm
import numpy as np

from prepare import (
    CAMERAS, CLIP_FPS, DATA, FRAMES, S05_CAMERA_GROUPS, SCENE_CAMERAS,
    S05_UNIVERSITY_CAMERAS, add_clip_arguments, clip_directory, read_clip, run_name_for_scene,
)

OUT = Path(__file__).resolve().parent / "run"
MIN_IOU = 0.5
MIN_VOTES = 3


def read_rows(path, frames=FRAMES):
    by_frame = defaultdict(list)
    by_track = defaultdict(dict)
    with path.open(newline="") as file:
        for row in csv.reader(file):
            frame, vehicle, *box = map(int, row[:6])
            if not 1 <= frame <= frames:
                raise ValueError(f"Frame {frame} is outside the processed clip: {path}")
            if frame in by_track[vehicle]:
                raise ValueError(f"Duplicate frame {frame} and vehicle {vehicle}: {path}")
            by_frame[frame].append((vehicle, box))
            by_track[vehicle][frame] = box
    return by_frame, by_track


def dominant_id(votes):
    """Require at least three supporting frames and a majority of spatial matches."""
    if votes:
        vehicle, count = votes.most_common(1)[0]
        if count >= MIN_VOTES and 2 * count > votes.total():
            return vehicle, count, votes.total()
    return None, 0, votes.total()


def link_status(labels):
    if len({label for label in labels if label is not None}) > 1:
        return "wrong"
    return "unverified" if None in labels else "correct"


def handoff_sequence(value):
    return [value] if isinstance(value, dict) else (value or [])


def main(results_dir=OUT, cameras=CAMERAS, data=DATA, junctions=(), camera_pair=(), frames=FRAMES):
    acc = mm.MOTAccumulator(auto_id=True)
    ann_acc = mm.MOTAccumulator(auto_id=True)
    gt_by_cam, pred_by_cam, identified_by_cam = {}, {}, {}
    for index, cam in enumerate(cameras):
        gt, gt_by_cam[cam] = read_rows(data / f"{cam}_gt.txt", frames)
        pred, pred_by_cam[cam] = read_rows(results_dir / f"{index}_{cam}" / "mtmc.txt", frames)
        support = defaultdict(Counter)
        for frame in range(1, frames + 1):
            actual, estimated = gt[frame], pred[frame]
            g_ids = [vehicle for vehicle, _ in actual]
            p_ids = [vehicle for vehicle, _ in estimated]
            dist = np.empty((len(actual), len(estimated)))
            if actual and estimated:
                dist = mm.distances.iou_matrix(
                    [box for _, box in actual], [box for _, box in estimated], max_iou=1 - MIN_IOU
                )
            g_matches, p_matches = mm.lap.linear_sum_assignment(dist)
            for i, j in zip(g_matches, p_matches):
                if np.isfinite(dist[i, j]):
                    support[p_ids[j]][g_ids[i]] += 1
            acc.update(g_ids, p_ids, dist)
            # Diagnostic for incomplete annotations: keep predictions with
            # a spatial match to a label, while retaining all annotated misses.
            cols = sorted(int(j) for i, j in zip(g_matches, p_matches) if np.isfinite(dist[i, j]))
            ann_acc.update(g_ids, [p_ids[j] for j in cols], dist[:, cols])
        identified_by_cam[cam] = {pid: dominant_id(votes) for pid, votes in support.items()}

    gt_camera_counts = Counter(vehicle for tracks in gt_by_cam.values() for vehicle in tracks)
    gt_shared = {vehicle for vehicle, count in gt_camera_counts.items() if count >= 2}
    gt_all = {vehicle for vehicle, count in gt_camera_counts.items() if count == len(cameras)}
    pred_cameras = defaultdict(list)
    for cam, tracks in pred_by_cam.items():
        for tracker_id in tracks:
            pred_cameras[tracker_id].append(cam)
    detail_file = results_dir / "lane_directions.json"
    match_details = json.loads(detail_file.read_text()) if detail_file.exists() else {}
    if pair_memory := match_details.get("pair_memory"):
        camera_pair = tuple(pair_memory["cameras"])
    handoffs = match_details.get("handoffs", {})
    handoff_counts = Counter()
    correctly_linked, correctly_linked_all = set(), set()
    correctly_linked_across_junctions = set()
    correctly_linked_in_pair = set()
    rows = []
    for pred_id, observed_cameras in sorted(pred_cameras.items()):
        if len(observed_cameras) < 2:
            continue
        row = {"tracker_id": pred_id}
        labels = {}
        for cam in observed_cameras:
            observations = pred_by_cam[cam][pred_id]
            label, votes, total = identified_by_cam[cam].get(pred_id, (None, 0, 0))
            labels[cam] = label
            row.update({
                f"{cam}_first_s": (min(observations) - 1) / CLIP_FPS,
                f"{cam}_last_s": (max(observations) - 1) / CLIP_FPS,
                f"{cam}_gt_id": label,
                f"{cam}_matched_frames_for_id": votes,
                f"{cam}_all_matched_frames": total,
                f"{cam}_pred_frames": len(observations),
            })
        row["result"] = link_status(labels.values())
        if camera_pair:
            pair_labels = [labels.get(cam) for cam in camera_pair]
            if link_status(pair_labels) == "correct":
                correctly_linked_in_pair.add(pair_labels[0])
        if row["result"] == "correct":
            label = next(iter(labels.values()))
            correctly_linked.add(label)
            if len(observed_cameras) == len(cameras):
                correctly_linked_all.add(label)
            if junctions and all(labels.keys() & set(group) for group in junctions):
                correctly_linked_across_junctions.add(label)
        for handoff in handoff_sequence(handoffs.get(str(pred_id))):
            handoff_counts[link_status([labels[handoff["from"]], labels[handoff["to"]]])] += 1
        rows.append(row)

    counts = Counter(row["result"] for row in rows)
    known = counts["correct"] + counts["wrong"]
    seen = Counter(
        label
        for votes_by_track in identified_by_cam.values()
        for label in {choice[0] for choice in votes_by_track.values()} - {None}
    )
    columns = ["tracker_id"]
    for cam in cameras:
        columns.extend(f"{cam}_{field}" for field in (
            "first_s", "last_s", "gt_id", "matched_frames_for_id",
            "all_matched_frames", "pred_frames",
        ))
    columns.append("result")
    with (results_dir / "cross_camera_links.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)

    metrics = ["idf1", "idp", "idr", "idtp", "idfp", "idfn"]
    mh = mm.metrics.create()
    result = {
        "min_iou_for_box_match": MIN_IOU,
        "min_matching_frames_for_link": MIN_VOTES,
        "cameras": list(cameras),
        "annotated_ids_by_camera": {cam: len(ids) for cam, ids in gt_by_cam.items()},
        "predicted_ids_by_camera": {cam: len(ids) for cam, ids in pred_by_cam.items()},
        "annotated_ids_visible_in_multiple_cameras": len(gt_shared),
        "annotated_ids_individually_found_in_multiple_cameras": sum(seen[label] >= 2 for label in gt_shared),
        "annotated_ids_visible_in_all_cameras": len(gt_all),
        "correctly_linked_all_camera_annotated_ids": len(correctly_linked_all),
        "correctly_linked_unique_annotated_ids": len(correctly_linked),
        "unique_shared_id_recall": len(correctly_linked) / len(gt_shared) if gt_shared else None,
        "predicted_cross_camera_links": len(rows),
        "correct_links": counts["correct"],
        "wrong_links": counts["wrong"],
        "unverified_links": counts["unverified"],
        "precision_among_verifiable_links": counts["correct"] / known if known else None,
        "identity_metrics_all_predictions": mh.compute(acc, metrics=metrics).iloc[0].to_dict(),
        "identity_metrics_excluding_unmatched_predictions": mh.compute(ann_acc, metrics=metrics).iloc[0].to_dict(),
    }
    if len(cameras) == 2:
        result["annotated_ids_visible_in_both_cameras"] = result["annotated_ids_visible_in_multiple_cameras"]
        result["annotated_ids_individually_found_in_both_cameras"] = result["annotated_ids_individually_found_in_multiple_cameras"]
    if handoffs:
        result["handoffs"] = {status: handoff_counts[status] for status in ("correct", "wrong", "unverified")}
    if junctions:
        ids_by_junction = [set().union(*(gt_by_cam[cam] for cam in group)) for group in junctions]
        result["junctions"] = {
            "shared": len(set.intersection(*ids_by_junction)),
            "found": len(correctly_linked_across_junctions),
        }
    if camera_pair:
        first, second = camera_pair
        result["camera_pair"] = {
            "cameras": camera_pair,
            "shared": len(gt_by_cam[first].keys() & gt_by_cam[second].keys()),
            "found": len(correctly_linked_in_pair),
        }
    if "tracking" in match_details:
        result["local_annotations"] = {
            cam: {
                identity: label for identity, (label, _, _) in matches.items()
                if label is not None and len(pred_cameras[identity]) == 1
            }
            for cam, matches in identified_by_cam.items()
        }
    (results_dir / "metrics.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path)
    parser.add_argument("--all-cameras", action="store_true", help="evaluate the four-camera run")
    add_clip_arguments(parser)
    args = parser.parse_args()
    data = clip_directory(args.scene, args.start, args.frames)
    if args.scene == "S02":
        cameras = SCENE_CAMERAS if args.all_cameras else CAMERAS
        main(args.results_dir or (OUT.with_name("run_four") if args.all_cameras else OUT), cameras)
    else:
        clip = read_clip(args.scene, args.start, args.frames)
        cameras = clip["cameras"]
        junctions = S05_CAMERA_GROUPS if args.scene == "S05" else ()
        pair = S05_UNIVERSITY_CAMERAS if args.scene == "S05" else ()
        result = args.results_dir or OUT.with_name(run_name_for_scene(args.scene, args.start, args.frames))
        main(result, cameras, data, junctions, pair, clip["frames"])
