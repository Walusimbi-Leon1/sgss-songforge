"""
Modular flat-style cartoon character drawers for the lyric-video maker.

To add a new character:
  1. Write a function `draw_<name>(frame, cx, cy, scale, beat_phase, time_s, palette)`
     that draws your character onto the RGBA Pillow Image `frame`.
  2. Register it in `CHARACTERS` below.
  3. Select it in a song's `settings.json` with `"character": "<name>"`.
"""

from __future__ import annotations

import math
from typing import Callable, Optional

from PIL import Image, ImageDraw

CharacterDrawer = Callable[[Image.Image, float, float, float, float, float, dict], None]


def _clamp(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, val))


def _lerp_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = _clamp(t)
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def draw_cat(
    frame: Image.Image,
    cx: float,
    cy: float,
    scale: float,
    beat_phase: float,
    time_s: float,
    palette: dict,
) -> None:
    """
    Draw a charming flat-style cartoon cat that bobs to the beat,
    blinks naturally every few seconds, and gently swishes its tail.
    """
    # Small RGBA overlay sized around the cat so alpha blending stays fast
    pad = max(16, int(130 * scale))
    size = pad * 2
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    ox = pad
    oy = pad

    # Beat bounce + gentle squash/stretch
    bounce = abs(math.sin(beat_phase))
    bob_y = -bounce * 11.0 * scale
    squash = 1.0 + (bounce - 0.5) * 0.05
    stretch_x = 1.0 / squash

    # Soft colors harmonized with the song palette
    fur_main = palette.get("char_main", (245, 240, 234))
    fur_dark = _lerp_color(fur_main, (35, 30, 48), 0.18)
    fur_light = _lerp_color(fur_main, (255, 255, 255), 0.35)
    inner_ear = palette.get("accent", (242, 168, 178))
    outline = (36, 30, 46, 215)
    eye_col = (34, 28, 44, 255)
    nose_col = (232, 134, 148, 255)
    cheek_col = (inner_ear[0], inner_ear[1], inner_ear[2], 95)

    lw = max(2, int(round(3.0 * scale)))

    # 1. Soft ground shadow (stays anchored while cat bounces)
    sh_w = (44.0 - bounce * 5.0) * scale
    sh_h = 9.0 * scale
    d.ellipse(
        [ox - sh_w, oy + 52 * scale - sh_h, ox + sh_w, oy + 52 * scale + sh_h],
        fill=(0, 0, 0, 75),
    )

    # 2. Animated curved tail (drawn behind body)
    tail_sway = math.sin(time_s * 2.1) * 18.0 * scale
    tail_tip_y = oy + (8.0 + math.cos(time_s * 2.1) * 8.0) * scale + bob_y * 0.4
    tail_pts = []
    steps = 14
    p0 = (ox + 28 * scale, oy + 36 * scale + bob_y * 0.6)
    p1 = (ox + 60 * scale + tail_sway * 0.4, oy + 32 * scale + bob_y * 0.5)
    p2 = (ox + 66 * scale + tail_sway, tail_tip_y)
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
        tail_pts.append((x, y))
    tail_w = max(5, int(round(12 * scale)))
    d.line(tail_pts, fill=outline, width=tail_w + lw * 2, joint="curve")
    d.line(tail_pts, fill=fur_dark + (255,), width=tail_w, joint="curve")
    tip_r = tail_w / 2.0
    tx, ty = tail_pts[-1]
    d.ellipse([tx - tip_r, ty - tip_r, tx + tip_r, ty + tip_r], fill=fur_dark + (255,))

    # 3. Rounded flat body
    bw = 36 * scale * stretch_x
    bh = 34 * scale * squash
    body_cy = oy + 22 * scale + bob_y * 0.75
    d.ellipse(
        [ox - bw, body_cy - bh, ox + bw, body_cy + bh],
        fill=fur_main + (255,),
        outline=outline,
        width=lw,
    )
    # Cozy belly patch
    d.ellipse(
        [ox - bw * 0.55, body_cy - bh * 0.25, ox + bw * 0.55, body_cy + bh * 0.8],
        fill=fur_light + (255,),
    )

    # 4. Little paws
    for side in (-1, 1):
        px = ox + side * 16 * scale
        py = oy + 49 * scale + bob_y * 0.35
        pw = 11 * scale
        ph = 7 * scale
        d.ellipse([px - pw, py - ph, px + pw, py + ph], fill=fur_main + (255,), outline=outline, width=lw)

    # 5. Head (bobs slightly more than body for charm)
    head_cx = ox
    head_cy = oy - 16 * scale + bob_y
    hw = 34 * scale * stretch_x
    hh = 28 * scale * squash

    # Pointed ears behind head
    for side in (-1, 1):
        ear_outer = [
            (head_cx + side * 28 * scale, head_cy - 8 * scale),
            (head_cx + side * 25 * scale, head_cy - 40 * scale),
            (head_cx + side * 6 * scale, head_cy - 22 * scale),
        ]
        ear_inner = [
            (head_cx + side * 23 * scale, head_cy - 13 * scale),
            (head_cx + side * 22 * scale, head_cy - 32 * scale),
            (head_cx + side * 11 * scale, head_cy - 21 * scale),
        ]
        d.polygon(ear_outer, fill=fur_main + (255,), outline=outline, width=lw)
        d.polygon(ear_inner, fill=inner_ear + (255,))

    # Head oval
    d.ellipse(
        [head_cx - hw, head_cy - hh, head_cx + hw, head_cy + hh],
        fill=fur_main + (255,),
        outline=outline,
        width=lw,
    )

    # Subtle forehead stripes
    for offset in (-8, 0, 8):
        sx = head_cx + offset * scale
        s_len = (10 if offset == 0 else 7) * scale
        d.line(
            [(sx, head_cy - hh + 3 * scale), (sx, head_cy - hh + 3 * scale + s_len)],
            fill=fur_dark + (200,),
            width=max(2, int(round(3 * scale))),
        )

    # Rosy cheeks
    for side in (-1, 1):
        rx = head_cx + side * 18 * scale
        ry = head_cy + 7 * scale
        d.ellipse(
            [rx - 6.5 * scale, ry - 4 * scale, rx + 6.5 * scale, ry + 4 * scale],
            fill=cheek_col,
        )

    # Eyes (blink naturally every ~4.2 seconds for ~0.18 s)
    blink_cycle = time_s % 4.2
    is_blinking = 3.85 <= blink_cycle <= 4.03
    eye_y = head_cy - 2 * scale
    for side in (-1, 1):
        ex = head_cx + side * 12.5 * scale
        if is_blinking:
            d.arc(
                [ex - 5 * scale, eye_y - 2 * scale, ex + 5 * scale, eye_y + 4 * scale],
                start=190,
                end=350,
                fill=eye_col,
                width=max(2, int(round(2.4 * scale))),
            )
        else:
            er = 4.6 * scale
            d.ellipse([ex - er, eye_y - er, ex + er, eye_y + er], fill=eye_col)
            # Tiny sparkle highlight
            hr = 1.6 * scale
            d.ellipse(
                [ex - er * 0.45 - hr, eye_y - er * 0.45 - hr, ex - er * 0.45 + hr, eye_y - er * 0.45 + hr],
                fill=(255, 255, 255, 240),
            )

    # Little nose & smile
    nx, ny = head_cx, head_cy + 4 * scale
    d.polygon(
        [(nx - 3.8 * scale, ny - 1.5 * scale), (nx + 3.8 * scale, ny - 1.5 * scale), (nx, ny + 3.0 * scale)],
        fill=nose_col,
    )
    smile_w = max(2, int(round(2.0 * scale)))
    d.arc(
        [nx - 6.5 * scale, ny + 1.0 * scale, nx + 0.5 * scale, ny + 8.5 * scale],
        start=10,
        end=165,
        fill=outline,
        width=smile_w,
    )
    d.arc(
        [nx - 0.5 * scale, ny + 1.0 * scale, nx + 6.5 * scale, ny + 8.5 * scale],
        start=15,
        end=170,
        fill=outline,
        width=smile_w,
    )

    # Whiskers
    whisk_w = max(1, int(round(1.6 * scale)))
    for side in (-1, 1):
        wx0 = head_cx + side * 22 * scale
        wx1 = head_cx + side * 39 * scale
        d.line([(wx0, head_cy + 3 * scale), (wx1, head_cy + 0.5 * scale)], fill=outline, width=whisk_w)
        d.line([(wx0, head_cy + 7 * scale), (wx1, head_cy + 8.5 * scale)], fill=outline, width=whisk_w)

    # Composite cat layer onto frame centered at (cx, cy)
    dest_x = int(round(cx - pad))
    dest_y = int(round(cy - pad))
    frame.alpha_composite(layer, dest=(dest_x, dest_y))


CHARACTERS: dict[str, Optional[CharacterDrawer]] = {
    "none": None,
    "cat": draw_cat,
}


def available_characters() -> list[str]:
    return sorted(CHARACTERS.keys())


def get_character_drawer(name: str) -> Optional[CharacterDrawer]:
    key = (name or "none").strip().lower()
    if key in ("off", "false", "no", ""):
        return None
    if key not in CHARACTERS:
        valid = ", ".join(available_characters())
        raise ValueError(f"Unknown character '{name}'. Choose one of: {valid}.")
    return CHARACTERS[key]
