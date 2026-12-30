#!/usr/bin/env python3
"""Lightweight regression tests for local anim8gen tools."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageSequence


REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "anim8gen" / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import align_frames  # noqa: E402
import clean_reference  # noqa: E402
import export_bundle  # noqa: E402
import export_gif  # noqa: E402
import export_webp  # noqa: E402
import export_public_demo  # noqa: E402
import make_preview  # noqa: E402
import render_options  # noqa: E402
import tone  # noqa: E402
import validate_sprites  # noqa: E402

SKILL_SCRIPT_DIR = REPO_ROOT / ".codex" / "skills" / "anim8gen" / "scripts"
sys.path.insert(0, str(SKILL_SCRIPT_DIR))

import layout_paths  # noqa: E402
import prepare_references  # noqa: E402
import skill_paths  # noqa: E402


INIT_PACKAGE_SCRIPT = SKILL_SCRIPT_DIR / "init_package.py"
PREPARE_REFERENCES_SCRIPT = SKILL_SCRIPT_DIR / "prepare_references.py"
CREATE_SYNTHETIC_SCRIPT = SKILL_SCRIPT_DIR / "create_synthetic_frames.py"
RUNTIME_TOOLS_DIR = REPO_ROOT / ".codex" / "skills" / "anim8gen" / "runtime" / "tools"


def write_frame(path: Path, color: tuple[int, int, int, int], pixel: tuple[int, int] = (1, 1)) -> None:
    image = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    image.putpixel(pixel, color)
    image.save(path)


def base_spec(animation_id: str = "fixture") -> dict:
    return {
        "id": animation_id,
        "render": {"canvas": [4, 4], "fps": 4},
        "segmentation": {"alphaThreshold": 8, "chromaKey": "#ff00ff", "chromaTolerance": 24},
        "alignment": {"defaultAnchor": "body_center", "floorY": 3},
        "generation": {
            "candidateManifest": f"anim8gen/assets/{animation_id}/manifests/candidates.jsonl",
            "acceptedManifest": f"anim8gen/assets/{animation_id}/manifests/accepted-frames.json",
        },
        "preview": {},
        "frames": [
            {"index": 0, "label": "idle", "pose": "idle"},
            {"index": 1, "label": "hop", "pose": "hop"},
            {"index": 2, "label": "return", "pose": "return", "reuseFrame": 0},
        ],
    }


def gif_frames(path: Path) -> list[Image.Image]:
    with Image.open(path) as image:
        return [frame.convert("RGBA") for frame in ImageSequence.Iterator(image)]


def animation_frames(path: Path) -> list[Image.Image]:
    with Image.open(path) as image:
        return [frame.convert("RGBA") for frame in ImageSequence.Iterator(image)]


def brief(animation_id: str = "trex-roar-v1") -> dict:
    return {
        "id": animation_id,
        "subject": "tyrannosaurus roaring",
        "style": "pixel art",
        "frames": [
            {"index": 0, "label": "idle", "pose": "standing"},
            {"index": 1, "label": "roar", "pose": "mouth open"},
            {"index": 2, "label": "settle", "pose": "mouth closing"},
        ],
    }


def synthetic_brief(animation_id: str = "synthetic-smoke") -> dict:
    data = brief(animation_id)
    data.update({"canvas": [64, 64], "workingSize": [256, 256], "floorY": 56, "fps": 6})
    return data


def tracked_paths_under(path: Path) -> list[str]:
    try:
        relative = path.relative_to(REPO_ROOT).as_posix()
        result = subprocess.run(
            ["git", "ls-files", relative],
            cwd=REPO_ROOT,
            check=False,
            text=True,
            capture_output=True,
        )
    except (OSError, ValueError):
        return []
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if line]


def run_command(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=cwd, check=True, text=True, capture_output=True)


def test_export_gif_dimensions_frame_count_and_terminal_reuse() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        frames_dir = root / "frames"
        frames_dir.mkdir()
        spec = base_spec()
        write_frame(frames_dir / "frame-000.idle.png", (255, 0, 0, 255))
        write_frame(frames_dir / "frame-001.hop.png", (0, 255, 0, 255))
        write_frame(frames_dir / "frame-002.return.png", (0, 0, 255, 255))

        assert export_gif.playback_indexes(spec) == [0, 1]

        out = root / "out.gif"
        export_gif.export_gif(spec, frames_dir, out, fps=4, scale=2)
        frames = gif_frames(out)
        assert out.exists()
        assert frames[0].size == (8, 8)
        assert len(frames) == 2


def test_export_gif_thresholds_low_alpha_artifacts() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        frames_dir = root / "frames"
        frames_dir.mkdir()
        spec = base_spec()
        image = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
        image.putpixel((0, 0), (255, 255, 255, 24))
        image.putpixel((1, 1), (200, 80, 60, 255))
        image.save(frames_dir / "frame-000.idle.png")
        image.save(frames_dir / "frame-001.hop.png")
        image.save(frames_dir / "frame-002.return.png")

        out = root / "threshold.gif"
        export_gif.export_gif(spec, frames_dir, out, fps=4, scale=1)
        first = gif_frames(out)[0]

        assert first.getpixel((0, 0))[3] == 0
        assert first.getpixel((1, 1))[3] > 0


def test_export_webp_preserves_soft_alpha_animation() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        frames_dir = root / "frames"
        frames_dir.mkdir()
        spec = base_spec()
        image = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
        image.putpixel((0, 0), (255, 255, 255, 24))
        image.putpixel((1, 1), (200, 80, 60, 255))
        image.save(frames_dir / "frame-000.idle.png")
        write_frame(frames_dir / "frame-001.hop.png", (0, 255, 0, 255))
        image.save(frames_dir / "frame-002.return.png")

        out = root / "out.webp"
        export_webp.export_webp(spec, frames_dir, out, fps=4, scale=1)
        frames = animation_frames(out)

        assert out.exists()
        assert len(frames) == 2
        assert 0 < frames[0].getpixel((0, 0))[3] < 255
        assert frames[0].getpixel((1, 1))[3] > 0


def test_non_terminal_reuse_is_preserved() -> None:
    spec = base_spec()
    spec["frames"] = [
        {"index": 0, "label": "idle", "pose": "idle"},
        {"index": 1, "label": "hold", "pose": "hold", "reuseFrame": 0},
        {"index": 2, "label": "hop", "pose": "hop"},
    ]
    assert export_gif.playback_indexes(spec) == [0, 1, 2]
    assert make_preview.build_payload_for_indexes(spec) == [0, 1, 2]


def test_terminal_reuse_can_be_played_when_requested() -> None:
    spec = base_spec()
    spec["preview"] = {"playTerminalReuseFrame": True}
    assert export_gif.playback_indexes(spec) == [0, 1, 2]
    assert make_preview.build_payload_for_indexes(spec) == [0, 1, 2]


def test_display_offsets_affect_gif_pixels() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        frames_dir = root / "frames"
        frames_dir.mkdir()
        spec = base_spec()
        spec["preview"] = {"displayOffsets": {"0": {"x": 1, "y": 1}}}
        spec["frames"] = [{"index": 0, "label": "idle", "pose": "idle"}, {"index": 1, "label": "hop", "pose": "hop"}]
        write_frame(frames_dir / "frame-000.idle.png", (255, 0, 0, 255), pixel=(0, 0))
        write_frame(frames_dir / "frame-001.hop.png", (0, 255, 0, 255), pixel=(0, 0))

        out = root / "offset.gif"
        export_gif.export_gif(spec, frames_dir, out, fps=4, scale=1)
        first = gif_frames(out)[0]
        assert first.getpixel((1, 1))[3] > 0
        assert first.getpixel((0, 0))[3] == 0


def test_preview_and_public_demo_use_same_frame_order() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        workspace = root / "anim8gen"
        frames_dir = workspace / "assets" / "fixture" / "aligned"
        reports_dir = workspace / "reports"
        config_dir = workspace / "config"
        preview_dir = workspace / "preview"
        for path in (frames_dir, reports_dir, config_dir, preview_dir):
            path.mkdir(parents=True)

        spec = base_spec("fixture")
        (config_dir / "fixture.json").write_text(json.dumps(spec))
        (reports_dir / "fixture.validation.json").write_text(json.dumps({"frames": []}))
        write_frame(frames_dir / "frame-000.idle.png", (255, 0, 0, 255))
        write_frame(frames_dir / "frame-001.hop.png", (0, 255, 0, 255))
        write_frame(frames_dir / "frame-002.return.png", (0, 0, 255, 255))

        preview_payload = make_preview.build_payload(
            spec,
            {"frames": []},
            frames_dir,
            preview_dir / "fixture.html",
        )
        export_public_demo.export_demo("fixture", workspace, root / "public", clean=True)
        html = (root / "public" / "demos" / "fixture" / "index.html").read_text()

        assert preview_payload["playbackIndexes"] == [0, 1]
        assert '"playbackIndexes":[0,1]' in html
        assert (root / "public" / "demos" / "fixture" / "frames" / "frame-001.hop.png").exists()


def test_preview_uses_paths_relative_to_output_file() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        frames_dir = root / "assets" / "anim8gen" / "fixture" / "frames"
        preview_out = root / "assets" / "anim8gen" / "fixture" / "preview.html"
        frames_dir.mkdir(parents=True)
        spec = base_spec("fixture")
        write_frame(frames_dir / "frame-000.idle.png", (255, 0, 0, 255))
        write_frame(frames_dir / "frame-001.hop.png", (0, 255, 0, 255))
        write_frame(frames_dir / "frame-002.return.png", (0, 0, 255, 255))

        payload = make_preview.build_payload(spec, {"frames": []}, frames_dir, preview_out)

        assert [frame["src"] for frame in payload["frames"]] == [
            "frames/frame-000.idle.png",
            "frames/frame-001.hop.png",
            "frames/frame-002.return.png",
        ]


def test_export_bundle_writes_visible_deliverables_without_manifests() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        run_root = project / ".anim8gen" / "runs" / "fixture"
        for path in [
            run_root / "config",
            run_root / "aligned",
            run_root / "raw",
            run_root / "manifests",
            run_root / "reports",
            run_root / "gifs",
        ]:
            path.mkdir(parents=True)

        spec = base_spec("fixture")
        spec["generation"]["acceptedManifest"] = str(run_root / "manifests" / "accepted-frames.json")
        spec_path = run_root / "config" / "fixture.json"
        spec_path.write_text(json.dumps(spec))
        (run_root / "reports" / "fixture.validation.json").write_text(json.dumps({"frames": []}))
        for frame in spec["frames"]:
            # A reuseFrame frame is identical to the frame it reuses.
            source_index = frame.get("reuseFrame", frame["index"])
            write_frame(run_root / "aligned" / make_preview.aligned_name(frame), (source_index * 40, 120, 200, 255))
            shutil.copy2(run_root / "aligned" / make_preview.aligned_name(frame), run_root / "raw" / f"raw-{frame['index']}.png")
        (run_root / "manifests" / "accepted-frames.json").write_text(
            json.dumps(
                {
                    "frames": [
                        {"index": frame["index"], "raw": str(run_root / "raw" / f"raw-{frame['index']}.png")}
                        for frame in spec["frames"]
                    ]
                }
            )
        )

        gif_path = run_root / "gifs" / "fixture.gif"
        export_gif.export_gif(spec, run_root / "aligned", gif_path, fps=4, scale=1)
        webp_path = run_root / "webp" / "fixture.webp"
        webp_path.parent.mkdir()
        export_webp.export_webp(spec, run_root / "aligned", webp_path, fps=4, scale=1)
        out_dir = project / "assets" / "anim8gen" / "fixture"
        result = export_bundle.export_bundle(spec_path, out_dir)
        html = (out_dir / "preview.html").read_text()

        assert result["rawFrames"] == 0
        assert (out_dir / "frames" / "frame-001.hop.png").exists()
        assert (out_dir / "preview.html").exists()
        assert (out_dir / "fixture.gif").exists()
        assert (out_dir / "fixture.webp").exists()
        assert (out_dir / "fixture.gif.html").exists()
        assert (out_dir / "fixture.webp.html").exists()
        assert not (out_dir / "manifests").exists()
        assert not (out_dir / "reports").exists()
        assert not (out_dir / "raw").exists()
        assert '"src":"frames/frame-000.idle.png"' in html
        assert '"gifSrc":"fixture.gif"' in html
        assert '"webpSrc":"fixture.webp"' in html
        assert '"gifHref":"fixture.gif.html"' in html
        assert '"webpHref":"fixture.webp.html"' in html
        assert 'id="miniWebpLink"' in html
        assert 'id="miniGifLink"' in html
        assert "background: #ffffff" in (out_dir / "fixture.webp.html").read_text()
        assert 'id="stageGifLink"' not in html
        assert "Animated GIF" not in html


def test_export_bundle_exports_raw_when_candidates_differ() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        run_root = project / ".anim8gen" / "runs" / "fixture"
        for path in [run_root / "config", run_root / "aligned", run_root / "gifs", run_root / "raw", run_root / "manifests"]:
            path.mkdir(parents=True)

        spec = base_spec("fixture")
        spec["generation"]["acceptedManifest"] = str(run_root / "manifests" / "accepted-frames.json")
        spec_path = run_root / "config" / "fixture.json"
        spec_path.write_text(json.dumps(spec))
        for frame in spec["frames"]:
            write_frame(run_root / "aligned" / make_preview.aligned_name(frame), (0, 0, 255, 255))
            write_frame(run_root / "raw" / f"raw-{frame['index']}.png", (255, 0, 0, 255))
        (run_root / "manifests" / "accepted-frames.json").write_text(
            json.dumps(
                {
                    "frames": [
                        {"index": frame["index"], "raw": str(run_root / "raw" / f"raw-{frame['index']}.png")}
                        for frame in spec["frames"]
                    ]
                }
            )
        )
        export_gif.export_gif(spec, run_root / "aligned", run_root / "gifs" / "fixture.gif", fps=4, scale=1)

        out_dir = project / "assets" / "anim8gen" / "fixture"
        result = export_bundle.export_bundle(spec_path, out_dir)

        assert result["rawFrames"] == 3
        assert (out_dir / "raw" / "frame-000.idle.png").exists()


def test_chroma_key_color_families_are_background() -> None:
    for key, family_pixel in [
        ("#ff00ff", (230, 35, 225, 255)),
        ("#00ff00", (30, 230, 35, 255)),
        ("#00ffff", (25, 225, 230, 255)),
    ]:
        spec = {"segmentation": {"alphaThreshold": 8, "chromaKey": key, "chromaTolerance": 12}}
        assert not align_frames.is_visible(family_pixel, spec)
        assert align_frames.is_visible((120, 80, 40, 255), spec)


def test_render_options_infer_pixel_and_watercolor_defaults() -> None:
    pixel_spec = {"asset": {"style": "16-bit pixel art"}, "render": {}}
    watercolor_spec = {"asset": {"style": "watercolor storybook sprite"}, "render": {}}
    unknown_spec = {"asset": {"style": "game asset"}, "render": {}}

    assert render_options.resolve_resampling(pixel_spec) == "nearest"
    assert render_options.resolve_edge_treatment(pixel_spec) == "hard"
    assert render_options.resolve_resampling(watercolor_spec) == "lanczos"
    assert render_options.resolve_edge_treatment(watercolor_spec) == "soft"
    assert render_options.resolve_resampling(unknown_spec) == "nearest"
    assert render_options.resolve_edge_treatment(unknown_spec) == "hard"


def test_render_options_explicit_overrides_win_over_style() -> None:
    spec = {"asset": {"style": "watercolor storybook sprite"}, "render": {"resampling": "nearest", "edgeTreatment": "hard"}}

    assert render_options.resolve_resampling(spec) == "nearest"
    assert render_options.resolve_edge_treatment(spec) == "hard"


def test_premultiplied_resize_avoids_hidden_key_rgb_halo() -> None:
    image = Image.new("RGBA", (3, 3), (0, 255, 255, 0))
    image.putpixel((1, 1), (200, 80, 60, 255))

    resized = render_options.resize_rgba(image, (9, 9), "lanczos")
    edge_pixels = [pixel for pixel in resized.get_flattened_data() if 0 < pixel[3] < 255]

    assert edge_pixels
    assert not any(g > 210 and b > 210 and r < 80 for r, g, b, _a in edge_pixels)


def test_align_frames_auto_lanczos_creates_soft_alpha_for_watercolor() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw_dir = root / "raw"
        out_dir = root / "aligned"
        manifests = root / "manifests"
        raw_dir.mkdir()
        manifests.mkdir()
        source = Image.new("RGBA", (8, 8), (0, 255, 255, 0))
        for y in range(2, 6):
            for x in range(2, 6):
                source.putpixel((x, y), (200, 80, 60, 255))
        source.save(raw_dir / "frame-000.retry-001.png")
        spec = {
            "id": "watercolor-align",
            "asset": {"style": "watercolor storybook sprite"},
            "render": {"canvas": [16, 16], "resampling": "auto", "edgeTreatment": "auto"},
            "segmentation": {"alphaThreshold": 8, "chromaKey": "#00ffff", "chromaTolerance": 24},
            "alignment": {"defaultAnchor": "body_center", "floorY": 15, "sidePadding": 0, "topPadding": 0, "bottomPadding": 0},
            "generation": {"candidateManifest": str(manifests / "candidates.jsonl")},
            "frames": [{"index": 0, "label": "idle", "pose": "idle", "anchor": "body_center"}],
        }
        spec_path = root / "spec.json"
        spec_path.write_text(json.dumps(spec))

        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "align_frames.py"),
                "--spec",
                str(spec_path),
                "--input",
                str(raw_dir),
                "--output",
                str(out_dir),
            ],
            cwd=REPO_ROOT,
        )

        aligned = Image.open(out_dir / "frame-000.idle.png").convert("RGBA")
        metrics = json.loads((manifests / "alignment-metrics.json").read_text())
        assert render_options.alpha_level_count(aligned) > 2
        assert metrics["resampling"] == "lanczos"
        assert metrics["edgeTreatment"] == "soft"
        assert metrics["frames"][0]["edgeMetrics"]["edgeTreatment"] == "soft"


def test_align_frames_keeps_pixel_art_nearest_and_hard() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw_dir = root / "raw"
        out_dir = root / "aligned"
        manifests = root / "manifests"
        raw_dir.mkdir()
        manifests.mkdir()
        source = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
        for y in range(2, 6):
            for x in range(2, 6):
                source.putpixel((x, y), (200, 80, 60, 255))
        source.save(raw_dir / "frame-000.retry-001.png")
        spec = {
            "id": "pixel-align",
            "asset": {"style": "16-bit pixel art"},
            "render": {"canvas": [16, 16], "resampling": "auto", "edgeTreatment": "auto"},
            "segmentation": {"alphaThreshold": 8, "chromaKey": "#ff00ff", "chromaTolerance": 24},
            "alignment": {"defaultAnchor": "body_center", "floorY": 15, "sidePadding": 0, "topPadding": 0, "bottomPadding": 0},
            "generation": {"candidateManifest": str(manifests / "candidates.jsonl")},
            "frames": [{"index": 0, "label": "idle", "pose": "idle", "anchor": "body_center"}],
        }
        spec_path = root / "spec.json"
        spec_path.write_text(json.dumps(spec))

        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "align_frames.py"),
                "--spec",
                str(spec_path),
                "--input",
                str(raw_dir),
                "--output",
                str(out_dir),
            ],
            cwd=REPO_ROOT,
        )

        aligned = Image.open(out_dir / "frame-000.idle.png").convert("RGBA")
        metrics = json.loads((manifests / "alignment-metrics.json").read_text())
        assert render_options.alpha_level_count(aligned) == 2
        assert metrics["resampling"] == "nearest"
        assert metrics["edgeTreatment"] == "hard"


def test_preview_image_rendering_tracks_resampling_mode() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        frames_dir = root / "frames"
        frames_dir.mkdir()
        spec = base_spec("fixture")
        spec["asset"] = {"style": "watercolor storybook sprite"}
        spec["render"]["resampling"] = "auto"
        write_frame(frames_dir / "frame-000.idle.png", (255, 0, 0, 255))
        write_frame(frames_dir / "frame-001.hop.png", (0, 255, 0, 255))
        write_frame(frames_dir / "frame-002.return.png", (0, 0, 255, 255))

        smooth_payload = make_preview.build_payload(spec, {"frames": []}, frames_dir, root / "smooth.html")
        smooth_html = make_preview.render_html(smooth_payload)
        assert smooth_payload["resampling"] == "lanczos"
        assert "image-rendering: pixelated" not in smooth_html

        spec["asset"] = {"style": "16-bit pixel art"}
        pixel_payload = make_preview.build_payload(spec, {"frames": []}, frames_dir, root / "pixel.html")
        pixel_html = make_preview.render_html(pixel_payload)
        assert pixel_payload["resampling"] == "nearest"
        assert "image-rendering: pixelated" in pixel_html


def test_clean_reference_alpha_bleeds_hidden_key_rgb_without_changing_alpha_shape() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "source.png"
        output = root / "clean.png"
        report_path = root / "report.json"
        image = Image.new("RGBA", (3, 1), (255, 0, 255, 0))
        image.putpixel((1, 0), (12, 34, 56, 255))
        image.save(source)

        report = clean_reference.clean_reference(source, output, chroma_key="#ff00ff", chroma_tolerance=32)
        cleaned = Image.open(output).convert("RGBA")

        assert report["before"]["nearKeyHiddenRgb"] == 2
        assert report["after"]["nearKeyHiddenRgb"] == 0
        assert report["alphaBleedPixels"] == 2
        assert report["before"]["transparentPixels"] == report["after"]["transparentPixels"] == 2
        assert cleaned.getpixel((0, 0)) == (12, 34, 56, 0)
        assert cleaned.getpixel((1, 0)) == (12, 34, 56, 255)
        assert cleaned.getpixel((2, 0)) == (12, 34, 56, 0)

        subprocess.run(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "clean_reference.py"),
                "--input",
                str(source),
                "--output",
                str(output),
                "--report",
                str(report_path),
            ],
            check=True,
            text=True,
            capture_output=True,
        )
        assert json.loads(report_path.read_text())["after"]["nearKeyHiddenRgb"] == 0


def test_clean_reference_removes_visible_chroma_key_pixels() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "source.png"
        output = root / "clean.png"
        image = Image.new("RGBA", (101, 1), (10, 20, 30, 255))
        image.putpixel((0, 0), (255, 0, 255, 255))
        image.save(source)

        report = clean_reference.clean_reference(source, output, chroma_key="#ff00ff", chroma_tolerance=0)
        cleaned = Image.open(output).convert("RGBA")

        assert report["removedVisibleKeyPixels"] == 1
        assert report["after"]["transparentPixels"] == 1
        assert cleaned.getpixel((0, 0)) == (10, 20, 30, 0)
        assert cleaned.getpixel((1, 0)) == (10, 20, 30, 255)


def test_clean_reference_refuses_large_visible_subject_erosion() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "source.png"
        output = root / "clean.png"
        image = Image.new("RGBA", (2, 1), (255, 0, 255, 255))
        image.putpixel((1, 0), (10, 20, 30, 255))
        image.save(source)

        try:
            clean_reference.clean_reference(source, output, chroma_key="#ff00ff", chroma_tolerance=0)
        except ValueError as exc:
            assert "removed too much visible artwork" in str(exc)
        else:
            raise AssertionError("expected visible subject erosion guardrail")


def test_anim8gen_layout_defaults_keep_state_hidden_and_exports_visible() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        layout = layout_paths.resolve_layout("trex-roar-v1", project, env={})

        assert layout.project_root == project.resolve()
        assert layout.workspace_root == project / ".anim8gen"
        assert layout.run_root == project / ".anim8gen" / "runs" / "trex-roar-v1"
        assert layout.spec_path == project / ".anim8gen" / "runs" / "trex-roar-v1" / "config" / "trex-roar-v1.json"
        assert layout.export_root == project / "assets" / "anim8gen" / "trex-roar-v1"
        assert layout.export_frames_dir == project / "assets" / "anim8gen" / "trex-roar-v1" / "frames"
        assert layout.runtime_tool_root == REPO_ROOT / ".codex" / "skills" / "anim8gen" / "runtime" / "tools"
        assert not layout.scratch_root.is_relative_to(project)


def test_named_project_root_is_used_inside_another_repository() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        outer = Path(tmp).resolve() / "games"
        game = outer / "my-game"
        game.mkdir(parents=True)
        (outer / ".git").mkdir()

        assert layout_paths.resolve_layout("hop", game, env={}).project_root == game
        here = os.getcwd()
        try:
            os.chdir(game)
            assert layout_paths.resolve_layout("hop", ".", env={}).project_root == game
            assert layout_paths.resolve_layout("hop", env={}).project_root == outer
        finally:
            os.chdir(here)

        brief = Path(tmp) / "brief.json"
        frames = [{"index": i, "label": f"f-{i}", "pose": "hop"} for i in range(2)]
        brief.write_text(json.dumps({"id": "hop", "subject": "frog", "segmentation": "native-alpha", "frames": frames}))
        subprocess.run(
            [sys.executable, str(INIT_PACKAGE_SCRIPT), "--brief", str(brief), "--project-root", "."],
            check=True, cwd=game, capture_output=True,
        )
        assert (game / ".anim8gen" / "runs" / "hop" / "config" / "hop.json").is_file()
        assert ".anim8gen/" in (game / ".gitignore").read_text()
        assert not (outer / ".anim8gen").exists() and not (outer / ".gitignore").exists()


def test_walk_guides_alternate_legs_in_every_heading() -> None:
    script = subprocess.run(
        [sys.executable, str(SKILL_PATHS_SCRIPT), "walk-guides"], check=True, text=True, capture_output=True
    ).stdout.strip()

    def reach(path: str, colour: tuple[int, int, int]) -> tuple[float, float]:
        """The middle of the lowest part of one leg."""
        image = Image.open(path).convert("RGB")
        data = image.load()
        points = [(x, y) for y in range(image.height) for x in range(image.width) if data[x, y] == colour]
        low = max(y for _, y in points)
        foot = [x for x, y in points if y > low - 8]
        return sum(foot) / len(foot), low

    red, blue = (214, 40, 40), (29, 95, 209)
    ahead = {"right": (1, 0), "left": (-1, 0), "down": (0, 1), "up": (0, -1),
             "down-right": (1, 1), "down-left": (-1, 1), "up-right": (1, -1), "up-left": (-1, -1)}
    with tempfile.TemporaryDirectory() as tmp:
        for heading, (dx, dy) in ahead.items():
            out = Path(tmp) / heading
            result = subprocess.run(
                [sys.executable, script, "--out", str(out), "--heading", heading, "--tilt", "25", "--size", "128"],
                check=True, text=True, capture_output=True,
            )
            frames = json.loads(result.stdout)["frames"]
            assert [f["label"] for f in frames] == ["left-ahead", "right-passing", "right-ahead", "left-passing"]
            for frame, first, second in ((frames[0], blue, red), (frames[2], red, blue)):
                a, b = reach(frame["path"], first), reach(frame["path"], second)
                assert (a[0] - b[0]) * dx + (a[1] - b[1]) * dy > 5, (heading, frame["label"], a, b)
            wide = [frames[0]["prompt"], frames[2]["prompt"]]
            assert wide[0] != wide[1]
            # At an angle, exactly one of the two wide steps has the legs apart.
            assert sum("spread wide apart" in text for text in wide) == (1 if dx and dy else 0), heading


def test_anim8gen_layout_environment_overrides() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        env = {
            "ANIM8GEN_WORKSPACE_ROOT": ".state/anim8gen",
            "ANIM8GEN_EXPORT_ROOT": "dist/sprites",
            "ANIM8GEN_TMPDIR": str(Path(tmp) / "scratch-base"),
        }
        layout = layout_paths.resolve_layout("orb-cast", project, env=env)

        assert layout.workspace_root == project / ".state" / "anim8gen"
        assert layout.run_root == project / ".state" / "anim8gen" / "runs" / "orb-cast"
        assert layout.export_root == project / "dist" / "sprites" / "orb-cast"
        assert layout.scratch_root == Path(tmp) / "scratch-base" / "orb-cast" / "scratch"


def test_anim8gen_layout_keeps_explicit_legacy_spec_path() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        legacy_config = project / "anim8gen" / "config"
        legacy_config.mkdir(parents=True)
        legacy_spec = legacy_config / "old-run.json"
        legacy_spec.write_text("{}\n")

        layout = layout_paths.resolve_layout("old-run", project, env={})

        assert layout.legacy_spec_path == legacy_spec
        assert layout.legacy_spec_path.exists()
        assert layout.spec_path != legacy_spec


def test_anim8gen_skill_runtime_bundle_is_minimal_and_self_contained() -> None:
    skill_dir = SKILL_SCRIPT_DIR.parent
    runtime_tools = skill_dir / "runtime" / "tools"
    runtime_config = skill_dir / "runtime" / "config"

    expected_tools = {
        "align_frames.py",
        "clean_reference.py",
        "export_bundle.py",
        "export_gif.py",
        "export_webp.py",
        "make_contact_sheet.py",
        "make_preview.py",
        "render_options.py",
        "tone.py",
        "validate_sprites.py",
    }
    expected_config = {"brief.schema.json", "template.animation-spec.json"}

    assert {path.name for path in runtime_tools.iterdir() if path.is_file()} == expected_tools
    assert {path.name for path in runtime_config.iterdir() if path.is_file()} == expected_config
    assert not (runtime_tools / "export_public_demo.py").exists()
    assert not (skill_dir / "runtime" / "DEV_README.md").exists()
    assert "anim8gen/assets" not in (runtime_config / "template.animation-spec.json").read_text()


def test_repo_demo_sources_are_outside_installable_workbench() -> None:
    repo_config = REPO_ROOT / "anim8gen" / "config"
    repo_reports = REPO_ROOT / "anim8gen" / "reports"
    source_runtime_config = REPO_ROOT / "anim8gen" / "runtime" / "config"
    example_specs = REPO_ROOT / "examples" / "specs"

    expected_specs = {
        "deterministic-square-hop.json",
        "pirate-ship-kraken-cannon.json",
        "quality-cat-pounce-v2.json",
        "quality-cat-tail-swish-v4.json",
        "quality-dragon-tail-flick-v4.json",
        "quality-knight-sword-spark-v4.json",
        "sci-fi-space-station-explosion.json",
    }

    assert not tracked_paths_under(repo_config)
    assert not tracked_paths_under(repo_reports)
    assert {path.name for path in source_runtime_config.iterdir() if path.is_file()} == {
        "brief.schema.json",
        "template.animation-spec.json",
    }
    assert {path.name for path in example_specs.iterdir() if path.is_file()} == expected_specs
    assert "anim8gen/assets" not in (source_runtime_config / "template.animation-spec.json").read_text()


def test_readme_and_skill_document_new_output_contract() -> None:
    readme = (REPO_ROOT / "README.md").read_text()
    skill = (SKILL_SCRIPT_DIR.parent / "SKILL.md").read_text()

    assert "should not copy this repository's root `anim8gen/` development workbench" in readme
    assert "`.anim8gen/runs/<id>/`" in readme
    assert "`assets/anim8gen/<id>/preview.html`" in readme
    assert "`noshow` skips the preview server and does not start one" in readme
    assert "starts a local preview server" in readme
    assert "asks before starting a preview server" not in readme
    assert "showit" not in readme
    assert "showit" not in skill
    assert "API Organization Verification" in readme
    assert "--no-history" in skill
    assert "`gif` exports an animated GIF" not in readme
    assert "request includes `gif`" not in readme
    assert "request includes `gif`" not in skill
    assert "animated GIF with `python3 <skill-dir>/scripts/skill_paths.py export-gif`" in skill
    assert "cd <installed-anim8gen-skill-dir>" not in skill
    assert "--project-root <project-root>" in skill
    assert "does not include tools, schemas, manifests, retry" in readme
    assert "package reports" in readme
    assert "http://127.0.0.1:<port>/preview.html" in skill
    assert "http://127.0.0.1:<port>/<id>.html" not in skill


def test_skill_paths_resolves_bundled_runtime_tools_without_source_workbench() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        copied_skill = Path(tmp) / "skills" / "anim8gen"
        shutil.copytree(SKILL_SCRIPT_DIR.parent, copied_skill)

        result = subprocess.run(
            [
                sys.executable,
                str(copied_skill / "scripts" / "skill_paths.py"),
                "align-frames",
                "--start",
                str(project),
            ],
            check=True,
            text=True,
            capture_output=True,
        )

        resolved = Path(result.stdout.strip())
        assert resolved == copied_skill / "runtime" / "tools" / "align_frames.py"
        assert resolved.exists()
        assert not (project / "anim8gen").exists()


def test_init_package_defaults_to_hidden_workspace_without_visible_anim8gen_root() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        brief_path = Path(tmp) / "trex.brief.json"
        brief_path.write_text(json.dumps(brief()))

        subprocess.run(
            [
                sys.executable,
                str(INIT_PACKAGE_SCRIPT),
                "--brief",
                str(brief_path),
                "--project-root",
                str(project),
            ],
            check=True,
            text=True,
            capture_output=True,
        )

        run_root = project / ".anim8gen" / "runs" / "trex-roar-v1"
        spec_path = run_root / "config" / "trex-roar-v1.json"
        package_manifest_path = run_root / "manifests" / "package-manifest.json"
        accepted_manifest_path = run_root / "manifests" / "accepted-frames.json"

        assert run_root.exists()
        assert not (project / "anim8gen").exists()
        assert spec_path.exists()
        assert package_manifest_path.exists()
        assert accepted_manifest_path.exists()
        for path in [run_root / "reference", run_root / "raw", run_root / "aligned", run_root / "review"]:
            assert (path / ".gitkeep").exists()

        spec_text = spec_path.read_text()
        assert "anim8gen/assets" not in spec_text
        assert "anim8gen/config" not in spec_text
        assert "anim8gen/preview" not in spec_text
        assert "anim8gen/reports" not in spec_text

        spec = json.loads(spec_text)
        assert spec["asset"]["canonicalReference"] == ".anim8gen/runs/trex-roar-v1/reference/reference.png"
        assert spec["generation"]["candidateManifest"] == ".anim8gen/runs/trex-roar-v1/manifests/candidates.jsonl"
        assert spec["generation"]["acceptedManifest"] == ".anim8gen/runs/trex-roar-v1/manifests/accepted-frames.json"

        accepted_manifest = json.loads(accepted_manifest_path.read_text())
        assert (
            accepted_manifest["generator"]["candidateManifest"]
            == ".anim8gen/runs/trex-roar-v1/manifests/candidates.jsonl"
        )

        package_manifest = json.loads(package_manifest_path.read_text())
        assert package_manifest["runRoot"] == ".anim8gen/runs/trex-roar-v1"
        assert package_manifest["spec"] == ".anim8gen/runs/trex-roar-v1/config/trex-roar-v1.json"
        assert package_manifest["preview"] == ".anim8gen/runs/trex-roar-v1/preview/trex-roar-v1.html"
        assert package_manifest["export"] == "assets/anim8gen/trex-roar-v1"
        gitignore_text = (project / ".gitignore").read_text()
        assert ".anim8gen/" in gitignore_text
        assert "assets/anim8gen/" not in gitignore_text


def test_prepare_references_cleans_pngs_and_preserves_originals() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        source = project / "luna.png"
        image = Image.new("RGBA", (3, 1), (255, 0, 255, 0))
        image.putpixel((1, 0), (12, 34, 56, 255))
        image.save(source)
        brief_data = brief()
        brief_data["references"] = [{"path": "luna.png", "role": "canonical"}]
        brief_path = Path(tmp) / "trex.brief.json"
        brief_path.write_text(json.dumps(brief_data))

        run_command(
            [sys.executable, str(INIT_PACKAGE_SCRIPT), "--brief", str(brief_path), "--project-root", str(project)],
            cwd=REPO_ROOT,
        )
        spec_path = project / ".anim8gen" / "runs" / "trex-roar-v1" / "config" / "trex-roar-v1.json"
        manifest = prepare_references.prepare_references(spec_path, project)

        item = manifest["references"][0]
        original = project / item["storedOriginal"]
        generation = project / item["generationPath"]
        report = project / item["cleanupReport"]
        assert original.exists()
        assert generation.exists()
        assert report.exists()
        assert item["cleanupApplied"] is True
        assert Image.open(generation).convert("RGBA").getpixel((0, 0)) == (12, 34, 56, 0)
        assert "prepared the reference image" in manifest["userSummary"][0]


def test_prepare_references_no_cleanup_uses_original_reference_exactly() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        source = project / "luna.png"
        Image.new("RGBA", (1, 1), (255, 0, 255, 0)).save(source)
        brief_data = brief()
        brief_data["referenceCleanup"] = False
        brief_data["references"] = [{"path": "luna.png", "role": "canonical"}]
        brief_path = Path(tmp) / "trex.brief.json"
        brief_path.write_text(json.dumps(brief_data))

        run_command(
            [sys.executable, str(INIT_PACKAGE_SCRIPT), "--brief", str(brief_path), "--project-root", str(project)],
            cwd=REPO_ROOT,
        )
        spec_path = project / ".anim8gen" / "runs" / "trex-roar-v1" / "config" / "trex-roar-v1.json"
        result = subprocess.run(
            [
                sys.executable,
                str(PREPARE_REFERENCES_SCRIPT),
                "--spec",
                str(spec_path),
                "--project-root",
                str(project),
            ],
            check=True,
            text=True,
            capture_output=True,
        )
        manifest = json.loads(result.stdout)
        item = manifest["references"][0]

        assert item["cleanupApplied"] is False
        assert item["cleanupReport"] is None
        assert item["generationPath"] == item["storedOriginal"]
        assert manifest["userSummary"] == []


def test_init_package_generated_specs_and_manifests_have_no_new_visible_workbench_paths() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        brief_path = Path(tmp) / "trex.brief.json"
        brief_path.write_text(json.dumps(brief()))

        run_command(
            [
                sys.executable,
                str(INIT_PACKAGE_SCRIPT),
                "--brief",
                str(brief_path),
                "--project-root",
                str(project),
            ],
            cwd=project,
        )

        run_root = project / ".anim8gen" / "runs" / "trex-roar-v1"
        generated_text = "\n".join(path.read_text() for path in sorted((run_root / "config").glob("*.json")))
        generated_text += "\n".join(path.read_text() for path in sorted((run_root / "manifests").glob("*")))
        for forbidden in ["anim8gen/assets", "anim8gen/config", "anim8gen/preview", "anim8gen/reports"]:
            assert forbidden not in generated_text
        assert not (project / "anim8gen").exists()


def test_init_package_root_alias_writes_self_consistent_run_paths() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        brief_path = Path(tmp) / "orb.brief.json"
        brief_path.write_text(json.dumps(brief("orb-cast")))

        subprocess.run(
            [
                sys.executable,
                str(INIT_PACKAGE_SCRIPT),
                "--brief",
                str(brief_path),
                "--project-root",
                str(project),
                "--root",
                ".anim8gen/runs/orb-cast",
            ],
            check=True,
            text=True,
            capture_output=True,
        )

        run_root = project / ".anim8gen" / "runs" / "orb-cast"
        spec = json.loads((run_root / "config" / "orb-cast.json").read_text())
        package_manifest = json.loads((run_root / "manifests" / "package-manifest.json").read_text())

        assert spec["generation"]["candidateManifest"] == ".anim8gen/runs/orb-cast/manifests/candidates.jsonl"
        assert package_manifest["runRoot"] == ".anim8gen/runs/orb-cast"
        assert "export" not in package_manifest
        assert not (project / "anim8gen").exists()


def test_init_package_preserves_existing_project_gitignore_without_duplicate_entries() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        gitignore_path = project / ".gitignore"
        gitignore_path.write_text("node_modules/\n")
        brief_path = Path(tmp) / "trex.brief.json"
        brief_path.write_text(json.dumps(brief()))

        command = [
            sys.executable,
            str(INIT_PACKAGE_SCRIPT),
            "--brief",
            str(brief_path),
            "--project-root",
            str(project),
        ]
        subprocess.run(command, check=True, text=True, capture_output=True)
        subprocess.run(command + ["--force"], check=True, text=True, capture_output=True)

        gitignore_text = gitignore_path.read_text()
        assert "node_modules/" in gitignore_text
        assert gitignore_text.count(".anim8gen/") == 1
        assert "assets/anim8gen/" not in gitignore_text


def test_export_bundle_supports_explicit_anim8gen_results_root_without_internal_artifacts() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        run_root = project / ".anim8gen" / "runs" / "fixture"
        for path in [run_root / "config", run_root / "aligned", run_root / "gifs", run_root / "manifests", run_root / "reports"]:
            path.mkdir(parents=True)

        spec = base_spec("fixture")
        spec["generation"]["acceptedManifest"] = str(run_root / "manifests" / "accepted-frames.json")
        spec_path = run_root / "config" / "fixture.json"
        spec_path.write_text(json.dumps(spec))
        (run_root / "manifests" / "accepted-frames.json").write_text(json.dumps({"frames": []}))
        (run_root / "reports" / "fixture.validation.json").write_text(json.dumps({"frames": []}))
        for frame in spec["frames"]:
            write_frame(run_root / "aligned" / make_preview.aligned_name(frame), (20, frame["index"] * 60, 180, 255))
        export_gif.export_gif(spec, run_root / "aligned", run_root / "gifs" / "fixture.gif", fps=4, scale=1)

        out_dir = project / "anim8gen" / "fixture"
        export_bundle.export_bundle(spec_path, out_dir)

        assert (out_dir / "frames" / "frame-000.idle.png").exists()
        assert (out_dir / "preview.html").exists()
        assert (out_dir / "fixture.gif").exists()
        assert not (out_dir / "manifests").exists()
        assert not (out_dir / "reports").exists()
        assert not (out_dir / "config").exists()
        assert not (project / "anim8gen" / "tools").exists()


def test_export_bundle_requires_gif_export() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        run_root = project / ".anim8gen" / "runs" / "fixture"
        for path in [run_root / "config", run_root / "aligned", run_root / "manifests", run_root / "reports"]:
            path.mkdir(parents=True)

        spec = base_spec("fixture")
        spec_path = run_root / "config" / "fixture.json"
        spec_path.write_text(json.dumps(spec))
        (run_root / "reports" / "fixture.validation.json").write_text(json.dumps({"frames": []}))
        for frame in spec["frames"]:
            write_frame(run_root / "aligned" / make_preview.aligned_name(frame), (20, frame["index"] * 60, 180, 255))

        out_dir = project / "assets" / "anim8gen" / "fixture"
        try:
            export_bundle.export_bundle(spec_path, out_dir)
        except FileNotFoundError as exc:
            assert "missing GIF export" in str(exc)
        else:
            raise AssertionError("export_bundle should require an existing GIF")
        assert not out_dir.exists()


def test_complete_synthetic_run_uses_hidden_workspace_and_visible_bundle() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        brief_path = project / "synthetic.brief.json"
        brief_path.write_text(json.dumps(synthetic_brief()))

        run_command(
            [
                sys.executable,
                str(INIT_PACKAGE_SCRIPT),
                "--brief",
                str(brief_path),
                "--project-root",
                str(project),
            ],
            cwd=project,
        )

        animation_id = "synthetic-smoke"
        run_root = project / ".anim8gen" / "runs" / animation_id
        spec_path = run_root / "config" / f"{animation_id}.json"
        raw_dir = run_root / "raw"
        aligned_dir = run_root / "aligned"
        validation_path = run_root / "reports" / f"{animation_id}.validation.json"
        contact_sheet_path = run_root / "review" / "contact-sheet.png"
        preview_path = run_root / "preview" / f"{animation_id}.html"
        gif_path = run_root / "gifs" / f"{animation_id}.gif"
        webp_path = run_root / "webp" / f"{animation_id}.webp"
        export_dir = project / "assets" / "anim8gen" / animation_id

        run_command(
            [sys.executable, str(CREATE_SYNTHETIC_SCRIPT), "--spec", str(spec_path), "--root", str(run_root)],
            cwd=project,
        )
        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "align_frames.py"),
                "--spec",
                str(spec_path),
                "--input",
                str(raw_dir),
                "--output",
                str(aligned_dir),
            ],
            cwd=project,
        )
        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "validate_sprites.py"),
                "--spec",
                str(spec_path),
                "--frames",
                str(aligned_dir),
                "--out",
                str(validation_path),
            ],
            cwd=project,
        )
        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "make_contact_sheet.py"),
                "--spec",
                str(spec_path),
                "--raw",
                str(raw_dir),
                "--aligned",
                str(aligned_dir),
                "--validation",
                str(validation_path),
                "--out",
                str(contact_sheet_path),
            ],
            cwd=project,
        )
        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "make_preview.py"),
                "--spec",
                str(spec_path),
                "--frames",
                str(aligned_dir),
                "--validation",
                str(validation_path),
                "--out",
                str(preview_path),
            ],
            cwd=project,
        )
        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "export_gif.py"),
                "--spec",
                str(spec_path),
                "--frames",
                str(aligned_dir),
                "--out",
                str(gif_path),
            ],
            cwd=project,
        )
        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "export_webp.py"),
                "--spec",
                str(spec_path),
                "--frames",
                str(aligned_dir),
                "--out",
                str(webp_path),
            ],
            cwd=project,
        )
        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "export_bundle.py"),
                "--spec",
                str(spec_path),
                "--out",
                str(export_dir),
                "--force",
            ],
            cwd=project,
        )

        exported_preview = (export_dir / "preview.html").read_text()
        validation = json.loads(validation_path.read_text())

        assert (run_root / "manifests" / "candidates.jsonl").exists()
        assert (raw_dir / "frame-000.retry-001.png").exists()
        assert (aligned_dir / "frame-001.roar.png").exists()
        assert validation["status"] == "passed"
        assert contact_sheet_path.exists()
        assert preview_path.exists()
        assert gif_path.exists()
        assert webp_path.exists()
        assert (export_dir / "frames" / "frame-002.settle.png").exists()
        assert (export_dir / f"{animation_id}.gif").exists()
        assert (export_dir / f"{animation_id}.webp").exists()
        assert (export_dir / f"{animation_id}.gif.html").exists()
        assert (export_dir / f"{animation_id}.webp.html").exists()
        assert '"src":"frames/frame-000.idle.png"' in exported_preview
        assert f'"gifSrc":"{animation_id}.gif"' in exported_preview
        assert f'"webpSrc":"{animation_id}.webp"' in exported_preview
        assert f'"gifHref":"{animation_id}.gif.html"' in exported_preview
        assert f'"webpHref":"{animation_id}.webp.html"' in exported_preview
        assert 'id="miniWebpLink"' in exported_preview
        assert 'id="miniGifLink"' in exported_preview
        assert "Animated GIF" not in exported_preview
        assert not (export_dir / "manifests").exists()
        assert not (export_dir / "reports").exists()
        assert not (project / "anim8gen").exists()


SKILL_PATHS_SCRIPT = SKILL_SCRIPT_DIR / "skill_paths.py"


def write_imagegen2_cli(path: Path, version: str | None) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    cli = path / "generate.cjs"
    body = f'const IMAGEGEN2_VERSION = "{version}";\n' if version else "// legacy imagegen2 without a version\n"
    cli.write_text(body)
    return cli


def imagegen2_info(start: Path, home: Path, extra_env: dict[str, str] | None = None) -> dict:
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home)}
    env.update(extra_env or {})
    result = subprocess.run(
        [sys.executable, str(SKILL_PATHS_SCRIPT), "imagegen2-info", "--start", str(start)],
        check=True,
        text=True,
        capture_output=True,
        env=env,
    )
    return json.loads(result.stdout)


def register_plugin(config_dir: Path, marketplace: str, version: str, skill_rel: str = "imagegen2") -> Path:
    install_path = config_dir / "plugins" / "cache" / marketplace / "imagegen2" / version
    cli = write_imagegen2_cli(install_path / skill_rel, version)
    registry = config_dir / "plugins" / "installed_plugins.json"
    data = json.loads(registry.read_text()) if registry.exists() else {"version": 2, "plugins": {}}
    data["plugins"].setdefault(f"imagegen2@{marketplace}", []).append(
        {"scope": "user", "installPath": str(install_path), "version": version}
    )
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps(data))
    return cli


def test_imagegen2_plugin_install_beats_stale_user_skill() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        project = Path(tmp) / "work" / "client"
        project.mkdir(parents=True)
        write_imagegen2_cli(home / ".claude" / "skills" / "imagegen2", None)
        register_plugin(home / ".claude", "imagegen2", "2026.10.10")
        newest = register_plugin(home / ".claude", "imagegen2", "2026.10.11")

        info = imagegen2_info(project, home)

        assert info["source"] == "Claude Code plugin"
        assert Path(info["path"]) == newest
        assert info["version"] == "2026.10.11"
        assert info["nativeAlpha"] is True
        assert info["defaultSegmentation"] == "native-alpha"


def test_imagegen2_plugin_found_in_repo_rooted_install_layout() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        project = Path(tmp) / "work" / "client"
        project.mkdir(parents=True)
        cli = register_plugin(home / ".claude", "imagegen2", "2026.10.11", "skills/imagegen2")

        info = imagegen2_info(project, home)

        assert info["source"] == "Claude Code plugin"
        assert Path(info["path"]) == cli


def test_imagegen2_plugin_found_through_claude_config_dir_and_cache_fallback() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        config_dir = Path(tmp) / "custom-claude"
        project = Path(tmp) / "work" / "client"
        project.mkdir(parents=True)
        cache = config_dir / "plugins" / "cache" / "imagegen2" / "imagegen2"
        write_imagegen2_cli(cache / "2026.10.10" / "skills" / "imagegen2", "2026.10.10")
        cli = write_imagegen2_cli(cache / "2026.10.11" / "imagegen2", "2026.10.11")

        info = imagegen2_info(project, home, {"CLAUDE_CONFIG_DIR": str(config_dir)})

        assert Path(info["path"]) == cli
        assert info["source"] == "Claude Code plugin"
        assert info["version"] == "2026.10.11"


def test_imagegen2_cache_fallback_picks_newest_version_in_either_layout() -> None:
    for newer_rel, older_rel in (("skills/imagegen2", "imagegen2"), ("imagegen2", "skills/imagegen2")):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            config_dir = Path(tmp) / "custom-claude"
            project = Path(tmp) / "work" / "client"
            project.mkdir(parents=True)
            cache = config_dir / "plugins" / "cache" / "imagegen2" / "imagegen2"
            write_imagegen2_cli(cache / "2026.10.11" / older_rel, "2026.10.11")
            newest = write_imagegen2_cli(cache / "2026.10.12" / newer_rel, "2026.10.12")

            info = imagegen2_info(project, home, {"CLAUDE_CONFIG_DIR": str(config_dir)})

            assert Path(info["path"]) == newest, newer_rel
            assert info["version"] == "2026.10.12"


def test_imagegen2_project_skill_and_override_take_priority() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        project = Path(tmp) / "work" / "client"
        project.mkdir(parents=True)
        register_plugin(home / ".claude", "imagegen2", "2026.10.11")
        project_cli = write_imagegen2_cli(project / ".claude" / "skills" / "imagegen2", "2026.10.11")
        override = write_imagegen2_cli(Path(tmp) / "custom", "2026.10.11")

        assert Path(imagegen2_info(project, home)["path"]) == project_cli
        info = imagegen2_info(project, home, {"IMAGEGEN2_CLI": str(override)})
        assert Path(info["path"]) == override
        assert info["source"] == "IMAGEGEN2_CLI"


def test_legacy_imagegen2_defaults_to_chroma_key() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        project = Path(tmp) / "work" / "client"
        project.mkdir(parents=True)
        write_imagegen2_cli(home / ".codex" / "skills" / "imagegen2", None)

        info = imagegen2_info(project, home)

        assert info["source"] == "user skill"
        assert info["version"] is None
        assert info["nativeAlpha"] is False
        assert info["defaultSegmentation"] == "chroma-key"


def test_missing_imagegen2_fails_clearly() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        project = Path(tmp) / "work" / "client"
        project.mkdir(parents=True)
        result = subprocess.run(
            [sys.executable, str(SKILL_PATHS_SCRIPT), "imagegen2-info", "--start", str(project)],
            text=True,
            capture_output=True,
            env={"PATH": os.environ.get("PATH", ""), "HOME": str(home)},
        )
        assert result.returncode != 0
        assert "could not find imagegen2" in result.stderr


def test_imagegen2_is_not_vendored() -> None:
    # .claude-plugin holds the plugin manifest (the plugin is rooted here).
    skills = {path.name for path in (REPO_ROOT / ".codex" / "skills").iterdir() if path.is_dir()}
    assert skills == {"anim8gen", ".claude-plugin"}


def test_native_alpha_keeps_key_colored_subject_pixels() -> None:
    spec = {"segmentation": {"strategy": "native-alpha", "alphaThreshold": 8, "chromaKey": "#ff00ff"}}
    assert align_frames.is_visible((230, 35, 225, 255), spec)
    assert align_frames.is_visible((255, 0, 255, 40), spec)
    assert not align_frames.is_visible((255, 0, 255, 8), spec)


def test_init_package_segmentation_defaults_and_overrides() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        for animation_id, segmentation, trait in [
            ("native-default", None, "isolated on a transparent background"),
            ("keyed", "chroma-key", "solid chroma-key background"),
        ]:
            data = brief(animation_id)
            if segmentation:
                data["segmentation"] = segmentation
            brief_path = project / f"{animation_id}.brief.json"
            brief_path.write_text(json.dumps(data))
            run_command(
                [sys.executable, str(INIT_PACKAGE_SCRIPT), "--brief", str(brief_path), "--project-root", str(project)],
                cwd=project,
            )
            spec = json.loads((project / ".anim8gen" / "runs" / animation_id / "config" / f"{animation_id}.json").read_text())
            assert spec["segmentation"]["strategy"] == (segmentation or "native-alpha")
            assert trait in spec["asset"]["promptTraits"]
            assert spec["generation"]["anim8genVersion"] == skill_paths.ANIM8GEN_VERSION

        bad = brief("bad-seg")
        bad["segmentation"] = "green-screen"
        brief_path = project / "bad.brief.json"
        brief_path.write_text(json.dumps(bad))
        result = subprocess.run(
            [sys.executable, str(INIT_PACKAGE_SCRIPT), "--brief", str(brief_path), "--project-root", str(project)],
            cwd=project,
            text=True,
            capture_output=True,
        )
        assert result.returncode != 0
        assert "brief.segmentation" in result.stderr


def test_synthetic_chroma_key_run_still_aligns() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        animation_id = "keyed-smoke"
        data = synthetic_brief(animation_id)
        data["segmentation"] = "chroma-key"
        brief_path = project / "keyed.brief.json"
        brief_path.write_text(json.dumps(data))
        run_command(
            [sys.executable, str(INIT_PACKAGE_SCRIPT), "--brief", str(brief_path), "--project-root", str(project)],
            cwd=project,
        )
        run_root = project / ".anim8gen" / "runs" / animation_id
        spec_path = run_root / "config" / f"{animation_id}.json"
        run_command(
            [sys.executable, str(CREATE_SYNTHETIC_SCRIPT), "--spec", str(spec_path), "--root", str(run_root)],
            cwd=project,
        )
        with Image.open(run_root / "raw" / "frame-000.retry-001.png") as raw:
            assert raw.convert("RGBA").getpixel((0, 0)) == (255, 0, 255, 255)
        run_command(
            [
                sys.executable,
                str(RUNTIME_TOOLS_DIR / "align_frames.py"),
                "--spec",
                str(spec_path),
                "--input",
                str(run_root / "raw"),
                "--output",
                str(run_root / "aligned"),
            ],
            cwd=project,
        )
        aligned = sorted((run_root / "aligned").glob("frame-*.png"))
        assert len(aligned) == 3
        for path in aligned:
            with Image.open(path) as image:
                rgba = image.convert("RGBA")
                assert rgba.getpixel((0, 0))[3] == 0
                assert not any(
                    a > 0 and r > 200 and g < 60 and b > 200 for r, g, b, a in rgba.get_flattened_data()
                )


def test_synthetic_native_alpha_frames_are_transparent() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        animation_id = "native-smoke"
        brief_path = project / "native.brief.json"
        brief_path.write_text(json.dumps(synthetic_brief(animation_id)))
        run_command(
            [sys.executable, str(INIT_PACKAGE_SCRIPT), "--brief", str(brief_path), "--project-root", str(project)],
            cwd=project,
        )
        run_root = project / ".anim8gen" / "runs" / animation_id
        spec_path = run_root / "config" / f"{animation_id}.json"
        run_command(
            [sys.executable, str(CREATE_SYNTHETIC_SCRIPT), "--spec", str(spec_path), "--root", str(run_root)],
            cwd=project,
        )
        with Image.open(run_root / "raw" / "frame-000.retry-001.png") as raw:
            assert raw.convert("RGBA").getpixel((0, 0)) == (0, 0, 0, 0)


def test_version_is_consistent_across_plugin_changelog_and_templates() -> None:
    version = skill_paths.ANIM8GEN_VERSION
    plugin = json.loads((REPO_ROOT / ".codex" / "skills" / ".claude-plugin" / "plugin.json").read_text())
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text()
    first_heading = re.search(r"^## v(\S+)", changelog, flags=re.M)
    templates = [
        REPO_ROOT / ".codex" / "skills" / "anim8gen" / "runtime" / "config" / "template.animation-spec.json",
        REPO_ROOT / "anim8gen" / "runtime" / "config" / "template.animation-spec.json",
    ]

    assert re.fullmatch(r"\d{4}\.\d{1,2}\.\d{1,2}(\.\d+)?", version)
    assert plugin["version"] == version
    assert first_heading and first_heading.group(1) == version
    for template in templates:
        assert json.loads(template.read_text())["generation"]["anim8genVersion"] == version
    result = subprocess.run(
        [sys.executable, str(SKILL_PATHS_SCRIPT), "version"], check=True, text=True, capture_output=True
    )
    assert result.stdout.strip() == version


def test_plugin_manifest_points_at_skill_and_depends_on_imagegen2() -> None:
    plugin_root = REPO_ROOT / ".codex" / "skills"
    plugin = json.loads((plugin_root / ".claude-plugin" / "plugin.json").read_text())
    marketplace = json.loads((REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text())

    assert plugin["name"] == "anim8gen"
    # The plugin is rooted at .codex/skills, so an install copies only the skill.
    assert [entry["source"] for entry in marketplace["plugins"]] == ["./.codex/skills"]
    assert plugin["skills"] == "./anim8gen"
    assert (plugin_root / plugin["skills"] / "SKILL.md").is_file()
    assert not (REPO_ROOT / ".claude-plugin" / "plugin.json").exists()
    # Installs copy only the plugin root, so the license has to live there too.
    assert (plugin_root / "LICENSE").read_text() == (REPO_ROOT / "LICENSE").read_text()
    assert marketplace["name"] == "anim8gen"
    assert [entry["name"] for entry in marketplace["plugins"]] == ["anim8gen"]
    # The imagegen2 dependency lives in the marketplace entry, not plugin.json,
    # so each marketplace that lists anim8gen says where imagegen2 comes from:
    # here, imagegen2's own marketplace; in gamegen's, gamegen's copy.
    assert "dependencies" not in plugin
    assert marketplace["plugins"][0]["dependencies"] == [{"name": "imagegen2", "marketplace": "imagegen2"}]
    assert "imagegen2" in marketplace["allowCrossMarketplaceDependenciesOn"]


def test_workbench_copies_match_skill_runtime() -> None:
    skill_runtime = REPO_ROOT / ".codex" / "skills" / "anim8gen" / "runtime"
    for name in ("brief.schema.json", "template.animation-spec.json"):
        assert (skill_runtime / "config" / name).read_text() == (REPO_ROOT / "anim8gen" / "runtime" / "config" / name).read_text()
    for path in (skill_runtime / "tools").glob("*.py"):
        assert path.read_text() == (TOOLS_DIR / path.name).read_text(), path.name


def test_imagegen2_info_honors_project_model_pin() -> None:
    real_cli = next(
        (
            path
            for path in [
                Path(os.environ.get("ANIM8GEN_TEST_IMAGEGEN2_CLI", "")),
                REPO_ROOT.parent / "imagegen2" / "cli" / "generate.cjs",
                REPO_ROOT.parent / "cli" / "generate.cjs",
            ]
            if path.is_file() and "IMAGEGEN2_VERSION" in path.read_text()
        ),
        None,
    )
    if real_cli is None or shutil.which("node") is None:
        print("SKIP test_imagegen2_info_honors_project_model_pin (no imagegen2 checkout or node)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        project = Path(tmp) / "work" / "client"
        project.mkdir(parents=True)
        env = {"IMAGEGEN2_CLI": str(real_cli)}

        info = imagegen2_info(project, home, env)
        assert info["nativeAlpha"] is True
        assert info["model"].startswith(("gpt-image-2.5", "gpt-image-2.6"))

        (project / ".env").write_text("IMAGEGEN2_MODEL=gpt-image-2\n")
        info = imagegen2_info(project, home, env)
        assert info["nativeAlpha"] is False
        assert info["defaultSegmentation"] == "chroma-key"
        assert info["model"] == "gpt-image-2"
        assert "gpt-image-2" in info["detail"]


def test_missing_imagegen2_cli_override_is_an_error() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        project = Path(tmp) / "work" / "client"
        project.mkdir(parents=True)
        register_plugin(home / ".claude", "imagegen2", "2026.10.11")
        result = subprocess.run(
            [sys.executable, str(SKILL_PATHS_SCRIPT), "imagegen2-info", "--start", str(project)],
            text=True,
            capture_output=True,
            env={"PATH": os.environ.get("PATH", ""), "HOME": str(home), "IMAGEGEN2_CLI": str(Path(tmp) / "nope.cjs")},
        )
        assert result.returncode != 0
        assert "IMAGEGEN2_CLI points to a missing file" in result.stderr


def test_init_package_rejects_missing_imagegen2_cli_override() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        brief_path = project / "b.brief.json"
        brief_path.write_text(json.dumps(brief("override-missing")))
        result = subprocess.run(
            [sys.executable, str(INIT_PACKAGE_SCRIPT), "--brief", str(brief_path), "--project-root", str(project)],
            cwd=project,
            text=True,
            capture_output=True,
            env={**os.environ, "IMAGEGEN2_CLI": str(Path(tmp) / "missing.cjs")},
        )
        assert result.returncode != 0
        assert "IMAGEGEN2_CLI points to a missing file" in result.stderr


def test_project_skill_found_when_home_is_inside_project() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        home = project / ".home"
        home.mkdir(parents=True)
        register_plugin(home / ".claude", "imagegen2", "2026.10.11")
        project_cli = write_imagegen2_cli(project / ".claude" / "skills" / "imagegen2", "2026.10.11")

        assert Path(imagegen2_info(project, home)["path"]) == project_cli


def test_project_scoped_plugin_install_only_applies_to_its_project() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        project = Path(tmp) / "work" / "client"
        other = Path(tmp) / "work" / "other"
        project.mkdir(parents=True)
        other.mkdir(parents=True)
        config = home / ".claude"
        user_cli = register_plugin(config, "imagegen2", "2026.10.11")
        registry = config / "plugins" / "installed_plugins.json"
        data = json.loads(registry.read_text())
        scoped_path = config / "plugins" / "cache" / "imagegen2" / "imagegen2" / "2026.10.12"
        scoped_cli = write_imagegen2_cli(scoped_path / "skills" / "imagegen2", "2026.10.12")
        data["plugins"]["imagegen2@imagegen2"].append(
            {"scope": "project", "projectPath": str(other), "installPath": str(scoped_path), "version": "2026.10.12"}
        )
        registry.write_text(json.dumps(data))

        assert Path(imagegen2_info(project, home)["path"]) == user_cli
        assert Path(imagegen2_info(other, home)["path"]) == scoped_cli


def test_registered_plugin_beats_orphaned_newer_cache_folder() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        project = Path(tmp) / "work" / "client"
        project.mkdir(parents=True)
        registered = register_plugin(home / ".claude", "imagegen2", "2026.10.11")
        write_imagegen2_cli(
            home / ".claude" / "plugins" / "cache" / "imagegen2" / "imagegen2" / "2026.12.1" / "skills" / "imagegen2",
            "2026.12.1",
        )

        assert Path(imagegen2_info(project, home)["path"]) == registered


def test_native_alpha_alignment_keeps_detached_effects() -> None:
    spec = {
        "segmentation": {"strategy": "native-alpha", "alphaThreshold": 8},
    }
    width, height = 40, 20
    mask = [False] * (width * height)
    for y in range(5, 15):
        for x in range(2, 12):
            mask[y * width + x] = True
    for y in range(8, 13):
        for x in range(25, 30):
            mask[y * width + x] = True
    mask[2 * width + 35] = True

    body, sprite = align_frames.segment(mask, width, height, spec)
    assert sum(body) == 100
    assert sum(sprite) == 125
    assert not sprite[2 * width + 35]

    chroma_spec = {"segmentation": {"strategy": "chroma-key", "alphaThreshold": 8}}
    body, sprite = align_frames.segment(mask, width, height, chroma_spec)
    assert sum(sprite) == 100


def test_prepare_references_keeps_key_colored_pixels_for_native_alpha() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "client"
        project.mkdir()
        reference = project / "wizard.png"
        image = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        for x in range(8, 24):
            for y in range(8, 24):
                image.putpixel((x, y), (255, 0, 255, 255) if x < 12 else (40, 90, 200, 255))
        image.save(reference)
        data = brief("magenta-wizard")
        data["segmentation"] = "native-alpha"
        data["references"] = [{"path": str(reference), "role": "canonical"}]
        brief_path = project / "wizard.brief.json"
        brief_path.write_text(json.dumps(data))
        run_command(
            [sys.executable, str(INIT_PACKAGE_SCRIPT), "--brief", str(brief_path), "--project-root", str(project)],
            cwd=project,
        )
        spec_path = project / ".anim8gen" / "runs" / "magenta-wizard" / "config" / "magenta-wizard.json"
        manifest = prepare_references.prepare_references(spec_path, project)

        prepared = project / manifest["references"][0]["generationPath"]
        with Image.open(prepared) as cleaned:
            assert cleaned.convert("RGBA").getpixel((9, 9)) == (255, 0, 255, 255)
        assert manifest["selectedChromaKey"] is None


def test_runtime_tools_run_on_pillow_without_get_flattened_data() -> None:
    # get_flattened_data() is Pillow 12.1+; older Pillow only has getdata().
    for path in RUNTIME_TOOLS_DIR.glob("*.py"):
        if path.name != "render_options.py":
            text = path.read_text()
            assert ".get_flattened_data(" not in text, path.name
            assert ".getdata(" not in text, path.name
    image = Image.new("RGBA", (2, 1), (10, 20, 30, 255))
    saved = Image.Image.get_flattened_data
    try:
        del Image.Image.get_flattened_data
        assert list(render_options.pixel_data(image)) == [(10, 20, 30, 255)] * 2
        assert clean_reference.choose_chroma_key(image).startswith("#")
    finally:
        Image.Image.get_flattened_data = saved


def test_align_frames_uses_accepted_retry_and_reuse_source() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw_dir = root / "raw"
        manifests = root / "manifests"
        raw_dir.mkdir()
        manifests.mkdir()
        for name in ("frame-000.retry-001.png", "frame-001.retry-001.png", "frame-001.retry-002.png", "frame-002.retry-001.png", "frame-002.retry-002.png"):
            write_frame(raw_dir / name, (200, 80, 60, 255))
        records = [
            {"frameIndex": 0, "retry": 1, "outputPath": str(raw_dir / "frame-000.retry-001.png"), "reviewStatus": "accepted"},
            {"frameIndex": 1, "retry": 1, "outputPath": str(raw_dir / "frame-001.retry-001.png"), "reviewStatus": "rejected-pose"},
            {"frameIndex": 1, "retry": 2, "outputPath": str(raw_dir / "frame-001.retry-002.png"), "reviewStatus": "accepted-with-warning"},
        ]
        (manifests / "candidates.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records))
        (manifests / "accepted-frames.json").write_text(json.dumps({"frames": []}))
        spec = {
            "generation": {
                "candidateManifest": str(manifests / "candidates.jsonl"),
                "acceptedManifest": str(manifests / "accepted-frames.json"),
            },
            "frames": [
                {"index": 0, "label": "idle"},
                {"index": 1, "label": "hop"},
                {"index": 2, "label": "land"},
                {"index": 3, "label": "idle-again", "reuseFrame": 0},
            ],
        }

        sources = align_frames.frame_sources(spec, raw_dir)

        assert sources[1] == raw_dir / "frame-001.retry-002.png"
        assert sources[2] == raw_dir / "frame-002.retry-002.png"
        assert sources[3] == raw_dir / "frame-000.retry-001.png"


def test_reuse_frame_follows_retried_source_frame() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw_dir = root / "raw"
        manifests = root / "manifests"
        raw_dir.mkdir()
        manifests.mkdir()
        for name in ("frame-000.retry-001.png", "frame-000.retry-002.png", "frame-001.retry-001.png"):
            write_frame(raw_dir / name, (200, 80, 60, 255))
        old, new, hop = (str(raw_dir / name) for name in ("frame-000.retry-001.png", "frame-000.retry-002.png", "frame-001.retry-001.png"))
        records = [
            {"frameIndex": 0, "retry": 1, "outputPath": old, "reviewStatus": "accepted"},
            {"frameIndex": 1, "retry": 1, "outputPath": hop, "reviewStatus": "accepted"},
            {"frameIndex": 2, "retry": 1, "outputPath": old, "reviewStatus": "accepted"},
            {"frameIndex": 0, "retry": 1, "outputPath": old, "reviewStatus": "rejected-pose"},
            {"frameIndex": 0, "retry": 2, "outputPath": new, "reviewStatus": "accepted"},
        ]
        (manifests / "candidates.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records))
        accepted = manifests / "accepted-frames.json"
        spec = {
            "generation": {"candidateManifest": str(manifests / "candidates.jsonl"), "acceptedManifest": str(accepted)},
            "frames": [
                {"index": 0, "label": "idle"},
                {"index": 1, "label": "hop"},
                {"index": 2, "label": "idle-again", "reuseFrame": 0},
            ],
        }

        # Frame 0 was retried; only its own entries were updated.
        accepted.write_text(json.dumps({"frames": [{"index": 0, "raw": new}, {"index": 1, "raw": hop}, {"index": 2, "raw": old}]}))
        assert align_frames.frame_sources(spec, raw_dir)[2] == Path(new)
        accepted.write_text(json.dumps({"frames": []}))
        assert align_frames.frame_sources(spec, raw_dir)[2] == Path(new)


def test_export_bundle_exports_raw_sources_from_candidates_manifest() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp)
        run_root = project / ".anim8gen" / "runs" / "fixture"
        for path in [run_root / "config", run_root / "aligned", run_root / "gifs", run_root / "raw", run_root / "manifests"]:
            path.mkdir(parents=True)

        spec = base_spec("fixture")
        spec["generation"]["acceptedManifest"] = str(run_root / "manifests" / "accepted-frames.json")
        spec["generation"]["candidateManifest"] = str(run_root / "manifests" / "candidates.jsonl")
        spec_path = run_root / "config" / "fixture.json"
        spec_path.write_text(json.dumps(spec))
        for frame in spec["frames"]:
            write_frame(run_root / "aligned" / make_preview.aligned_name(frame), (0, 0, 255, 255))
        for name in ("frame-000.retry-001.png", "frame-001.retry-001.png", "frame-001.retry-002.png"):
            write_frame(run_root / "raw" / name, (255, 0, 0, 255))
        # init_package leaves accepted-frames.json empty; the review lives in candidates.jsonl.
        (run_root / "manifests" / "accepted-frames.json").write_text(json.dumps({"frames": []}))
        records = [
            {"frameIndex": 0, "retry": 1, "outputPath": str(run_root / "raw" / "frame-000.retry-001.png"), "reviewStatus": "accepted"},
            {"frameIndex": 1, "retry": 1, "outputPath": str(run_root / "raw" / "frame-001.retry-001.png"), "reviewStatus": "accepted"},
            {"frameIndex": 1, "retry": 2, "outputPath": str(run_root / "raw" / "frame-001.retry-002.png"), "reviewStatus": "rejected-pose"},
        ]
        (run_root / "manifests" / "candidates.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records))
        export_gif.export_gif(spec, run_root / "aligned", run_root / "gifs" / "fixture.gif", fps=4, scale=1)

        out_dir = project / "assets" / "anim8gen" / "fixture"
        result = export_bundle.export_bundle(spec_path, out_dir, raw_policy="always")

        assert result["rawFrames"] == 3
        sources = export_bundle.accepted_raw_sources(spec, run_root)
        assert sources[1] == run_root / "raw" / "frame-001.retry-001.png"
        assert sources[2] == run_root / "raw" / "frame-000.retry-001.png"


def test_center_anchored_alignment_keeps_lopsided_sprite_inside_canvas() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw_dir = root / "raw"
        out_dir = root / "aligned"
        manifests = root / "manifests"
        raw_dir.mkdir()
        manifests.mkdir()
        for index, tongue_top in enumerate((40, 20)):
            source = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
            for y in range(160, 231):
                for x in range(80, 177):
                    source.putpixel((x, y), (255, 120, 0, 255))
            for y in range(tongue_top, 160):
                for x in range(124, 133):
                    source.putpixel((x, y), (255, 220, 0, 255))
            source.save(raw_dir / f"frame-{index:03d}.retry-001.png")
        spec = {
            "id": "flame",
            "asset": {"style": "pixel art"},
            "render": {"canvas": [128, 128]},
            "segmentation": {"strategy": "native-alpha", "alphaThreshold": 8},
            "alignment": {"defaultAnchor": "body_center", "floorY": 112},
            "generation": {"candidateManifest": str(manifests / "candidates.jsonl")},
            "frames": [
                {"index": 0, "label": "low", "pose": "low", "anchor": "body_center"},
                {"index": 1, "label": "high", "pose": "high", "anchor": "body_center"},
            ],
        }
        spec_path = root / "spec.json"
        spec_path.write_text(json.dumps(spec))

        run_command(
            [sys.executable, str(RUNTIME_TOOLS_DIR / "align_frames.py"), "--spec", str(spec_path), "--input", str(raw_dir), "--output", str(out_dir)],
            cwd=REPO_ROOT,
        )

        metrics = json.loads((manifests / "alignment-metrics.json").read_text())
        for frame in metrics["frames"]:
            min_x, min_y, max_x, max_y = frame["alignedBBox"]
            assert min_y >= 8 and max_y <= 128 - 4 - 1, frame["alignedBBox"]
            assert frame["alignedBBox"][3] - frame["alignedBBox"][1] + 1 == frame["scaledSize"][1]


def align_two_frame_sprites(
    drawings: list[list[tuple[int, int, int, int]]], anchor: str | list[str], alignment: dict | None = None
) -> dict:
    """Align 256px native-alpha frames made of filled boxes onto a 128px canvas; return metrics."""
    anchors = [anchor] * len(drawings) if isinstance(anchor, str) else anchor
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw_dir = root / "raw"
        manifests = root / "manifests"
        raw_dir.mkdir()
        manifests.mkdir()
        frames = []
        for index, boxes in enumerate(drawings):
            source = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
            for left, top, right, bottom in boxes:
                source.paste((255, 120, 0, 255), (left, top, right + 1, bottom + 1))
            source.save(raw_dir / f"frame-{index:03d}.retry-001.png")
            frames.append({"index": index, "label": f"f{index}", "pose": "p", "anchor": anchors[index]})
        spec = {
            "id": "extent",
            "asset": {"style": "pixel art"},
            "render": {"canvas": [128, 128]},
            "segmentation": {"strategy": "native-alpha", "alphaThreshold": 8},
            "alignment": {"defaultAnchor": anchors[0], "floorY": 112, **(alignment or {})},
            "generation": {"candidateManifest": str(manifests / "candidates.jsonl")},
            "frames": frames,
        }
        spec_path = root / "spec.json"
        spec_path.write_text(json.dumps(spec))
        run_command(
            [sys.executable, str(RUNTIME_TOOLS_DIR / "align_frames.py"), "--spec", str(spec_path), "--input", str(raw_dir), "--output", str(root / "aligned")],
            cwd=REPO_ROOT,
        )
        return json.loads((manifests / "alignment-metrics.json").read_text())


def test_extent_limited_alignment_does_not_clip_on_float_rounding() -> None:
    # One frame reaches far up, the other far down (and left/right), so the
    # extent limit sets the scale and the target range is a single point.
    # Float rounding used to put its ends out of order, skip the clamp, and
    # crop the sprite at the canvas edge.
    vertical = align_two_frame_sprites(
        [[(100, 110, 156, 150), (126, 5, 130, 151)], [(100, 110, 156, 150), (126, 110, 130, 200)]],
        "body_center",
    )
    horizontal = align_two_frame_sprites(
        [[(110, 100, 150, 180), (10, 120, 151, 124)], [(110, 100, 150, 180), (110, 120, 190, 124)]],
        "body_bottom_center",
    )
    for metrics in (vertical, horizontal):
        for frame in metrics["frames"]:
            min_x, min_y, max_x, max_y = frame["alignedBBox"]
            assert min_x >= 7 and max_x <= 128 - 8, frame
            assert min_y >= 7 and max_y <= 128 - 4, frame
            assert [max_x - min_x + 1, max_y - min_y + 1] == frame["scaledSize"], frame


def assert_inside_padding(metrics: dict) -> None:
    for frame in metrics["frames"]:
        min_x, min_y, max_x, max_y = frame["alignedBBox"]
        assert min_x >= 7 and max_x <= 128 - 8, frame
        assert min_y >= 7 and max_y <= 128 - 4, frame
        assert [max_x - min_x + 1, max_y - min_y + 1] == frame["scaledSize"], frame


def test_head_center_alignment_fills_the_canvas() -> None:
    # A talking-head bust: head on top, shoulders below. head_center used to
    # put the head on floorY and shrink the bust to fit the 12px under it,
    # leaving a 10x15 speck at the bottom of a 128px canvas.
    bust = [(88, 30, 168, 120), (60, 120, 196, 230)]
    metrics = align_two_frame_sprites([bust, bust + [(118, 95, 138, 101)]], "head_center")
    assert metrics["scale"] > 0.5, metrics["scale"]
    assert_inside_padding(metrics)
    for frame in metrics["frames"]:
        assert frame["scaledSize"][1] >= 100, frame


def test_mixed_floor_and_center_anchors_keep_full_size_and_fit() -> None:
    # A standing frame on feet_center and an airborne frame on body_center.
    # The centred frame used to be sized against floorY, which shrank every
    # frame to about a sixth of the canvas.
    standing = [(96, 40, 160, 100), (104, 100, 152, 230)]
    airborne = [(90, 60, 166, 140), (110, 140, 146, 200)]
    metrics = align_two_frame_sprites([standing, airborne, standing], ["feet_center", "body_center", "feet_center"])
    assert metrics["scale"] > 0.5, metrics["scale"]
    assert_inside_padding(metrics)
    standing_frame = metrics["frames"][0]
    assert standing_frame["alignedBBox"][3] in (111, 112), standing_frame
    assert standing_frame["scaledSize"][1] >= 100, standing_frame


def test_unstabilized_anchor_x_does_not_clip_reaching_frames() -> None:
    # stabilizeAnchorX=false, a sword swung far left then far right. Each
    # frame is placed by its own feet, so the shared target x needs room for
    # the widest reach on both sides; frames used to lose 40+ px at the edge.
    body = (118, 100, 138, 220)
    metrics = align_two_frame_sprites(
        [[body, (10, 140, 118, 146)], [body, (138, 140, 246, 146)]],
        "feet_center",
        {"stabilizeAnchorX": False},
    )
    assert_inside_padding(metrics)


def shaded_sprite(path: Path, shift: tuple[int, int, int] = (0, 0, 0), size: int = 48) -> None:
    """A soft-edged body with two colours and a dark outline, every channel moved by shift."""
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    for y in range(4, size - 4):
        for x in range(8, size - 8):
            edge = x in (8, size - 9) or y in (4, size - 5)
            base = (40, 28, 20) if edge or (x + y) % 9 == 0 else (180, 120 + y, 60) if y < size // 2 else (90 + x, 80, 50)
            color = tuple(min(255, max(0, value + moved)) for value, moved in zip(base, shift))
            image.putpixel((x, y), (*color, 120 if edge else 255))
    image.save(path)


def tone_run(root: Path, shifts: list[tuple[int, int, int]], changes: dict | None = None, match_tone: object = False) -> tuple[dict, str, dict]:
    """Align and validate frames shifted in tone; returns the report, what was printed, and the alignment metrics."""
    raw, aligned, manifests = root / "raw", root / "aligned", root / "manifests"
    for folder in (raw, aligned, manifests):
        folder.mkdir(exist_ok=True)
    frames = [{"index": i, "label": f"f{i}", "pose": "sit", "anchor": "body_bottom_center"} for i in range(len(shifts))]
    for i, shift in enumerate(shifts):
        shaded_sprite(raw / f"frame-{i:03d}.retry-001.png", shift)
    spec = json.loads((SKILL_SCRIPT_DIR.parent / "runtime" / "config" / "template.animation-spec.json").read_text())
    spec["frames"] = frames
    spec["generation"].update(candidateManifest=str(manifests / "candidates.jsonl"), acceptedManifest=str(manifests / "accepted-frames.json"))
    spec["validation"].update(changes or {})
    spec["render"]["matchTone"] = match_tone
    spec_path, report = root / "spec.json", root / "report.json"
    spec_path.write_text(json.dumps(spec))
    run_command([sys.executable, str(RUNTIME_TOOLS_DIR / "align_frames.py"), "--spec", str(spec_path), "--input", str(raw), "--output", str(aligned)], cwd=root)
    result = run_command([sys.executable, str(RUNTIME_TOOLS_DIR / "validate_sprites.py"), "--spec", str(spec_path), "--frames", str(aligned), "--out", str(report)], cwd=root)
    return json.loads(report.read_text()), result.stdout, json.loads((manifests / "alignment-metrics.json").read_text())


def tone_metrics(report: dict) -> list[tuple[int, str]]:
    found = [(item["frameIndex"], warning["metric"]) for item in report["frameWarnings"] for warning in item["warnings"]]
    found += [(item["from"], warning["metric"]) for item in report["comparisons"] for warning in item["warnings"]]
    return sorted(item for item in found if item[1] in tone.DEFAULT_LIMITS)


def test_tone_check_flags_a_frame_that_would_flicker() -> None:
    # Brightness 7 levels off, a frame 3 levels off (fine), and one of the same brightness but another tint.
    with tempfile.TemporaryDirectory() as tmp:
        report, printed, _ = tone_run(Path(tmp), [(0, 0, 0), (7, 7, 7), (3, 3, 3), (26, -9, 13)])
    assert tone_metrics(report) == [(0, "neighborBrightnessShiftLevels"), (1, "brightnessShiftLevels"), (3, "tintShiftLevels")], tone_metrics(report)
    assert 6.5 < report["frames"][1]["brightnessShiftLevels"] < 7.5
    assert "frame 001 f1: brightness +7.0" in printed and "may flicker" in printed
    # The old check, 15 % against the neighbor, let all of these pass.
    assert max(item["metrics"]["meanLuminanceShiftPct"] for item in report["comparisons"]) < 15


def test_tone_check_catches_frames_off_both_ways() -> None:
    # Each is within 4 levels of the first frame, but they swing 7 between them.
    with tempfile.TemporaryDirectory() as tmp:
        report, _, _ = tone_run(Path(tmp), [(0, 0, 0), (4, 3, 4), (-3, -4, -3)])
    assert tone_metrics(report) == [(1, "neighborBrightnessShiftLevels")], tone_metrics(report)


def test_tone_check_leaves_a_flash_alone() -> None:
    shifts = [(0, 0, 0), (40, 40, 10), (0, 0, 0)]
    for ignored in (["brightnessShiftLevels", "tintShiftLevels"], ["meanLuminanceShiftPct", "dominantHueShiftDegrees"]):
        phase = {"motionPhases": [{"name": "muzzle", "frames": [1], "ignoredWarnings": ignored}]}
        with tempfile.TemporaryDirectory() as tmp:
            report, _, metrics = tone_run(Path(tmp), shifts, phase, match_tone=True)
        assert tone_metrics(report) == [], (ignored, tone_metrics(report))
        assert metrics["toneMatchedFrames"] == []


def test_tone_check_finds_a_flash_inside_a_longer_phase() -> None:
    phases = [{"name": "attack", "frames": [1, 2]}, {"name": "flash", "frames": [2], "ignoredWarnings": ["brightnessShiftLevels", "tintShiftLevels"]}]
    for order in (phases, phases[::-1]):
        with tempfile.TemporaryDirectory() as tmp:
            report, _, metrics = tone_run(Path(tmp), [(0, 0, 0), (8, 8, 8), (40, 40, 10)], {"motionPhases": order}, match_tone=True)
        assert tone_metrics(report) == [], tone_metrics(report)
        assert metrics["toneMatchedFrames"] == [1], metrics["toneMatchedFrames"]


def test_match_tone_leaves_frames_that_are_close_enough() -> None:
    # Frame 1 is under the limits; 2 is over; 3 and 4 are each under, but swing 7 between them, so one of them is matched.
    with tempfile.TemporaryDirectory() as tmp:
        report, _, metrics = tone_run(Path(tmp), [(0, 0, 0), (2, 2, 2), (9, 9, 9), (3, 3, 3), (-4, -4, -3)], match_tone=True)
    assert metrics["toneMatchedFrames"] == [2, 4], metrics["toneMatchedFrames"]
    assert tone_metrics(report) == [], tone_metrics(report)


def test_tone_check_covers_specs_from_before_it() -> None:
    old = json.loads((REPO_ROOT / "examples" / "specs" / "quality-cat-pounce-v2.json").read_text())["validation"]["defaultThresholds"]
    old = {key: value for key, value in old.items() if key not in tone.DEFAULT_LIMITS}
    with tempfile.TemporaryDirectory() as tmp:
        report, _, _ = tone_run(Path(tmp), [(0, 0, 0), (12, 12, 12)], {"defaultThresholds": old})
    assert (1, "brightnessShiftLevels") in tone_metrics(report)


def test_match_tone_only_when_asked_and_keeps_alpha() -> None:
    shifts = [(0, 0, 0), (14, 10, 6), (-9, -6, -12)]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _, _, metrics = tone_run(root, shifts)
        assert metrics["toneMatchedFrames"] == []
        plain = [Image.open(root / "aligned" / f"frame-{i:03d}.f{i}.png").convert("RGBA").copy() for i in range(3)]
        raw = [(root / "raw" / f"frame-{i:03d}.retry-001.png").read_bytes() for i in range(3)]
        report, _, metrics = tone_run(root, shifts, match_tone=[1])
        assert metrics["toneMatchedFrames"] == [1]
        found = tone_metrics(report)
        assert (1, "brightnessShiftLevels") not in found and (2, "brightnessShiftLevels") in found, found
        report, _, metrics = tone_run(root, shifts, match_tone=True)
        assert metrics["toneMatchedFrames"] == [1, 2]
        assert tone_metrics(report) == [], tone_metrics(report)
        for i in range(3):
            after = Image.open(root / "aligned" / f"frame-{i:03d}.f{i}.png").convert("RGBA")
            assert after.getchannel("A").tobytes() == plain[i].getchannel("A").tobytes()
            assert (after.tobytes() == plain[i].tobytes()) == (i == 0)
            # Hidden pixels stay as they were, so scaled edges get no halo.
            assert after.getpixel((0, 0)) == (0, 0, 0, 0)
            assert (root / "raw" / f"frame-{i:03d}.retry-001.png").read_bytes() == raw[i]
        assert abs(report["frames"][1]["brightnessShiftLevels"]) < 1 and report["frames"][1]["tintShiftLevels"] < 1


def test_example_demos_have_no_tone_warnings() -> None:
    # The knight's slash and the explosions are meant to flash: their specs say so.
    for spec_path in sorted((REPO_ROOT / "examples" / "specs").glob("*.json")):
        spec = json.loads(spec_path.read_text())
        frames_dir = REPO_ROOT / "public" / "demos" / spec["id"] / "frames"
        if not frames_dir.is_dir():
            continue
        frames = [
            {"index": frame["index"], "meanColor": tone.mean_color(Image.open(frames_dir / validate_sprites.output_name(frame)).convert("RGBA"))}
            for frame in spec["frames"]
        ]
        for frame, after in zip(frames, [*frames[1:], frames[0]]):
            assert validate_sprites.tone_warnings(frame, frames[0], spec) == [], (spec["id"], frame)
            assert validate_sprites.neighbor_tone_warnings(frame, after, spec) == [], (spec["id"], frame)


def test_preview_starts_at_the_animations_own_speed() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        spec = base_spec()
        for name in ("frame-000.idle.png", "frame-001.hop.png", "frame-002.return.png"):
            write_frame(root / name, (255, 0, 0, 255))
        html = make_preview.render_html(make_preview.build_payload(spec, {"frames": []}, root, root / "preview.html"))
    assert "fpsInput.value = String(payload.fps || 1);\n    meta.textContent" in html
    assert "fpsInput.value = fpsInput.min" not in html


def run() -> None:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")


if __name__ == "__main__":
    run()
