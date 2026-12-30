#!/usr/bin/env python3
"""Draw leg-pose guides for a walk or a run, one per frame.

Asked for "the other leg forward" in words, image models tend to draw the same
leg again. These mannequins have one red leg (the character's own right) and
one blue (their own left): pass a frame's guide as the last --image, with the
sentence this prints for it.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw


# Which way the character walks on the screen: degrees from "to the right",
# turning toward the viewer.
HEADINGS = {
    "right": 0,
    "down-right": 45,
    "down": 90,
    "down-left": 135,
    "left": 180,
    "up-left": 225,
    "up": 270,
    "up-right": 315,
}
RED, BLUE, GREY = "#d62828", "#1d5fd1", "#9a9a9a"
THIGH, SHIN, FOOT = 1.0, 1.0, 0.42
# (thigh, knee bend, foot lift) in degrees; thigh is positive forward.
GAITS = {
    "walk": {"front": (32, 6, 14), "back": (-28, 30, -38), "stand": (0, 2, 0), "swing": (30, 68, -22)},
    "run": {"front": (48, 34, 8), "back": (-30, 62, -48), "stand": (4, 18, 0), "swing": (52, 104, -28)},
}
# frame: (what the own-left leg does, what the own-right leg does)
FRAMES = {
    2: [("front", "back"), ("back", "front")],
    4: [("front", "back"), ("stand", "swing"), ("back", "front"), ("swing", "stand")],
}


def leg_points(pose: tuple[float, float, float], side: float) -> list[tuple[float, float, float]]:
    """Hip, knee, ankle and toe as (forward, left, up)."""
    thigh, bend, lift = (math.radians(value) for value in pose)
    shin = thigh - bend
    hip = (0.0, side * 0.26, 0.0)
    knee = (hip[0] + THIGH * math.sin(thigh), hip[1], hip[2] - THIGH * math.cos(thigh))
    ankle = (knee[0] + SHIN * math.sin(shin), hip[1], knee[2] - SHIN * math.cos(shin))
    toe = (ankle[0] + FOOT * math.cos(lift), hip[1], ankle[2] + FOOT * math.sin(lift))
    return [hip, knee, ankle, toe]


def camera(heading: str, tilt: float):
    """(forward, left, up) to (screen x, screen y down, nearness)."""
    turn, tip = math.radians(HEADINGS[heading]), math.radians(tilt)

    def project(point: tuple[float, float, float]) -> tuple[float, float, float]:
        ahead, left, up = point
        across = ahead * math.cos(turn) + left * math.sin(turn)
        away = -ahead * math.sin(turn) + left * math.cos(turn)
        return across, -(up * math.cos(tip) + away * math.sin(tip)), up * math.sin(tip) - away * math.cos(tip)

    return project


def draw_frame(left_pose: str, right_pose: str, gait: str, heading: str, tilt: float, size: int) -> tuple[Image.Image, str]:
    """The guide, and which leg is nearer the viewer ("red" or "blue")."""
    project = camera(heading, tilt)
    legs = {
        "blue": [project(p) for p in leg_points(GAITS[gait][left_pose], 1)],
        "red": [project(p) for p in leg_points(GAITS[gait][right_pose], -1)],
    }
    ground = max(point[1] for leg in legs.values() for point in leg)
    unit = size * 0.2
    base = size * 0.9

    def place(point: tuple[float, float, float]) -> tuple[float, float]:
        return size / 2 + point[0] * unit, base + (point[1] - ground) * unit

    big = Image.new("RGB", (size * 2, size * 2), "white")
    pen = ImageDraw.Draw(big)

    def capsule(points: list[tuple[float, float]], colour: str, width: float) -> None:
        r = width
        scaled = [(x * 2, y * 2) for x, y in points]
        pen.line(scaled, fill=colour, width=round(r * 2))
        for x, y in scaled:
            pen.ellipse((x - r, y - r, x + r, y + r), fill=colour)

    # Every bone of both legs and the body, the farthest first.
    parts: list[tuple[float, str, list, float]] = []
    for colour, points in ((BLUE, legs["blue"]), (RED, legs["red"])):
        for start, end in zip(points, points[1:]):
            parts.append(((start[2] + end[2]) / 2, colour, [start, end], unit * 0.36))
    lean = 0.08 if gait == "walk" else 0.35
    body = [project((0, 0, 0.12)), project((lean, 0, 1.15))]
    parts.append(((body[0][2] + body[1][2]) / 2, GREY, body, unit * 0.74))
    for _, colour, points, width in sorted(parts, key=lambda part: part[0]):
        capsule([place(p) for p in points], colour, width)
    head = place(project((lean * 1.4, 0, 1.95)))
    r = unit * 0.33
    pen.ellipse([2 * v for v in (head[0] - r, head[1] - r, head[0] + r, head[1] + r)], fill=GREY)
    nearer = max(legs, key=lambda colour: sum(point[2] for point in legs[colour][:2]))
    return big.resize((size, size), Image.LANCZOS), nearer


def leg_names(heading: str) -> tuple[str, str]:
    """What to call the own-left and own-right leg, as seen in the picture."""
    turn = math.radians(HEADINGS[heading])
    if abs(math.sin(turn)) < 0.1:  # seen from the side: one hip hides the other
        left_nearer = math.cos(turn) < 0
        names = ("the leg nearer the viewer", "the leg farther from the viewer")
        return names if left_nearer else (names[1], names[0])
    names = ("the leg from the hip on the left of the picture", "the leg from the hip on the right of the picture")
    return names if math.sin(turn) < 0 else (names[1], names[0])


def sentence(left_pose: str, right_pose: str, heading: str) -> str:
    left, right = leg_names(heading)
    blue, red = f"{left} (blue)", f"{right} (red)"
    turn = math.radians(HEADINGS[heading])
    # The leg whose hip is nearer the viewer passes over the other one.
    over = None if abs(math.cos(turn)) < 0.1 else (blue if math.cos(turn) < 0 else red)
    apart = False
    if left_pose == "stand" or right_pose == "stand":
        stands, swings = (blue, red) if left_pose == "stand" else (red, blue)
        beat = f"{stands} stands straight with its foot flat, and {swings} swings past it, knee bent forward and foot off the ground."
    else:
        ahead, behind = (blue, red) if left_pose == "front" else (red, blue)
        beat = f"{ahead} reaches ahead and its heel lands, and {behind} trails behind, heel up."
        # Seen at an angle, a leg that starts on the side it's going to never crosses the other.
        side = math.sin(turn) * math.cos(turn) * (1 if ahead == blue else -1)
        apart = side > 0.1
    text = (
        "Change only the legs, to exactly the pose of the mannequin in the last image, even where that swaps the legs "
        f"in the first image: {beat} "
    )
    if apart:
        text += "The legs are spread wide apart and don't cross: a clear gap shows between the thighs. "
    elif over:
        under = red if over == blue else blue
        text += f"Where they cross, {over} is in front and covers {under}. "
    return text + "Red and blue only show which leg is which: copy the pose, never the mannequin's colours, shape or plainness."


def label(left_pose: str, right_pose: str) -> str:
    return {"front": "left-ahead", "back": "right-ahead", "stand": "right-passing", "swing": "left-passing"}[left_pose]


def make_guides(out: Path, *, heading: str, gait: str = "walk", frames: int = 4, tilt: float = 0, size: int = 1024) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for index, (left_pose, right_pose) in enumerate(FRAMES[frames]):
        image, nearer = draw_frame(left_pose, right_pose, gait, heading, tilt, size)
        path = out / f"legs-{index:03d}-{label(left_pose, right_pose)}.png"
        image.save(path)
        made.append(
            {
                "index": index,
                "label": label(left_pose, right_pose),
                "path": path.as_posix(),
                "prompt": sentence(left_pose, right_pose, heading),
            }
        )
    return {"heading": heading, "gait": gait, "tilt": tilt, "nearerLeg": nearer, "frames": made}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, help="Folder for the guides, such as the run's reference/ folder.")
    parser.add_argument(
        "--heading", required=True, choices=sorted(HEADINGS), help="Which way the character walks on the screen."
    )
    parser.add_argument("--gait", choices=sorted(GAITS), default="walk")
    parser.add_argument("--frames", type=int, choices=sorted(FRAMES), default=4)
    parser.add_argument(
        "--tilt", type=float, default=0, help="How far the camera looks down, in degrees: 0 level, 30 isometric."
    )
    parser.add_argument("--size", type=int, default=1024)
    args = parser.parse_args()
    if not 0 <= args.tilt <= 60:
        parser.error("--tilt must be from 0 to 60")
    if not 128 <= args.size <= 2048:
        parser.error("--size must be from 128 to 2048")
    return args


def main() -> None:
    args = parse_args()
    result = make_guides(
        Path(args.out), heading=args.heading, gait=args.gait, frames=args.frames, tilt=args.tilt, size=args.size
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
