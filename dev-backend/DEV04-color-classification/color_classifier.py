"""Eight-category HSV vehicle color classification for SCRUM-23."""

from collections.abc import Iterable, Sequence
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import cv2
import numpy as np


COLORS = (
    "white", "silver_gray", "black", "red", "blue", "green",
    "yellow_orange", "brown_beige",
)
FEATURE_VERSION = "regional-hsv-v1"
FEATURE_SIZE = 168


def read_crop(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Cannot decode crop {path}")
    return image


def body_hsv(crop: np.ndarray) -> np.ndarray:
    """Convert the central body region of a uint8 BGR crop to OpenCV HSV."""
    if (
        not isinstance(crop, np.ndarray)
        or crop.dtype != np.uint8
        or crop.ndim != 3
        or crop.shape[2] != 3
        or not crop.size
    ):
        raise ValueError("Expected a non-empty uint8 BGR crop")

    height, width = crop.shape[:2]
    left, top = int(0.15 * width), int(0.20 * height)
    right = max(left + 1, int(0.85 * width))
    bottom = max(top + 1, int(0.85 * height))
    body = cv2.resize(crop[top:bottom, left:right], (48, 48), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(body, cv2.COLOR_BGR2HSV)


def classify_hsv(crop: np.ndarray, *, adaptive: bool = True) -> str:
    """Vote over body pixels using fixed or brightness-dependent HSV thresholds."""
    hue, saturation, value = np.moveaxis(body_hsv(crop), -1, 0)
    neutral = saturation < 50
    if adaptive:
        neutral = saturation < 255 - 0.8 * value

    white, gray, black, red, blue, green, yellow, brown = range(len(COLORS))
    warm = (hue >= 5) & (hue < 30)
    votes = np.select(
        [
            value < 50,
            neutral & (value >= 185),
            neutral,
            warm & ((value < 150) | (saturation < 110)),
            (hue < 8) | (hue >= 165),
            hue < 34,
            hue < 85,
            hue < 130,
        ],
        [black, white, gray, brown, red, yellow, green, blue],
        default=gray,
    )
    counts = np.bincount(votes.ravel(), minlength=len(COLORS))
    first_chromatic = red
    if counts[first_chromatic:].sum() >= 0.2 * votes.size:
        return COLORS[first_chromatic + int(counts[first_chromatic:].argmax())]
    return COLORS[int(counts.argmax())]


def hsv_features(crop: np.ndarray) -> np.ndarray:
    """Encode the body region as a normalized HSV histogram."""
    histogram = cv2.calcHist([body_hsv(crop)], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256])
    return np.sqrt(histogram.ravel() / histogram.sum())


def normalized_histogram(values, bins, upper, weights=None):
    histogram = np.histogram(values, bins=bins, range=(0, upper), weights=weights)[0]
    return np.sqrt(histogram / max(histogram.sum(), 1))


def regional_hsv_features(crop: np.ndarray) -> np.ndarray:
    """Describe paint separately in the body, upper and lower parts of a crop."""
    hsv = body_hsv(crop)
    features = []
    for region in (hsv, hsv[:20, 8:40], hsv[26:, 8:40]):
        hue, saturation, value = np.moveaxis(region.astype(np.float32), -1, 0)
        hue_weights = np.sqrt(saturation * value) / 255
        hue_histogram = normalized_histogram(hue, 18, 180, weights=hue_weights)
        circular_hue = 0.5 * hue_histogram + 0.25 * (np.roll(hue_histogram, 1) + np.roll(hue_histogram, -1))
        features.extend((
            circular_hue,
            normalized_histogram(saturation, 16, 256),
            normalized_histogram(value, 16, 256),
            np.quantile(saturation, [0.2, 0.5, 0.8]) / 255,
            np.quantile(value, [0.2, 0.5, 0.8]) / 255,
        ))
    return np.concatenate(features).astype(np.float32)


def new_estimator():
    from sklearn.svm import SVC

    return SVC(C=10, class_weight="balanced")


class HSVColorClassifier:
    def __init__(self, *, regional: bool = False) -> None:
        self.regional = regional
        self.metadata = {}
        if regional:
            from sklearn.neighbors import KNeighborsClassifier

            self._estimator = KNeighborsClassifier(n_neighbors=7, weights="distance", algorithm="brute")
            self._features = regional_hsv_features
        else:
            self._estimator = new_estimator()
            self._features = hsv_features

    def fit(self, crops: Iterable[np.ndarray], colors: Sequence[str]) -> "HSVColorClassifier":
        return self.fit_features([self._features(crop) for crop in crops], colors)

    def fit_features(self, features, colors: Sequence[str]) -> "HSVColorClassifier":
        if set(colors) != set(COLORS):
            raise ValueError("Training requires examples of all eight color categories")
        self._training_features = np.asarray(features, dtype=np.float32)
        self._training_labels = np.asarray(colors, dtype=str)
        self._estimator.fit(self._training_features, self._training_labels)
        return self

    def classify(self, crop: np.ndarray) -> str:
        return str(self._estimator.predict([self._features(crop)])[0])

    def rank_features(self, features) -> list[list[tuple[str, float]]]:
        """Rank all eight colors per row by kNN vote share (regional model only).

        Colors without a vote follow, ordered by their nearest training crop, so a
        second color always exists. Equal vote shares keep COLORS order like predict().
        """
        from sklearn.metrics import pairwise_distances

        features = np.asarray(features, dtype=np.float32)
        classes = self._estimator.classes_
        scores = self._estimator.predict_proba(features)
        distances = pairwise_distances(features, self._training_features)
        nearest = np.stack([distances[:, self._training_labels == color].min(1) for color in classes], axis=1)
        order = np.argsort(np.where(scores > 0, -scores, 1 + nearest), axis=1, kind="stable")
        return [[(str(classes[i]), float(row_scores[i])) for i in row] for row, row_scores in zip(order, scores)]

    def color_payload(self, crop: np.ndarray) -> dict[str, str | float]:
        """Main color plus the second most likely one, named like the R&D 05 track payload."""
        if not self.regional:
            return {"color": self.classify(crop)}
        (color, confidence), (alternative, alternative_confidence) = self.rank_features([self._features(crop)])[0][:2]
        return {
            "color": color,
            "color_conf": round(confidence, 3),
            "color_alt": alternative,
            "color_alt_conf": round(alternative_confidence, 3),
        }

    def save(self, path: Path, *, metadata: dict | None = None) -> None:
        """Store regional kNN training descriptors and labels without Python objects."""
        if not self.regional:
            raise ValueError("Only the regional HSV kNN model supports this artifact format")
        if not hasattr(self, "_training_features"):
            raise ValueError("Fit the classifier before saving it")
        manifest = {
            "feature_version": FEATURE_VERSION,
            "neighbors": 7,
            "colors": list(COLORS),
            "training_rows": len(self._training_labels),
            "provenance": metadata or {},
        }
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with NamedTemporaryFile(dir=path.parent, suffix=".npz", delete=False) as stream:
                temporary_path = Path(stream.name)
                np.savez_compressed(
                    stream,
                    features=self._training_features,
                    labels=self._training_labels,
                    manifest=np.array(json.dumps(manifest, ensure_ascii=False)),
                )
            os.replace(temporary_path, path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        self.metadata = manifest

    @classmethod
    def load(cls, path: Path) -> "HSVColorClassifier":
        """Restore the versioned regional classifier from a locally trained NPZ."""
        with np.load(path, allow_pickle=False) as artifact:
            features = artifact["features"]
            labels = artifact["labels"]
            manifest = json.loads(str(artifact["manifest"].item()))
        if (
            not isinstance(manifest, dict)
            or manifest.get("feature_version") != FEATURE_VERSION
            or manifest.get("neighbors") != 7
            or manifest.get("colors") != list(COLORS)
        ):
            raise ValueError("Unsupported color model format or feature version")
        if (
            features.ndim != 2
            or features.shape[1] != FEATURE_SIZE
            or features.dtype != np.float32
            or not np.isfinite(features).all()
            or labels.ndim != 1
            or labels.dtype.kind != "U"
            or len(features) != len(labels)
            or len(labels) != manifest.get("training_rows")
            or set(labels) != set(COLORS)
        ):
            raise ValueError("Invalid color model training descriptors or labels")
        model = cls(regional=True)
        model._training_features, model._training_labels = features, labels
        model._estimator.fit(features, labels)
        model.metadata = manifest
        return model
