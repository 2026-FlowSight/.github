import unittest
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from qdrant_client import QdrantClient, models

from color_classifier import COLORS, HSVColorClassifier, classify_hsv
from evaluate import Sample, load_author_labels, split_video_tracks, vehicle_vote, wilson_interval
from qdrant_color import color_filter, update_vehicle_color, vehicle_payload


SWATCHES = (
    (0, 0, 250), (0, 4, 150), (0, 0, 30), (179, 250, 240),
    (108, 240, 180), (58, 240, 180), (27, 240, 230), (17, 190, 110),
)


def solid_crop(hue, saturation, value):
    hsv = np.full((48, 48, 3), (hue, saturation, value), dtype=np.uint8)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


class ColorTests(unittest.TestCase):
    def test_all_eight_categories(self):
        for expected, hsv in zip(COLORS, SWATCHES):
            for adaptive in (False, True):
                with self.subTest(color=expected, adaptive=adaptive):
                    self.assertEqual(classify_hsv(solid_crop(*hsv), adaptive=adaptive), expected)

    def test_calibrated_classifier_can_emit_all_eight_categories(self):
        crops = [solid_crop(*hsv) for hsv in SWATCHES]
        classifier = HSVColorClassifier(regional=True).fit(crops, COLORS)
        self.assertEqual(tuple(classifier.classify(crop) for crop in crops), COLORS)

    def test_model_round_trip_and_version_validation(self):
        crops = [solid_crop(*hsv) for hsv in SWATCHES]
        classifier = HSVColorClassifier(regional=True).fit(crops, COLORS)
        with TemporaryDirectory() as temporary:
            artifact = Path(temporary) / "model.npz"
            classifier.save(artifact, metadata={"scope": "synthetic test"})
            restored = HSVColorClassifier.load(artifact)
            self.assertEqual([restored.classify(crop) for crop in crops], list(COLORS))
            self.assertEqual(restored.metadata["provenance"], {"scope": "synthetic test"})
            with np.load(artifact, allow_pickle=False) as saved:
                features, labels = saved["features"], saved["labels"]
            np.savez_compressed(artifact, features=features, labels=labels, manifest=np.array('{"feature_version": "unsupported"}'))
            with self.assertRaisesRegex(ValueError, "feature version"):
                HSVColorClassifier.load(artifact)

    def test_second_color_ranking_and_payload(self):
        rng = np.random.default_rng(0)
        crops, colors = [], []
        for color, (hue, saturation, value) in zip(COLORS, SWATCHES):
            for shift in (-6, 0, 6):
                crops.append(solid_crop(hue, saturation, int(np.clip(value + shift * 3, 0, 255))))
                colors.append(color)
        classifier = HSVColorClassifier(regional=True).fit(crops, colors)
        probes = [np.clip(crop.astype(int) + rng.integers(-40, 41, crop.shape), 0, 255).astype(np.uint8)
                  for crop in crops[::3]]
        rankings = classifier.rank_features([classifier._features(crop) for crop in probes])
        for crop, ranking in zip(probes, rankings):
            names, scores = [name for name, _ in ranking], [score for _, score in ranking]
            self.assertEqual(sorted(names), sorted(COLORS))
            self.assertEqual(names[0], classifier.classify(crop))
            self.assertEqual(scores, sorted(scores, reverse=True))
            payload = classifier.color_payload(crop)
            self.assertEqual(set(payload), {"color", "color_conf", "color_alt", "color_alt_conf"})
            self.assertEqual((payload["color"], payload["color_alt"]), tuple(names[:2]))
            self.assertGreaterEqual(payload["color_conf"], payload["color_alt_conf"])

    def test_rejects_invalid_input(self):
        for invalid in (None, np.zeros((0, 5, 3), np.uint8), np.zeros((5, 5), np.uint8)):
            with self.subTest(value=type(invalid)):
                with self.assertRaises(ValueError):
                    classify_hsv(invalid)


class StorageTests(unittest.TestCase):
    def test_color_upsert_update_and_filter(self):
        client = QdrantClient(":memory:")
        self.addCleanup(client.close)
        collection = "vehicles_test"
        client.create_collection(collection, vectors_config=models.VectorParams(size=2, distance=models.Distance.DOT))
        metadata = {"camera": "test_camera", "original_id": 7, "timestamp": 10}
        vector = [0.125, 0.25]
        red = solid_crop(0, 245, 230)
        blue = solid_crop(108, 245, 230)

        first = models.PointStruct(id=1, vector=vector, payload=vehicle_payload(metadata, red, classify=classify_hsv))
        second = models.PointStruct(id=2, vector=vector, payload=vehicle_payload({"original_id": 8}, red, classify=classify_hsv))
        client.upsert(collection, [first, second], wait=True)
        self.assertEqual(first.payload["color"], "red")
        self.assertNotIn("color", metadata)
        self.assertEqual(update_vehicle_color(client, collection, 1, blue, classify=classify_hsv), {"color": "blue"})

        match = models.FieldCondition(key="color", match=models.MatchValue(value="blue"))
        records, _ = client.scroll(collection, scroll_filter=models.Filter(must=[match]), with_vectors=True)
        self.assertEqual([record.id for record in records], [1])
        self.assertEqual(records[0].payload, {**metadata, "color": "blue"})
        self.assertEqual(records[0].vector, vector)
        self.assertEqual(client.retrieve(collection, [2])[0].payload["color"], "red")

    def test_search_by_main_or_second_color(self):
        client = QdrantClient(":memory:")
        self.addCleanup(client.close)
        client.create_collection("vehicles", vectors_config=models.VectorParams(size=2, distance=models.Distance.DOT))
        payloads = {1: {"color": "blue", "color_alt": "black"}, 2: {"color": "black", "color_alt": "blue"},
                    3: {"color": "red", "color_alt": "brown_beige"}}
        client.upsert("vehicles", [models.PointStruct(id=i, vector=[1, 0], payload=p) for i, p in payloads.items()], wait=True)
        for include_secondary, expected in ((True, [1, 2]), (False, [1])):
            records, _ = client.scroll("vehicles", scroll_filter=color_filter("blue", include_secondary=include_secondary))
            self.assertEqual(sorted(record.id for record in records), expected)
        with self.assertRaises(ValueError):
            vehicle_payload({}, solid_crop(0, 245, 230), classify=lambda crop: {"color": "red", "color_alt": "red"})

    def test_disk_cli_updates_only_an_existing_point(self):
        with TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            db_path = workspace / "qdrant-local"
            crop_path = workspace / "výrez.png"
            model_path = workspace / "model.npz"
            HSVColorClassifier(regional=True).fit([solid_crop(*hsv) for hsv in SWATCHES], COLORS).save(model_path)
            cv2.imencode(".png", solid_crop(*SWATCHES[3]))[1].tofile(crop_path)
            collection, vector = "vehicles", [0.125, 0.25]
            client = QdrantClient(path=str(db_path))
            try:
                client.create_collection(collection, vectors_config=models.VectorParams(size=2, distance=models.Distance.DOT))
                point = models.PointStruct(id=7, vector=vector, payload={"camera": "test_camera"})
                client.upsert(collection, [point], wait=True)
            finally:
                client.close()

            command = [sys.executable, str(Path(__file__).with_name("qdrant_color.py")),
                       "--model", str(model_path), "--db-path", str(db_path), "--collection", collection, str(crop_path), "--point-id"]
            missing = subprocess.run([*command, "8"], capture_output=True, text=True, timeout=30)
            self.assertEqual(missing.returncode, 2, missing.stderr)
            updated = subprocess.run([*command, "7"], capture_output=True, text=True, timeout=30)
            self.assertEqual(updated.returncode, 0, updated.stderr)
            color, alternative = updated.stdout.split()
            self.assertEqual(color, "red")

            client = QdrantClient(path=str(db_path))
            try:
                records = client.retrieve(collection, [7, 8], with_vectors=True)
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0].payload, {"camera": "test_camera", "color": "red", "color_conf": 1.0,
                                                      "color_alt": alternative, "color_alt_conf": 0.0})
                self.assertIn(alternative, set(COLORS) - {"red"})
                self.assertEqual(records[0].vector, vector)
            finally:
                client.close()

    def test_cli_requires_explicit_classifier(self):
        command = [sys.executable, str(Path(__file__).with_name("qdrant_color.py")),
                   "--db-path", "missing", "--collection", "vehicles", "--point-id", "1", "missing.png"]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--model", result.stderr)


class EvaluationTests(unittest.TestCase):
    def test_accuracy_interval_accounts_for_small_sample(self):
        low, high = wilson_interval(26, 28)
        self.assertLess(low, 0.8)
        self.assertAlmostEqual(low, 0.773546, places=5)
        self.assertGreater(high, 26 / 28)
        self.assertIsNone(wilson_interval(0, 0))

    def test_video_split_is_numeric_and_per_source(self):
        crop = solid_crop(0, 245, 230)
        tracks = [2, 20, 3, 30, 4, 40, 5, 50, 6, 60]
        samples = [Sample(f"{source}_t{number}", source, "red", True, crop)
                   for source in ("a", "b") for number in tracks]
        calibration, holdout = split_video_tracks(samples)
        self.assertEqual([sample.key for sample in calibration],
                         [f"{source}_t{number}" for source in ("a", "b") for number in (2, 3, 4, 5, 6, 20)])
        self.assertEqual([sample.key for sample in holdout],
                         [f"{source}_t{number}" for source in ("a", "b") for number in (40, 50, 60)])

    def test_author_labels_keep_one_vehicle_together(self):
        rows = load_author_labels()
        vehicles = {}
        for crop, row in rows.items():
            vehicles.setdefault(row["number"], set()).add(row["vehicle"])
        self.assertEqual(len(rows), 3257)
        self.assertTrue(all(len(group) == 1 for group in vehicles.values()))  # train_X and test_X share a vehicle
        self.assertTrue(all(row["color"] in COLORS or (row["color"] == "" and row["author_colour"] not in
                                                        ("Black", "White", "Red", "Blue")) for row in rows.values()))
        small, large = np.zeros((10, 10, 3), np.uint8), np.zeros((20, 30, 3), np.uint8)
        samples = [Sample("R_train_1", "roundabout", "blue", True, small, "1", "cam01"),
                   Sample("R_test_1", "roundabout", "blue", True, large, "1", "cam03"),
                   Sample("R_test_2", "roundabout", "red", True, small, "2", "cam01")]
        rankings = [[("black", 0.75), ("blue", 0.25)], [("blue", 1.0), ("black", 0.0)], [("red", 1.0), ("white", 0.0)]]
        voters, votes = vehicle_vote(samples, rankings)
        self.assertEqual([sample.key for sample in voters], ["R_test_1", "R_test_2"])
        self.assertEqual([vote[0] for vote in votes], [("blue", 0.625), ("red", 1.0)])


if __name__ == "__main__":
    unittest.main()
