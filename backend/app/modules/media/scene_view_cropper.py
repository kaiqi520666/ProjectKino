"""Pure-Pillow 2x2 scene multi-view seam detector, cropper, and aspect ratio detector."""

from __future__ import annotations

import io
import math
from collections.abc import Sequence
from dataclasses import dataclass

from PIL import Image

SCENE_VIEW_KEYS: tuple[str, ...] = ("reverse", "left", "high")
SCENE_VIEW_LABELS: dict[str, str] = {
    "front": "主视角",
    "reverse": "反打视角",
    "left": "侧面视角",
    "high": "俯拍全景",
}

_KNOWN_RATIOS: dict[str, float] = {
    "16:9": 16 / 9,
    "9:16": 9 / 16,
    "1:1": 1.0,
    "4:3": 4 / 3,
    "3:4": 3 / 4,
    "3:2": 3 / 2,
    "2:3": 2 / 3,
    "5:4": 5 / 4,
    "4:5": 4 / 5,
    "21:9": 21 / 9,
    "9:21": 9 / 21,
}


@dataclass(frozen=True)
class CroppedSceneViewTile:
    key: str
    png_bytes: bytes
    width: int
    height: int


@dataclass(frozen=True)
class SceneViewCropResult:
    detected: bool
    source_width: int
    source_height: int
    x_mode: str
    y_mode: str
    tiles: dict[str, CroppedSceneViewTile]


def _parse_ratio_value(ratio_str: str) -> float | None:
    cleaned = (ratio_str or "").strip()
    if cleaned in _KNOWN_RATIOS:
        return _KNOWN_RATIOS[cleaned]
    if ":" not in cleaned:
        return None
    left, right = cleaned.split(":", 1)
    try:
        a = float(left)
        b = float(right)
    except ValueError:
        return None
    if a <= 0 or b <= 0:
        return None
    return a / b


def detect_image_aspect_ratio(
    image_bytes: bytes,
    supported_ratios: Sequence[str] | None = None,
    *,
    fallback: str = "16:9",
) -> tuple[str, int, int]:
    """Read actual image dimensions and map to the closest supported aspect ratio."""
    with Image.open(io.BytesIO(image_bytes)) as im:
        width, height = im.size
    if width <= 0 or height <= 0:
        return fallback, max(0, width), max(0, height)

    actual = width / height
    candidates: list[tuple[str, float]] = []
    pool = list(supported_ratios) if supported_ratios else ["16:9", "9:16", "1:1", "4:3", "3:4"]
    for item in pool:
        if item == "auto":
            continue
        val = _parse_ratio_value(str(item))
        if val is not None:
            candidates.append((str(item), val))

    if not candidates:
        inferred = "16:9" if width > height else ("9:16" if height > width else "1:1")
        return inferred, width, height

    # Keep orientation consistent (never map landscape to portrait or vice versa unless no match)
    if width > height:
        same_orient = [c for c in candidates if c[1] > 1.0]
    elif height > width:
        same_orient = [c for c in candidates if c[1] < 1.0]
    else:
        same_orient = [c for c in candidates if abs(c[1] - 1.0) < 0.05]

    active = same_orient or candidates
    best_ratio = min(active, key=lambda pair: abs(math.log(actual / pair[1])))[0]
    return best_ratio, width, height


def _col_luma_stats(pixels, _w: int, h: int, x: int, step: int = 2) -> tuple[float, float]:
    vals: list[float] = []
    for y in range(0, h, step):
        r, g, b = pixels[x, y]
        vals.append(0.299 * r + 0.587 * g + 0.114 * b)
    n = max(1, len(vals))
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / n
    return mean, math.sqrt(var)


def _row_luma_stats(pixels, w: int, _h: int, y: int, step: int = 2) -> tuple[float, float]:
    vals: list[float] = []
    for x in range(0, w, step):
        r, g, b = pixels[x, y]
        vals.append(0.299 * r + 0.587 * g + 0.114 * b)
    n = max(1, len(vals))
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / n
    return mean, math.sqrt(var)


def _col_jump(pixels, w: int, h: int, x: int, gap: int = 4, step: int = 3) -> float:
    xl = max(0, x - gap)
    xr = min(w - 1, x + gap)
    total = 0.0
    count = 0
    for y in range(0, h, step):
        r1, g1, b1 = pixels[xl, y]
        r2, g2, b2 = pixels[xr, y]
        total += abs(r1 - r2) + abs(g1 - g2) + abs(b1 - b2)
        count += 1
    return total / max(1, count)


def _row_jump(pixels, w: int, h: int, y: int, gap: int = 4, step: int = 3) -> float:
    yt = max(0, y - gap)
    yb = min(h - 1, y + gap)
    total = 0.0
    count = 0
    for x in range(0, w, step):
        r1, g1, b1 = pixels[x, yt]
        r2, g2, b2 = pixels[x, yb]
        total += abs(r1 - r2) + abs(g1 - g2) + abs(b1 - b2)
        count += 1
    return total / max(1, count)


def _detect_seam(pixels, w: int, h: int, *, axis: str) -> tuple[int, int, str]:
    """Detect the true 2x2 seam near 50% using cross-seam RGB jump + divider flatness."""
    size = w if axis == "x" else h
    lo = int(size * 0.45)
    hi = int(size * 0.55)
    center = size / 2.0

    jumps: dict[int, float] = {}
    stats: dict[int, tuple[float, float]] = {}
    for pos in range(lo, hi + 1):
        if axis == "x":
            jumps[pos] = _col_jump(pixels, w, h, pos, gap=4, step=3)
            stats[pos] = _col_luma_stats(pixels, w, h, pos, step=3)
        else:
            jumps[pos] = _row_jump(pixels, w, h, pos, gap=4, step=3)
            stats[pos] = _row_luma_stats(pixels, w, h, pos, step=3)

    all_jumps = sorted(jumps.values())
    median_jump = all_jumps[len(all_jumps) // 2] if all_jumps else 0.0

    best_pos = size // 2
    best_score = -1.0
    for pos in range(lo, hi + 1):
        mean, std = stats[pos]
        jump = jumps[pos]
        divider_bonus = 25.0 if (std < 22.0 and (mean < 28.0 or mean > 225.0)) else 0.0
        dist_penalty = abs(pos - center) / max(1.0, size * 0.05) * 8.0
        score = jump + divider_bonus - dist_penalty
        if score > best_score:
            best_score = score
            best_pos = pos

    if jumps.get(best_pos, 0.0) < max(18.0, median_jump * 1.45):
        mid = size // 2
        return mid, mid, "fallback_midpoint"

    band_start = best_pos
    band_end = best_pos + 1
    max_half = max(6, int(size * 0.015))
    while band_start > lo and (best_pos - band_start) < max_half:
        m, s = stats[band_start - 1]
        if s < 22.0 and (m < 28.0 or m > 225.0):
            band_start -= 1
        else:
            break
    while band_end <= hi and (band_end - best_pos) < max_half:
        m, s = stats[band_end]
        if s < 22.0 and (m < 28.0 or m > 225.0):
            band_end += 1
        else:
            break

    return (
        band_start,
        band_end,
        f"detected_seam(jump={round(jumps[best_pos], 1)},med={round(median_jump, 1)})",
    )


def _detect_outer_trim(pixels, w: int, h: int) -> tuple[int, int, int, int]:
    """Trim uniform solid black/white outer borders up to 2.5% on each side."""
    max_x = max(4, int(w * 0.025))
    max_y = max(4, int(h * 0.025))

    def is_border(mean: float, std: float) -> bool:
        return std < 14.0 and (mean < 16.0 or mean > 240.0)

    left = 0
    while left < max_x and is_border(*_col_luma_stats(pixels, w, h, left, step=4)):
        left += 1
    right = w
    while right > w - max_x and is_border(*_col_luma_stats(pixels, w, h, right - 1, step=4)):
        right -= 1
    top = 0
    while top < max_y and is_border(*_row_luma_stats(pixels, w, h, top, step=4)):
        top += 1
    bottom = h
    while bottom > h - max_y and is_border(*_row_luma_stats(pixels, w, h, bottom - 1, step=4)):
        bottom -= 1
    return left, top, right, bottom


def crop_2x2_scene_views(image_bytes: bytes) -> SceneViewCropResult:
    """Detect seams and crop top-right (reverse), bottom-left (left), bottom-right (high).

    Top-left (front anchor) is intentionally discarded so the original high-res main image
    remains the sole `front` view without quality loss.
    If both X and Y seams fail to detect a real split (`fallback_midpoint`), returns
    `detected=False` with empty tiles so callers do not persist corrupted single-frame slices.
    """
    with Image.open(io.BytesIO(image_bytes)) as raw:
        im = raw.convert("RGB")
    w, h = im.size
    if w < 128 or h < 128:
        return SceneViewCropResult(
            detected=False,
            source_width=w,
            source_height=h,
            x_mode="too_small",
            y_mode="too_small",
            tiles={},
        )

    pixels = im.load()
    left, top, right, bottom = _detect_outer_trim(pixels, w, h)
    x0, x1, x_mode = _detect_seam(pixels, w, h, axis="x")
    y0, y1, y_mode = _detect_seam(pixels, w, h, axis="y")

    if x_mode == "fallback_midpoint" and y_mode == "fallback_midpoint":
        return SceneViewCropResult(
            detected=False,
            source_width=w,
            source_height=h,
            x_mode=x_mode,
            y_mode=y_mode,
            tiles={},
        )

    pad_x = max(4, int(w * 0.003)) if x_mode != "fallback_midpoint" else max(8, int(w * 0.008))
    pad_y = max(4, int(h * 0.003)) if y_mode != "fallback_midpoint" else max(6, int(h * 0.008))

    boxes = {
        "reverse": (x1 + pad_x, top + 2, right - 2, y0 - pad_y),
        "left": (left + 2, y1 + pad_y, x0 - pad_x, bottom - 2),
        "high": (x1 + pad_x, y1 + pad_y, right - 2, bottom - 2),
    }

    tiles: dict[str, CroppedSceneViewTile] = {}
    for key, box in boxes.items():
        bx0, by0, bx1, by1 = box
        if bx1 - bx0 < 64 or by1 - by0 < 64:
            return SceneViewCropResult(
                detected=False,
                source_width=w,
                source_height=h,
                x_mode=x_mode,
                y_mode=y_mode,
                tiles={},
            )
        tile = im.crop(box)
        buf = io.BytesIO()
        tile.save(buf, format="PNG")
        tiles[key] = CroppedSceneViewTile(
            key=key,
            png_bytes=buf.getvalue(),
            width=tile.size[0],
            height=tile.size[1],
        )

    return SceneViewCropResult(
        detected=True,
        source_width=w,
        source_height=h,
        x_mode=x_mode,
        y_mode=y_mode,
        tiles=tiles,
    )
