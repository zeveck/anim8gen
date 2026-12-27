#!/usr/bin/env python3
"""Brightness and colour ("tone") of sprite frames: measuring how far a frame is
from the first one, and matching it when the person asks for that.

Frames generated one at a time often come out a little lighter, darker, or
warmer than the reference. Each looks fine alone, but played as a loop the
sprite flickers. Values are levels, 0 to 255, over the frame's opaque pixels.
"""

from __future__ import annotations

from typing import Any

from PIL import Image, ImageStat


OPAQUE = 250
LUMA = (0.2126, 0.7152, 0.0722)
# Matching: how much a curve may stretch or squeeze contrast (no banding, no
# flattened line art), how far it is smoothed, and how often it is refined.
SLOPE = (0.6, 1.6)
SMOOTH = 7
PASSES = 4
CLOSE_ENOUGH = 0.75

# Limits used when a spec doesn't set its own, in levels. Brightness that goes
# back and forth by 4 to 5 levels is already seen as a flicker. Tint moves more
# with what a frame shows (more fur, less coat), so its limit is looser.
DEFAULT_LIMITS = {
    "brightnessShiftLevels": 4,
    "neighborBrightnessShiftLevels": 6,
    "tintShiftLevels": 8,
}
# A motion phase that ignores one of these is meant to change tone (a muzzle
# flash, an explosion), so it isn't checked for flicker either.
MEANT_TO_CHANGE = {
    "brightnessShiftLevels": {"brightnessShiftLevels", "meanLuminanceShiftPct"},
    "neighborBrightnessShiftLevels": {"brightnessShiftLevels", "neighborBrightnessShiftLevels", "meanLuminanceShiftPct"},
    "tintShiftLevels": {"tintShiftLevels", "dominantHueShiftDegrees"},
}


def limit_for(spec: dict[str, Any], frame_index: int, metric: str) -> float | None:
    """The frame's limit for a tone metric, or None when it is meant to change."""
    validation = spec.get("validation", {})
    limits = {**DEFAULT_LIMITS, **validation.get("defaultThresholds", {})}
    phases = [phase for phase in validation.get("motionPhases", []) if frame_index in phase.get("frames", [])]
    # A frame can be in several phases (a flash within an attack): any of them may say it's meant to change.
    if any(MEANT_TO_CHANGE[metric] & set(phase.get("ignoredWarnings", [])) for phase in phases):
        return None
    if phases:
        limits.update(phases[0].get("thresholdOverrides", {}))
    return limits[metric]


def frames_to_match(spec: dict[str, Any], images: dict[int, Image.Image]) -> list[int]:
    """The frames render.matchTone asks to match to the first one: those it lists,
    or, when it is true, those that would be warned about. A frame that is close
    enough already, or meant to change, is left as it is."""
    wanted = spec["render"].get("matchTone", False)
    first = min(images)
    if isinstance(wanted, list):
        return sorted((set(wanted) & set(images)) - {first})
    if not wanted:
        return []
    colors = {index: mean_color(image) for index, image in images.items()}
    shifts = {index: brightness_shift(color, colors[first]) for index, color in colors.items()}
    chosen: set[int] = set()
    fixed = {first}
    for index in sorted(set(images) - {first}):
        brightness = limit_for(spec, index, "brightnessShiftLevels")
        tint = limit_for(spec, index, "tintShiftLevels")
        if brightness is None or tint is None:
            fixed.add(index)
        elif abs(shifts[index]) > brightness or tint_shift(colors[index], colors[first]) > tint:
            chosen.add(index)
            shifts[index] = 0.0
    # Two neighbors can each be close to the first frame and far from each other: match the further one.
    order = sorted(images)
    for pair in zip(order, order[1:]):
        limits = [limit_for(spec, index, "neighborBrightnessShiftLevels") for index in pair]
        free = [index for index in pair if index not in fixed | chosen]
        if free and None not in limits and abs(shifts[pair[0]] - shifts[pair[1]]) > max(limits):
            further = max(free, key=lambda index: abs(shifts[index]))
            chosen.add(further)
            shifts[further] = 0.0
    return sorted(chosen)


def measured_pixels(image: Image.Image) -> Image.Image:
    """Mask of the pixels to measure: opaque ones, or every visible one when
    the sprite is mostly see-through (smoke, glow)."""
    alpha = image.getchannel("A")
    histogram = alpha.histogram()
    if sum(histogram[OPAQUE:]) * 10 >= sum(histogram[1:]):
        return alpha.point([255 if value >= OPAQUE else 0 for value in range(256)])
    return alpha.point([255 if value else 0 for value in range(256)])


def mean_color(image: Image.Image) -> tuple[float, float, float]:
    red, green, blue = ImageStat.Stat(image.convert("RGB"), measured_pixels(image)).mean
    return red, green, blue


def luminance(color: Any) -> float:
    return sum(weight * value for weight, value in zip(LUMA, color))


def brightness_shift(color: Any, reference: Any) -> float:
    """Levels brighter (or, below zero, darker) than the reference."""
    return luminance(color) - luminance(reference)


def tint_shift(color: Any, reference: Any) -> float:
    """Levels the most-changed channel moved, with the brightness change taken out."""
    brighter = brightness_shift(color, reference)
    return max(abs(value - other - brighter) for value, other in zip(color, reference))


def quantiles(histogram: list[int]) -> list[float]:
    """Channel values at 0.5 %, 2.5 %, 5 % ... 97.5 %, 99.5 % of the pixels."""
    total = sum(histogram)
    wanted = [0.005] + [step * 0.025 for step in range(1, 40)] + [0.995]
    values: list[float] = []
    below = 0
    level = 0
    for share in wanted:
        target = share * total
        while level < 255 and below + histogram[level] < target:
            below += histogram[level]
            level += 1
        values.append(float(level))
    return values


def interpolate(x: float, xs: list[float], ys: list[float]) -> float:
    if x <= xs[0]:
        return ys[0] + (x - xs[0])
    if x >= xs[-1]:
        return ys[-1] + (x - xs[-1])
    for left in range(len(xs) - 1):
        if x <= xs[left + 1]:
            span = xs[left + 1] - xs[left]
            return ys[left] + (ys[left + 1] - ys[left]) * (x - xs[left]) / span
    return ys[-1]


def tone_curve(source: list[int], reference: list[int]) -> list[float]:
    """256 output levels that give one channel the reference's spread of values."""
    points: dict[float, list[float]] = {}
    for x, y in zip(quantiles(source), quantiles(reference)):
        points.setdefault(x, []).append(y)
    xs = sorted(points)
    ys = [sum(points[x]) / len(points[x]) for x in xs]
    raw = [interpolate(float(level), xs, ys) for level in range(-SMOOTH, 256 + SMOOTH)]
    window = SMOOTH * 2 + 1
    smooth = [sum(raw[start : start + window]) / window for start in range(256)]
    curve = [smooth[0]]
    for level in range(1, 256):
        curve.append(curve[-1] + min(SLOPE[1], max(SLOPE[0], smooth[level] - smooth[level - 1])))
    # Holding the slope can drift the level: put the mean back on the reference's.
    drift = mean(reference) - sum(count * value for count, value in zip(source, curve)) / sum(source)
    return [value + drift for value in curve]


def mean(histogram: list[int]) -> float:
    return sum(level * count for level, count in enumerate(histogram)) / sum(histogram)


def match(image: Image.Image, reference: Image.Image) -> Image.Image:
    """The image with the reference's brightness and colour. Alpha is untouched."""
    mask = measured_pixels(image)
    red, green, blue, alpha = image.split()
    reference_mask = measured_pixels(reference)
    channels = []
    for channel, target in zip((red, green, blue), reference.split()):
        source = channel.histogram(mask)
        wanted = target.histogram(reference_mask)
        total = [float(level) for level in range(256)]
        current = source
        for _ in range(PASSES):
            curve = tone_curve(current, wanted)
            moved = sum(count * abs(value - level) for level, (count, value) in enumerate(zip(current, curve))) / sum(current)
            if moved <= CLOSE_ENOUGH:
                break
            total = [interpolate(value, [float(level) for level in range(256)], curve) for value in total]
            current = [0] * 256
            for level, count in enumerate(source):
                current[min(255, max(0, round(total[level])))] += count
        channels.append(channel.point([min(255, max(0, round(value))) for value in total]))
    matched = Image.merge("RGBA", (*channels, alpha))
    visible = alpha.point([255 if value else 0 for value in range(256)])
    return Image.composite(matched, image, visible)
