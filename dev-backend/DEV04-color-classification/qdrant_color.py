"""Add the color field at the caller's Qdrant write point."""

import argparse
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
from qdrant_client import QdrantClient, models

from color_classifier import COLORS, HSVColorClassifier, classify_hsv, read_crop


def vehicle_payload(
    metadata: Mapping[str, Any],
    crop: np.ndarray,
    *,
    classify: Callable[[np.ndarray], str | Mapping[str, Any]],
) -> dict[str, Any]:
    """Build a PointStruct payload for an upsert, preserving the caller's metadata.

    classify returns a color name, or HSVColorClassifier.color_payload's dict with color_alt.
    """
    result = classify(crop)
    fields = dict(result) if isinstance(result, Mapping) else {"color": result}
    if fields.get("color") not in COLORS:
        raise ValueError(f"Unsupported vehicle color: {fields.get('color')!r}")
    if "color_alt" in fields and (fields["color_alt"] not in COLORS or fields["color_alt"] == fields["color"]):
        raise ValueError(f"Unsupported second vehicle color: {fields['color_alt']!r}")
    return {**metadata, **fields}


def update_vehicle_color(
    client: QdrantClient,
    collection_name: str,
    point_id: int | str | UUID,
    crop: np.ndarray,
    *,
    classify: Callable[[np.ndarray], str | Mapping[str, Any]],
) -> dict[str, Any]:
    """Write the color fields of an existing point and return them."""
    payload = vehicle_payload({}, crop, classify=classify)
    client.set_payload(collection_name=collection_name, payload=payload, points=[point_id], wait=True)
    return payload


def color_filter(color: str, *, include_secondary: bool = True) -> models.Filter:
    """Search filter: main color, or also points where it is the second most likely color."""
    if color not in COLORS:
        raise ValueError(f"Unsupported vehicle color: {color!r}")
    keys = ("color", "color_alt") if include_secondary else ("color",)
    return models.Filter(should=[models.FieldCondition(key=key, match=models.MatchValue(value=color)) for key in keys])


def parse_point_id(value: str) -> int | UUID:
    if value.isascii() and value.isdecimal() and int(value) < 2**64:
        return int(value)
    try:
        return UUID(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected an unsigned 64-bit point ID or UUID") from exc


def main() -> None:
    parser = argparse.ArgumentParser(description="Write color to an existing point in a local Qdrant store.")
    parser.add_argument("--db-path", type=Path, required=True, help="existing Qdrant local-mode database")
    parser.add_argument("--collection", required=True)
    parser.add_argument("--point-id", type=parse_point_id, required=True)
    method = parser.add_mutually_exclusive_group(required=True)
    method.add_argument("--model", type=Path, help="saved regional HSV model from train_model.py")
    method.add_argument("--fallback-hsv", action="store_true", help="explicit uncalibrated rules, below 80%% on project videos")
    parser.add_argument("crop", type=Path, help="image of a tight vehicle crop")
    args = parser.parse_args()

    if not (args.db_path / "meta.json").is_file():
        parser.error("--db-path must point to an existing Qdrant local-mode database")
    crop = read_crop(args.crop)
    classify = classify_hsv
    if args.model is not None:
        classify = HSVColorClassifier.load(args.model).color_payload
    client = QdrantClient(path=str(args.db_path))
    try:
        if not client.collection_exists(args.collection):
            parser.error("the requested collection does not exist")
        if not client.retrieve(args.collection, [args.point_id], with_payload=False):
            parser.error("the requested point does not exist")
        payload = update_vehicle_color(client, args.collection, args.point_id, crop, classify=classify)
    finally:
        client.close()
    print(" ".join(str(payload[key]) for key in ("color", "color_alt") if key in payload))


if __name__ == "__main__":
    main()
