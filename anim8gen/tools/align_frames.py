#!/usr/bin/env python3
"""Align raw sprite frames onto a fixed transparent canvas."""

from __future__ import annotations

import argparse
import json
import math
from collections import deque
from pathlib import Path
from statistics import median

from PIL import Image

import render_options
import tone


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    return parser.parse_args()


def chroma_key(spec: dict) -> tuple[int, int, int]:
    chroma = spec["segmentation"].get("chromaKey", "#ff00ff").lstrip("#")
    return tuple(int(chroma[i : i + 2], 16) for i in (0, 2, 4))


def key_distance(rgb: tuple[int, int, int], key: tuple[int, int, int]) -> float:
    return math.sqrt((rgb[0] - key[0]) ** 2 + (rgb[1] - key[1]) ** 2 + (rgb[2] - key[2]) ** 2)


def is_key_family(rgb: tuple[int, int, int], key: tuple[int, int, int]) -> bool:
    """Catch anti-aliased chroma-key fringes without assuming magenta."""
    high_channels = [index for index, value in enumerate(key) if value >= 180]
    low_channels = [index for index, value in enumerate(key) if value <= 80]
    if not high_channels or not low_channels:
        return False
    if any(rgb[index] < 120 for index in high_channels):
        return False
    if any(rgb[index] > 150 for index in low_channels):
        return False
    return max(rgb) - min(rgb) >= 60


def is_visible(pixel: tuple[int, int, int, int], spec: dict) -> bool:
    r, g, b, a = pixel
    if a <= spec["segmentation"].get("alphaThreshold", 8):
        return False
    if spec["segmentation"].get("strategy") == "native-alpha":
        # Real model alpha: no key color to filter, and subject colors that
        # happen to look like a key (magenta magic, green slime) must stay.
        return True
    key = chroma_key(spec)
    tolerance = spec["segmentation"].get("chromaTolerance", 32)
    rgb = (r, g, b)
    return not (key_distance(rgb, key) <= tolerance or is_key_family(rgb, key))


def connected_components(mask: list[bool], width: int, height: int) -> list[list[int]]:
    visited = [False] * len(mask)
    components: list[list[int]] = []
    neighbors = ((1, 0), (-1, 0), (0, 1), (0, -1))
    for start, visible in enumerate(mask):
        if not visible or visited[start]:
            continue
        component: list[int] = []
        queue = deque([start])
        visited[start] = True
        while queue:
            idx = queue.popleft()
            component.append(idx)
            x, y = idx % width, idx // width
            for dx, dy in neighbors:
                nx, ny = x + dx, y + dy
                if nx < 0 or ny < 0 or nx >= width or ny >= height:
                    continue
                nidx = ny * width + nx
                if mask[nidx] and not visited[nidx]:
                    visited[nidx] = True
                    queue.append(nidx)
        components.append(component)
    return components


def mask_from(components: list[list[int]], size: int) -> list[bool]:
    kept = [False] * size
    for component in components:
        for idx in component:
            kept[idx] = True
    return kept


def largest_component(mask: list[bool], width: int, height: int) -> list[bool]:
    components = connected_components(mask, width, height)
    return mask_from([max(components, key=len)] if components else [], len(mask))


def segment(mask: list[bool], width: int, height: int, spec: dict) -> tuple[list[bool], list[bool]]:
    """Return (body, sprite) masks.

    The body is the largest connected component and drives anchors. For
    chroma-key frames the sprite is the body alone, which drops leftover key
    specks. Native-alpha frames have no key specks, so detached effects such
    as sparks, embers, bubbles, and smoke puffs stay in the sprite when they
    are at least segmentation.minDetachedPixels (default 16) pixels.
    """
    components = connected_components(mask, width, height)
    if not components:
        empty = [False] * len(mask)
        return empty, empty
    body = max(components, key=len)
    body_mask = mask_from([body], len(mask))
    if spec["segmentation"].get("strategy") != "native-alpha":
        return body_mask, body_mask
    min_pixels = spec["segmentation"].get("minDetachedPixels", 16)
    kept = [component for component in components if component is body or len(component) >= min_pixels]
    return body_mask, mask_from(kept, len(mask))


def bbox_for(mask: list[bool], width: int) -> tuple[int, int, int, int]:
    xs: list[int] = []
    ys: list[int] = []
    for idx, visible in enumerate(mask):
        if visible:
            xs.append(idx % width)
            ys.append(idx // width)
    if not xs:
        raise ValueError("empty sprite mask")
    return min(xs), min(ys), max(xs), max(ys)


def centroid(mask: list[bool], width: int) -> tuple[float, float]:
    points = [(idx % width, idx // width) for idx, visible in enumerate(mask) if visible]
    if not points:
        return 0.0, 0.0
    return sum(x for x, _ in points) / len(points), sum(y for _, y in points) / len(points)


def anchor_for(mask: list[bool], width: int, bbox: tuple[int, int, int, int], strategy: str) -> tuple[float, float]:
    min_x, min_y, max_x, max_y = bbox
    cx, cy = centroid(mask, width)
    if strategy in ("body_bottom_center", "feet_center"):
        band_y = max(min_y, max_y - 4)
        xs = [idx % width for idx, visible in enumerate(mask) if visible and idx // width >= band_y]
        return (float(median(xs)) if xs else (min_x + max_x) / 2, float(max_y))
    if strategy == "body_center":
        return cx, cy
    if strategy == "head_center":
        upper_limit = min_y + max(1, (max_y - min_y + 1) // 3)
        points = [(idx % width, idx // width) for idx, visible in enumerate(mask) if visible and idx // width <= upper_limit]
        if not points:
            return cx, cy
        return float(median([x for x, _ in points])), float(median([y for _, y in points]))
    return cx, cy


def manual_override(spec: dict, frame: dict) -> tuple[float, float] | None:
    overrides = spec["alignment"].get("manualOverrides", {})
    if not isinstance(overrides, dict):
        return None
    candidates = (
        str(frame["index"]),
        f"{frame['index']:03d}",
        frame["label"],
        f"frame-{frame['index']:03d}",
    )
    for key in candidates:
        value = overrides.get(key)
        if isinstance(value, dict) and "anchor" in value:
            value = value["anchor"]
        if isinstance(value, dict) and {"x", "y"} <= value.keys():
            return float(value["x"]), float(value["y"])
        if isinstance(value, list) and len(value) == 2:
            return float(value[0]), float(value[1])
    return None


# Anchors with no floor: the frame is placed around the canvas middle.
FLOATING_ANCHORS = {"body_center", "head_center"}


def is_floating_anchor(spec: dict, frame: dict) -> bool:
    return frame.get("anchor", spec["alignment"]["defaultAnchor"]) in FLOATING_ANCHORS


def should_stabilize_anchor_x(spec: dict) -> bool:
    return bool(spec["alignment"].get("stabilizeAnchorX", True))


def clamp(value: float, minimum: float, maximum: float) -> float:
    return min(max(value, minimum), maximum)


# When the padding/extent limit sets the scale, the allowed target range
# collapses to one point, and float rounding can leave its ends a hair apart
# in the wrong order. Treat that as a valid (single-point) range.
RANGE_EPSILON = 1e-6


def fits(minimum: float, maximum: float) -> bool:
    return minimum <= maximum + RANGE_EPSILON


def output_name(frame: dict) -> str:
    return f"frame-{frame['index']:03d}.{frame['label']}.png"


def accepted_sources(spec: dict) -> dict[int, Path]:
    manifest_path = spec.get("generation", {}).get("acceptedManifest")
    if not manifest_path:
        return {}
    path = Path(manifest_path)
    if not path.exists():
        return {}
    manifest = json.loads(path.read_text())
    sources: dict[int, Path] = {}
    for frame in manifest.get("frames", []):
        if not isinstance(frame, dict) or not frame.get("raw"):
            continue
        try:
            sources[int(frame["index"])] = Path(frame["raw"])
        except (KeyError, TypeError, ValueError):
            continue
    return sources


ACCEPTED_REVIEW_STATUSES = {"accepted", "accepted-with-warning"}


def reviewed_sources(spec: dict) -> dict[int, Path]:
    """The latest accepted candidate per frame from candidates.jsonl."""
    manifest_path = spec.get("generation", {}).get("candidateManifest")
    if not manifest_path:
        return {}
    path = Path(manifest_path)
    if not path.exists():
        return {}
    sources: dict[int, Path] = {}
    for line in path.read_text().splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("reviewStatus") not in ACCEPTED_REVIEW_STATUSES:
            continue
        if isinstance(record.get("frameIndex"), int) and record.get("outputPath"):
            sources[record["frameIndex"]] = Path(record["outputPath"])
    return sources


def frame_sources(spec: dict, input_dir: Path, strict: bool = True) -> dict[int, Path]:
    """Pick the raw image for every spec frame.

    A reuseFrame frame always uses the source picked for the frame it
    reuses, so it stays identical after that frame is retried. Other frames
    use, in order: accepted-frames.json, the accepted candidate in
    candidates.jsonl, and finally the newest raw retry on disk. With
    strict=False, frames with no source are left out instead of raising.
    """
    accepted = accepted_sources(spec)
    reviewed = reviewed_sources(spec)
    sources: dict[int, Path] = {}
    for frame in spec["frames"]:
        index = frame["index"]
        source = sources.get(frame["reuseFrame"]) if frame.get("reuseFrame") is not None else None
        if source is None:
            source = accepted.get(index) or reviewed.get(index)
        if source is None:
            matches = sorted(input_dir.glob(f"frame-{index:03d}.retry-*.png"))
            if not matches:
                if not strict:
                    continue
                raise FileNotFoundError(f"missing raw frame for index {index}")
            source = matches[-1]
        sources[index] = source
    return sources


def visible_bbox(image: Image.Image) -> tuple[int, int, int, int]:
    alpha = image.getchannel("A")
    bbox = alpha.getbbox()
    if bbox is None:
        return (0, 0, -1, -1)
    left, top, right, bottom = bbox
    return left, top, right - 1, bottom - 1


def main() -> None:
    args = parse_args()
    spec = json.loads(Path(args.spec).read_text())
    input_dir = Path(args.input)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    canvas_w, canvas_h = spec["render"]["canvas"]
    floor_y = spec["alignment"]["floorY"]
    resampling_name = render_options.resolve_resampling(spec)
    edge_treatment = render_options.resolve_edge_treatment(spec)
    crop_padding = 1 if resampling_name == "lanczos" or edge_treatment == "soft" else 0
    top_padding = spec["alignment"].get("topPadding", 8)
    side_padding = spec["alignment"].get("sidePadding", 8)
    bottom_padding = spec["alignment"].get("bottomPadding", 4)
    sources = frame_sources(spec, input_dir)

    loaded = []
    for frame in spec["frames"]:
        source = sources[frame["index"]]
        if not source.exists():
            raise FileNotFoundError(f"accepted raw frame does not exist: {source}")
        image = Image.open(source).convert("RGBA")
        width, height = image.size
        pixels = list(render_options.pixel_data(image))
        body, mask = segment([is_visible(pixel, spec) for pixel in pixels], width, height, spec)
        bbox = bbox_for(mask, width)
        body_bbox = bbox_for(body, width)
        override_anchor = manual_override(spec, frame)
        anchor_strategy = frame.get("anchor", spec["alignment"]["defaultAnchor"])
        loaded.append(
            {
                "frame": frame,
                "source": source,
                "image": image,
                "mask": mask,
                "bbox": bbox,
                "anchor": override_anchor if override_anchor else anchor_for(body, width, body_bbox, anchor_strategy),
                "anchorStrategy": "manual" if override_anchor else anchor_strategy,
                "centroid": centroid(body, width),
                "visibleArea": sum(1 for visible in mask if visible),
            }
        )

    stable_anchor_x = median([item["anchor"][0] for item in loaded]) if should_stabilize_anchor_x(spec) else None
    for item in loaded:
        item["alignAnchorX"] = stable_anchor_x if stable_anchor_x is not None else item["anchor"][0]
        item["floating"] = is_floating_anchor(spec, item["frame"])
    floating = [item for item in loaded if item["floating"]]
    grounded = [item for item in loaded if not item["floating"]]

    max_bbox_w = max(item["bbox"][2] - item["bbox"][0] + 1 for item in loaded)
    scale_limits = [(canvas_w - side_padding * 2) / max_bbox_w]
    # Every frame shares one target x, so leave room for the farthest reach
    # left and right of the anchor x each frame is placed by.
    horizontal_extent = max(item["alignAnchorX"] - item["bbox"][0] for item in loaded) + max(
        item["bbox"][2] - item["alignAnchorX"] for item in loaded
    )
    if horizontal_extent > 0:
        scale_limits.append((canvas_w - side_padding * 2) / horizontal_extent)
    max_above_center = max_below_center = 0.0
    if floating:
        # Floating anchors (body_center, head_center) sit at the canvas middle,
        # nudged to fit, so a sprite that is heavier at one end (a flame, a
        # projectile with a trail, a bust under a head anchor) needs room for
        # its longest reach above and below that anchor.
        max_bbox_h = max(item["bbox"][3] - item["bbox"][1] + 1 for item in floating)
        max_above_center = max(item["anchor"][1] - item["bbox"][1] for item in floating)
        max_below_center = max(item["bbox"][3] - item["anchor"][1] for item in floating)
        scale_limits.append((canvas_h - top_padding - bottom_padding) / max_bbox_h)
        vertical_extent = max_above_center + max_below_center
        if vertical_extent > 0:
            scale_limits.append((canvas_h - top_padding - bottom_padding) / vertical_extent)
    if grounded:
        # Grounded anchors sit on floorY.
        max_above_floor = max(item["anchor"][1] - item["bbox"][1] for item in grounded)
        max_below_floor = max(item["bbox"][3] - item["anchor"][1] for item in grounded)
        if max_above_floor > 0:
            scale_limits.append((floor_y - top_padding) / max_above_floor)
        if max_below_floor > 0:
            scale_limits.append((canvas_h - bottom_padding - floor_y) / max_below_floor)
    scale = min(scale_limits)
    target_x_min = -math.inf
    target_x_max = math.inf
    for item in loaded:
        min_x, _min_y, max_x, _max_y = item["bbox"]
        anchor_x = item["alignAnchorX"]
        target_x_min = max(target_x_min, side_padding + (anchor_x - min_x) * scale)
        target_x_max = min(target_x_max, canvas_w - side_padding - (max_x - anchor_x) * scale)
    preferred_target_x = canvas_w / 2
    target_x = preferred_target_x
    if fits(target_x_min, target_x_max):
        target_x = clamp(preferred_target_x, target_x_min, target_x_max)
    center_target_y = canvas_h / 2
    if floating:
        target_y_min = top_padding + max_above_center * scale
        target_y_max = canvas_h - bottom_padding - max_below_center * scale
        if fits(target_y_min, target_y_max):
            center_target_y = clamp(center_target_y, target_y_min, target_y_max)

    metrics = {
        "id": spec["id"],
        "canvas": [canvas_w, canvas_h],
        "floorY": floor_y,
        "padding": {"top": top_padding, "side": side_padding, "bottom": bottom_padding},
        "scale": scale,
        "resampling": resampling_name,
        "edgeTreatment": edge_treatment,
        "cropPadding": crop_padding,
        "targetX": round(target_x, 3),
        "targetXBounds": [round(target_x_min, 3), round(target_x_max, 3)],
        "frames": [],
    }
    canvases: dict[int, Image.Image] = {}
    for item in loaded:
        frame = item["frame"]
        min_x, min_y, max_x, max_y = item["bbox"]
        crop_min_x = max(0, min_x - crop_padding)
        crop_min_y = max(0, min_y - crop_padding)
        crop_max_x = min(item["image"].width - 1, max_x + crop_padding)
        crop_max_y = min(item["image"].height - 1, max_y + crop_padding)
        crop_w, crop_h = crop_max_x - crop_min_x + 1, crop_max_y - crop_min_y + 1
        mask_img = Image.new("L", item["image"].size, 0)
        mask_img.putdata([255 if visible else 0 for visible in item["mask"]])
        sprite = Image.new("RGBA", item["image"].size, (0, 0, 0, 0))
        sprite.paste(item["image"], (0, 0), mask_img)
        crop = sprite.crop((crop_min_x, crop_min_y, crop_max_x + 1, crop_max_y + 1))
        scaled_w, scaled_h = max(1, round(crop_w * scale)), max(1, round(crop_h * scale))
        crop = render_options.resize_rgba(crop, (scaled_w, scaled_h), resampling_name)
        edge_metrics = render_options.soften_sprite_edges(crop, edge_treatment)

        source_anchor_x, anchor_y = item["anchor"]
        anchor_x = item["alignAnchorX"]
        target_y = center_target_y if item["floating"] else floor_y
        offset = (round(target_x - (anchor_x - crop_min_x) * scale), round(target_y - (anchor_y - crop_min_y) * scale))
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        canvas.alpha_composite(crop, offset)

        out = output_dir / output_name(frame)
        canvases[frame["index"]] = canvas
        metrics["frames"].append(
            {
                "index": frame["index"],
                "label": frame["label"],
                "source": str(item["source"]),
                "output": str(out),
                "anchorStrategy": item["anchorStrategy"],
                "sourceDimensions": list(item["image"].size),
                "sourceBBox": list(item["bbox"]),
                "cropBBox": [crop_min_x, crop_min_y, crop_max_x, crop_max_y],
                "sourceVisibleArea": item["visibleArea"],
                "sourceCentroid": [round(item["centroid"][0], 3), round(item["centroid"][1], 3)],
                "sourceAnchor": [round(source_anchor_x, 3), round(anchor_y, 3)],
                "stabilizedAnchor": [round(anchor_x, 3), round(anchor_y, 3)],
                "scaledSize": [scaled_w, scaled_h],
                "alignedBBox": list(visible_bbox(canvas)),
                "alignedVisibleArea": visible_area_rgba(canvas),
                "edgeMetrics": edge_metrics,
                "appliedOffset": list(offset),
            }
        )

    # Only when asked for (render.matchTone): the raw frames keep their own colours.
    first = min(canvases)
    matched = tone.frames_to_match(spec, canvases)
    for index in matched:
        canvases[index] = tone.match(canvases[index], canvases[first])
    metrics["toneMatchedFrames"] = matched
    for record in metrics["frames"]:
        canvases[record["index"]].save(record["output"])

    metrics_path = Path(spec["generation"]["candidateManifest"]).parent / "alignment-metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"wrote {len(loaded)} aligned frames to {output_dir}")
    print(f"wrote metrics to {metrics_path}")


def visible_area_rgba(image: Image.Image) -> int:
    histogram = image.getchannel("A").histogram()
    return sum(histogram[1:])


if __name__ == "__main__":
    main()
