#!/usr/bin/env python3
"""
Free, offline, code-only animated lyric video maker.

Draws animated color gradients, soft twinkling stars/particles, an optional
flat-style cartoon character that bobs to the beat, and wrapped fading lyric
text overlays in Python, streaming frames directly to ffmpeg (no AI models,
no paid APIs, no tokens, no thousands of temporary image files on disk).

Requirements:
  - Python 3.9+
  - Pillow and numpy (see requirements.txt)
  - ffmpeg and ffprobe installed on PATH

Usage:
  python3 make_lyric_video.py <song_folder> [options]

Examples:
  python3 make_lyric_video.py songs/my-song
  python3 make_lyric_video.py songs/my-song --size 1080x1920 --character cat --palette sunset
  python3 make_lyric_video.py songs/my-song --output out/my-song.mp4
"""

from __future__ import annotations

import argparse
import colorsys
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

AUDIO_EXTENSIONS = (".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".opus")
VIDEO_PRESETS = {
    "1920x1080": (1920, 1080),
    "1280x720": (1280, 720),
    "1080x1920": (1080, 1920),
}
DEFAULT_FALLBACK_BPM = 72.0

NAMED_PALETTES: dict[str, dict] = {
    "midnight": {
        "colors": [(18, 22, 54), (36, 30, 82), (24, 58, 92), (62, 42, 98)],
        "particle": (235, 240, 255),
        "text": (255, 255, 255),
        "accent": (244, 174, 186),
        "char_main": (244, 240, 236),
    },
    "sunset": {
        "colors": [(58, 24, 56), (132, 44, 72), (194, 92, 74), (82, 34, 78)],
        "particle": (255, 236, 206),
        "text": (255, 250, 242),
        "accent": (255, 198, 138),
        "char_main": (252, 244, 232),
    },
    "forest": {
        "colors": [(14, 38, 36), (22, 62, 54), (38, 84, 62), (24, 48, 56)],
        "particle": (222, 252, 226),
        "text": (250, 255, 248),
        "accent": (176, 224, 178),
        "char_main": (242, 238, 228),
    },
    "ocean": {
        "colors": [(10, 32, 56), (18, 62, 96), (28, 96, 118), (20, 48, 84)],
        "particle": (212, 245, 255),
        "text": (248, 253, 255),
        "accent": (146, 220, 234),
        "char_main": (244, 246, 248),
    },
    "golden": {
        "colors": [(46, 32, 22), (88, 58, 30), (146, 98, 42), (62, 44, 34)],
        "particle": (255, 240, 196),
        "text": (255, 251, 238),
        "accent": (248, 206, 132),
        "char_main": (250, 242, 228),
    },
    "lavender": {
        "colors": [(34, 24, 58), (68, 44, 98), (104, 66, 126), (48, 38, 84)],
        "particle": (244, 228, 255),
        "text": (255, 252, 255),
        "accent": (228, 178, 236),
        "char_main": (248, 242, 246),
    },
    "rose": {
        "colors": [(52, 22, 40), (96, 36, 62), (146, 62, 86), (68, 30, 56)],
        "particle": (255, 228, 238),
        "text": (255, 250, 252),
        "accent": (248, 172, 194),
        "char_main": (250, 240, 242),
    },
}

DEFAULT_SETTINGS = {
    "song_title": "",
    "artist": "",
    "audio_file": "",
    "lyrics_file": "",
    "timing_mode": "auto",       # "auto", "lrc", or "even_quiet"
    "video_size": "1920x1080",   # "1920x1080", "1280x720", or "1080x1920"
    "fps": 30,
    "character": "cat",          # "cat" or "none"
    "color_palette": "auto",     # "auto", preset name, or any seed text
    "background_style": "gradient_stars",  # "gradient_stars" or "gradient"
    "font_path": "",
    "font_size": 0,              # 0 = automatic based on video size
    "bpm": 0,                    # 0 = auto-detect from audio
}


def format_elapsed(seconds: float) -> str:
    """Format elapsed seconds as '12 s', '2 min 10 s', or '1 h 2 min 5 s'."""
    total = max(0, int(seconds))
    if total < 60:
        return f"{total} s"
    if total < 3600:
        mins, secs = divmod(total, 60)
        return f"{mins} min {secs} s"
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hours} h {mins} min {secs} s"


def check_dependencies() -> tuple[str, str]:
    """Verify ffmpeg, ffprobe, Pillow, and numpy are installed with plain-English help."""
    missing_python = []
    try:
        import PIL  # noqa: F401
    except ImportError:
        missing_python.append("Pillow")
    try:
        import numpy  # noqa: F401
    except ImportError:
        missing_python.append("numpy")

    if missing_python:
        req = Path(__file__).resolve().parent / "requirements.txt"
        raise RuntimeError(
            f"Missing Python library: {', '.join(missing_python)}.\n"
            f"Fix: run  python3 -m pip install -r \"{req}\"\n"
            f"Or:       python3 -m pip install {' '.join(missing_python)}"
        )

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError(
            "ffmpeg was not found on your computer's PATH.\n"
            "Fix:\n"
            "  - Windows: winget install Gyan.FFmpeg\n"
            "  - macOS:   brew install ffmpeg\n"
            "  - Ubuntu:  sudo apt-get update && sudo apt-get install -y ffmpeg\n"
            "Then close and reopen your terminal and try again."
        )

    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        raise RuntimeError(
            "ffprobe was not found on your computer's PATH (it normally comes with ffmpeg).\n"
            "Fix: reinstall ffmpeg so both ffmpeg and ffprobe are available."
        )

    return ffmpeg_bin, ffprobe_bin


def _hsl_to_rgb(h: float, s: float, l: float) -> tuple[int, int, int]:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))


def build_palette(palette_choice: str, song_title: str) -> dict:
    """Return a named palette or generate a deterministic harmonious palette from a seed."""
    key = (palette_choice or "auto").strip()
    low = key.lower()
    if low in NAMED_PALETTES:
        return dict(NAMED_PALETTES[low])

    seed_text = song_title.strip() if low in ("auto", "") else key
    if not seed_text:
        seed_text = "default-song"

    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
    base_hue = digest[0] / 256.0
    spread = 0.08 + (digest[1] / 255.0) * 0.14
    sat = 0.42 + (digest[2] / 255.0) * 0.24

    c1 = _hsl_to_rgb(base_hue, sat, 0.14)
    c2 = _hsl_to_rgb(base_hue + spread * 0.5, sat + 0.08, 0.24)
    c3 = _hsl_to_rgb(base_hue + spread, sat + 0.04, 0.31)
    c4 = _hsl_to_rgb(base_hue - spread * 0.6, sat, 0.19)
    accent = _hsl_to_rgb(base_hue + spread * 0.8 + 0.15, 0.62, 0.78)
    particle = _hsl_to_rgb(base_hue + 0.05, 0.25, 0.92)
    return {
        "colors": [c1, c2, c3, c4],
        "particle": particle,
        "text": (255, 255, 255),
        "accent": accent,
        "char_main": (246, 242, 238),
    }


def load_song_settings(song_dir: Path, overrides: dict) -> dict:
    """Load optional settings.json inside a song folder and apply CLI overrides."""
    settings = dict(DEFAULT_SETTINGS)
    settings_path = song_dir / "settings.json"
    if settings_path.is_file():
        try:
            raw = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"Could not read {settings_path}: invalid JSON ({exc}).\n"
                "Fix: check commas and quotes in settings.json, or delete it to use defaults."
            )
        if not isinstance(raw, dict):
            raise RuntimeError(f"{settings_path} must contain a JSON object ({{ ... }}).")
        for key in DEFAULT_SETTINGS:
            if key in raw and raw[key] is not None:
                settings[key] = raw[key]

    for key, val in overrides.items():
        if val is not None and val != "":
            settings[key] = val

    if not str(settings["song_title"]).strip():
        settings["song_title"] = song_dir.name.replace("-", " ").replace("_", " ").strip().title()

    size_key = str(settings["video_size"]).strip().lower()
    if size_key not in VIDEO_PRESETS:
        valid = ", ".join(VIDEO_PRESETS.keys())
        raise RuntimeError(f"Unsupported video_size '{settings['video_size']}'. Choose one of: {valid}.")
    settings["video_size"] = size_key

    try:
        fps = int(settings["fps"])
    except (TypeError, ValueError):
        raise RuntimeError(f"Invalid fps '{settings['fps']}'. Use a whole number such as 24 or 30.")
    if fps < 10 or fps > 60:
        raise RuntimeError(f"fps must be between 10 and 60 (got {fps}).")
    settings["fps"] = fps

    timing = str(settings["timing_mode"]).strip().lower()
    if timing not in ("auto", "lrc", "even_quiet"):
        raise RuntimeError(f"Invalid timing_mode '{timing}'. Choose one of: auto, lrc, even_quiet.")
    settings["timing_mode"] = timing

    bg_style = str(settings["background_style"]).strip().lower()
    if bg_style not in ("gradient_stars", "gradient"):
        raise RuntimeError(f"Invalid background_style '{bg_style}'. Choose one of: gradient_stars, gradient.")
    settings["background_style"] = bg_style

    try:
        bpm = float(settings["bpm"] or 0)
    except (TypeError, ValueError):
        raise RuntimeError(f"Invalid bpm '{settings['bpm']}'. Use 0 for auto-detect or a positive number.")
    if bpm < 0:
        raise RuntimeError("bpm cannot be negative. Use 0 for auto-detect.")
    settings["bpm"] = bpm

    return settings


def find_audio_file(song_dir: Path, configured: str) -> Path:
    """Locate the song's audio file inside song_dir."""
    if configured:
        p = Path(configured)
        if not p.is_absolute():
            p = song_dir / p
        if not p.is_file():
            raise RuntimeError(
                f"Audio file not found: {p}\n"
                "Fix: put the audio file in the song folder or update 'audio_file' in settings.json."
            )
        return p

    candidates = sorted(
        p for p in song_dir.iterdir()
        if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS
    )
    if not candidates:
        exts = ", ".join(AUDIO_EXTENSIONS)
        raise RuntimeError(
            f"No audio file found in {song_dir}.\n"
            f"Fix: add an audio file ({exts}) to the song folder."
        )
    if len(candidates) > 1:
        names = ", ".join(p.name for p in candidates)
        raise RuntimeError(
            f"Multiple audio files found in {song_dir}: {names}.\n"
            "Fix: keep one audio file in the folder, or set 'audio_file' in settings.json."
        )
    return candidates[0]


def find_lyrics_file(song_dir: Path, configured: str, timing_mode: str) -> tuple[Path, bool]:
    """Locate the lyrics file and return (path, is_lrc)."""
    if configured:
        p = Path(configured)
        if not p.is_absolute():
            p = song_dir / p
        if not p.is_file():
            raise RuntimeError(
                f"Lyrics file not found: {p}\n"
                "Fix: add the lyrics file to the song folder or update 'lyrics_file' in settings.json."
            )
        is_lrc = p.suffix.lower() == ".lrc"
        if timing_mode == "lrc" and not is_lrc:
            raise RuntimeError(
                f"timing_mode is 'lrc' but '{p.name}' is not an .lrc file.\n"
                "Fix: provide a timed .lrc file, or set 'timing_mode' to 'auto' or 'even_quiet'."
            )
        return p, is_lrc

    lrc_candidates = sorted(p for p in song_dir.iterdir() if p.is_file() and p.suffix.lower() == ".lrc")
    txt_candidates = sorted(
        p for p in song_dir.iterdir()
        if p.is_file() and p.suffix.lower() == ".txt" and p.name.lower() not in ("readme.txt", "requirements.txt")
    )

    if timing_mode == "lrc":
        if not lrc_candidates:
            raise RuntimeError(
                f"timing_mode is 'lrc' but no .lrc file was found in {song_dir}.\n"
                "Fix: add lyrics.lrc with [mm:ss.xx] timestamps, or switch 'timing_mode' to 'auto' or 'even_quiet'."
            )
        return lrc_candidates[0], True

    if timing_mode == "even_quiet":
        if txt_candidates:
            return txt_candidates[0], False
        if lrc_candidates:
            return lrc_candidates[0], True
    else:  # auto
        if lrc_candidates:
            return lrc_candidates[0], True
        if txt_candidates:
            return txt_candidates[0], False

    raise RuntimeError(
        f"No lyrics file found in {song_dir}.\n"
        "Fix: add either lyrics.lrc (with [mm:ss.xx] timestamps) or lyrics.txt (plain lines) to the song folder."
    )


_LRC_TIME_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
_LRC_OFFSET_RE = re.compile(r"^\[offset:([+-]?\d+)\]$", re.IGNORECASE)
_LRC_META_RE = re.compile(r"^\[(ti|ar|al|by|re|ve|length):", re.IGNORECASE)


def parse_lrc(text: str) -> tuple[list[tuple[float, str]], dict[str, str]]:
    """Parse timed LRC lyrics into sorted (timestamp_sec, line_text) pairs + metadata."""
    entries: list[tuple[float, str]] = []
    meta: dict[str, str] = {}
    offset_s = 0.0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        off_match = _LRC_OFFSET_RE.match(line)
        if off_match:
            offset_s = int(off_match.group(1)) / 1000.0
            continue
        meta_match = _LRC_META_RE.match(line)
        if meta_match:
            k = meta_match.group(1).lower()
            meta[k] = line[line.find(":") + 1 :].rstrip("]").strip()
            continue

        matches = list(_LRC_TIME_RE.finditer(line))
        if not matches:
            continue
        lyric_text = _LRC_TIME_RE.sub("", line).strip()
        for m in matches:
            mins = int(m.group(1))
            secs = int(m.group(2))
            frac_str = m.group(3) or "0"
            if len(frac_str) == 1:
                frac = int(frac_str) / 10.0
            elif len(frac_str) == 2:
                frac = int(frac_str) / 100.0
            else:
                frac = int(frac_str[:3]) / 1000.0
            ts = max(0.0, mins * 60.0 + secs + frac + offset_s)
            entries.append((ts, lyric_text))

    entries.sort(key=lambda item: item[0])
    return entries, meta


def parse_plain_lyrics(text: str) -> list[str]:
    """Read plain non-empty lyric lines (stripping any LRC tags if present)."""
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if _LRC_META_RE.match(line) or _LRC_OFFSET_RE.match(line):
            continue
        cleaned = _LRC_TIME_RE.sub("", line).strip()
        if cleaned:
            lines.append(cleaned)
    return lines


def probe_duration(ffprobe_bin: str, audio_path: Path) -> float:
    """Get exact audio duration in seconds using ffprobe."""
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise RuntimeError(
            f"Could not read audio duration from '{audio_path.name}'.\n"
            f"Detail: {(res.stderr or res.stdout).strip()}"
        )
    try:
        dur = float(res.stdout.strip())
    except ValueError:
        raise RuntimeError(f"Unexpected duration output from ffprobe: {res.stdout!r}")
    if dur <= 0.1:
        raise RuntimeError(f"Audio file '{audio_path.name}' appears to be empty or shorter than 0.1 seconds.")
    return dur


def analyze_audio(ffmpeg_bin: str, audio_path: Path, sample_rate: int = 8000) -> tuple["object", float, float]:
    """
    Decode audio offline to mono PCM with ffmpeg and compute:
      - rms_env: 50 ms RMS energy array (numpy float32)
      - hop_s:   window duration in seconds (0.05)
      - bpm:     estimated tempo (or DEFAULT_FALLBACK_BPM if detection fails)
    """
    import numpy as np

    hop_s = 0.05
    cmd = [
        ffmpeg_bin,
        "-v", "error",
        "-i", str(audio_path),
        "-ac", "1",
        "-ar", str(sample_rate),
        "-f", "s16le",
        "pipe:1",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=180)
    except Exception:
        return np.zeros(0, dtype=np.float32), hop_s, DEFAULT_FALLBACK_BPM

    if res.returncode != 0 or not res.stdout:
        return np.zeros(0, dtype=np.float32), hop_s, DEFAULT_FALLBACK_BPM

    pcm = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    win = int(sample_rate * hop_s)
    if pcm.size < win * 2:
        return np.zeros(0, dtype=np.float32), hop_s, DEFAULT_FALLBACK_BPM

    n_frames = pcm.size // win
    trimmed = pcm[: n_frames * win].reshape(n_frames, win)
    rms_env = np.sqrt(np.mean(trimmed * trimmed, axis=1) + 1e-12)

    # Tempo detection via positive onset energy autocorrelation
    bpm = DEFAULT_FALLBACK_BPM
    if n_frames >= 80 and float(np.max(rms_env)) > 0.01:
        flux = np.maximum(0.0, np.diff(rms_env))
        flux_std = float(np.std(flux))
        if flux_std > 1e-5:
            norm = (flux - float(np.mean(flux))) / flux_std
            ac = np.correlate(norm, norm, mode="full")[norm.size - 1 :]
            # Search 60..170 BPM (lags in 50 ms hops)
            min_lag = max(1, int(round(60.0 / (170.0 * hop_s))))
            max_lag = min(ac.size - 1, int(round(60.0 / (60.0 * hop_s))))
            if max_lag > min_lag:
                sub = ac[min_lag : max_lag + 1].copy()
                # Mild preference toward natural singing tempos (75..140 BPM)
                lags = np.arange(min_lag, max_lag + 1, dtype=np.float32)
                cand_bpms = 60.0 / (lags * hop_s)
                weight = np.exp(-0.5 * ((cand_bpms - 108.0) / 38.0) ** 2)
                best_idx = int(np.argmax(sub * (0.75 + 0.25 * weight)))
                if float(sub[best_idx]) > 0.08 * float(ac[0]):
                    est = float(cand_bpms[best_idx])
                    if 55.0 <= est <= 185.0:
                        bpm = round(est, 1)

    return rms_env, hop_s, bpm


def build_timed_segments_from_lrc(entries: list[tuple[float, str]], duration: float) -> list[tuple[float, float, str]]:
    """Convert parsed LRC (start, text) entries into (start, end, text) segments."""
    segments: list[tuple[float, float, str]] = []
    for i, (start, text) in enumerate(entries):
        if start >= duration:
            break
        end = entries[i + 1][0] if i + 1 < len(entries) else duration
        end = min(duration, max(start + 0.1, end))
        if text.strip():
            segments.append((start, end, text.strip()))
    return segments


def build_timed_segments_plain(
    lines: list[str],
    duration: float,
    rms_env: "object",
    hop_s: float,
) -> list[tuple[float, float, str]]:
    """Spread plain lines evenly across the audio, snapping breaks to nearby quiet moments."""
    import numpy as np

    if not lines:
        return []

    n = len(lines)
    # Trim leading/trailing silence if energy envelope is meaningful
    start_t = 0.0
    end_t = duration
    if hasattr(rms_env, "size") and rms_env.size >= 4:
        peak = float(np.max(rms_env))
        if peak > 0.015:
            thresh = peak * 0.08
            active = np.where(rms_env >= thresh)[0]
            if active.size >= 2:
                start_t = max(0.0, float(active[0]) * hop_s)
                end_t = min(duration, float(active[-1] + 1) * hop_s)
    if end_t - start_t < max(0.5, 0.25 * n):
        start_t = 0.0
        end_t = duration

    # Small padding for very short vs normal songs
    if n == 1:
        return [(start_t, max(start_t + 0.1, end_t), lines[0])]

    span = max(0.5, end_t - start_t)
    avg_len = span / n
    min_len = min(0.35, avg_len * 0.45)

    boundaries = [start_t + i * avg_len for i in range(n + 1)]
    if hasattr(rms_env, "size") and rms_env.size >= 6 and float(np.max(rms_env)) > 0.015:
        for i in range(1, n):
            ideal = boundaries[i]
            lo_t = max(boundaries[i - 1] + min_len, ideal - avg_len * 0.35)
            hi_t = min(boundaries[i + 1] - min_len, ideal + avg_len * 0.35)
            if hi_t <= lo_t:
                continue
            lo_idx = max(0, int(lo_t / hop_s))
            hi_idx = min(int(rms_env.size) - 1, int(hi_t / hop_s))
            if hi_idx > lo_idx:
                window = rms_env[lo_idx : hi_idx + 1]
                quiet_idx = lo_idx + int(np.argmin(window))
                boundaries[i] = float(quiet_idx) * hop_s

    segments: list[tuple[float, float, str]] = []
    for i, text in enumerate(lines):
        s = max(0.0, min(duration, boundaries[i]))
        e = max(s + 0.05, min(duration, boundaries[i + 1]))
        segments.append((s, e, text))
    return segments


def find_font_file(custom_path: str) -> Optional[str]:
    """Locate a clean readable TTF/OTF font on Windows, macOS, or Linux."""
    if custom_path:
        p = Path(custom_path)
        if not p.is_file():
            raise RuntimeError(
                f"Font file not found: {p}\n"
                "Fix: update 'font_path' in settings.json or leave it blank to use a system font."
            )
        return str(p)

    candidates = [
        # Linux (Ubuntu / GitHub Actions)
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
        # macOS
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial Bold.ttf",
        # Windows
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
        "C:/Windows/Fonts/verdana.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            return path
    return None


def wrap_text(text: str, font, max_width: int) -> list[str]:
    """Wrap a lyric line cleanly to fit within max_width, breaking overlong words if needed."""
    def measure(s: str) -> int:
        bbox = font.getbbox(s)
        return int(bbox[2] - bbox[0])

    words = text.split()
    if not words:
        return []

    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if measure(trial) <= max_width:
            current = trial
            continue
        if current:
            lines.append(current)
            current = ""
        if measure(word) <= max_width:
            current = word
        else:
            # Break a single extraordinarily long unbroken word across lines
            chunk = ""
            for ch in word:
                if chunk and measure(chunk + ch) > max_width:
                    lines.append(chunk)
                    chunk = ch
                else:
                    chunk += ch
            current = chunk
    if current:
        lines.append(current)
    return lines


def render_text_card(
    text: str,
    width: int,
    max_text_width: int,
    font,
    text_color: tuple[int, int, int],
) -> tuple["object", int, int]:
    """Pre-render a wrapped lyric line with soft shadow and dark outline as an RGBA image."""
    from PIL import Image, ImageDraw, ImageFilter

    lines = wrap_text(text, font, max_text_width)
    if not lines:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0, 0

    stroke_w = max(2, int(round(font.size * 0.065)))
    line_heights = []
    line_widths = []
    for ln in lines:
        bb = font.getbbox(ln, stroke_width=stroke_w)
        line_widths.append(bb[2] - bb[0])
        line_heights.append(bb[3] - bb[1])

    gap = max(8, int(round(font.size * 0.28)))
    pad = stroke_w + 18
    card_w = min(width, max(line_widths) + pad * 2)
    total_text_h = sum(line_heights) + gap * (len(lines) - 1)
    card_h = total_text_h + pad * 2

    # Soft blurred shadow layer
    shadow = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    y = pad
    for ln, lh in zip(lines, line_heights):
        bb = font.getbbox(ln, stroke_width=stroke_w)
        lw = bb[2] - bb[0]
        x = (card_w - lw) // 2 - bb[0]
        sd.text((x + 3, y + 4 - bb[1]), ln, font=font, fill=(0, 0, 0, 165), stroke_width=stroke_w, stroke_fill=(0, 0, 0, 165))
        y += lh + gap
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=max(3, font.size // 12)))

    # Crisp foreground text with outline
    fg = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fg)
    y = pad
    for ln, lh in zip(lines, line_heights):
        bb = font.getbbox(ln, stroke_width=stroke_w)
        lw = bb[2] - bb[0]
        x = (card_w - lw) // 2 - bb[0]
        fd.text(
            (x, y - bb[1]),
            ln,
            font=font,
            fill=text_color + (255,),
            stroke_width=stroke_w,
            stroke_fill=(14, 14, 24, 235),
        )
        y += lh + gap

    card = Image.alpha_composite(shadow, fg)
    return card, card_w, card_h


def apply_alpha(card: "object", alpha_factor: float):
    """Return a copy of RGBA card with alpha multiplied by alpha_factor (0..1)."""
    if alpha_factor >= 0.995:
        return card
    f = card.copy()
    r, g, b, a = f.split()
    a = a.point(lambda px: int(px * alpha_factor))
    f.putalpha(a)
    return f


def make_particles(width: int, height: int, seed_text: str, count: int) -> list[dict]:
    """Generate deterministic soft twinkling stars / floating particles."""
    seed_int = int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(seed_int)
    items = []
    for _ in range(count):
        items.append({
            "x": rng.uniform(0.0, float(width)),
            "y": rng.uniform(0.0, float(height)),
            "r": rng.uniform(1.5, 4.5 if width >= 1200 else 3.2),
            "vx": rng.uniform(-6.0, 6.0),
            "vy": rng.uniform(-14.0, -3.5),
            "twinkle_speed": rng.uniform(0.9, 2.6),
            "phase": rng.uniform(0.0, math.tau),
            "base_alpha": rng.uniform(0.28, 0.85),
        })
    return items


def make_glow_sprite(radius: int, color: tuple[int, int, int]):
    """Pre-render a soft radial glow dot for particles."""
    from PIL import Image, ImageDraw, ImageFilter

    size = radius * 4 + 4
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = size // 2
    d.ellipse([c - radius, c - radius, c + radius, c + radius], fill=color + (255,))
    return img.filter(ImageFilter.GaussianBlur(radius=max(1.0, radius * 0.65)))


def render_lyric_video(
    song_dir: Path,
    output_path: Optional[Path] = None,
    overrides: Optional[dict] = None,
) -> Path:
    """Render an animated MP4 lyric video from a song folder and return the output path."""
    ffmpeg_bin, ffprobe_bin = check_dependencies()

    import numpy as np
    from PIL import Image, ImageFont

    # Import modular character registry from the same directory
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    from characters import get_character_drawer

    song_dir = song_dir.resolve()
    if not song_dir.is_dir():
        raise RuntimeError(
            f"Song folder not found: {song_dir}\n"
            "Fix: pass the path to an existing song folder containing an audio file and lyrics."
        )

    settings = load_song_settings(song_dir, overrides or {})
    char_drawer = get_character_drawer(str(settings["character"]))
    audio_path = find_audio_file(song_dir, str(settings["audio_file"]))
    lyrics_path, is_lrc = find_lyrics_file(song_dir, str(settings["lyrics_file"]), str(settings["timing_mode"]))

    lyrics_text = lyrics_path.read_text(encoding="utf-8-sig")
    if not lyrics_text.strip():
        raise RuntimeError(
            f"Lyrics file '{lyrics_path.name}' is empty.\n"
            "Fix: add timed LRC lines or plain lyric lines to the file."
        )

    duration = probe_duration(ffprobe_bin, audio_path)
    rms_env, hop_s, detected_bpm = analyze_audio(ffmpeg_bin, audio_path)
    bpm = float(settings["bpm"]) if float(settings["bpm"]) > 0 else detected_bpm

    # Build timed lyric segments
    timing_used = "lrc"
    if is_lrc and settings["timing_mode"] != "even_quiet":
        entries, lrc_meta = parse_lrc(lyrics_text)
        if not entries:
            raise RuntimeError(
                f"No valid [mm:ss.xx] timestamps found in '{lyrics_path.name}'.\n"
                "Fix: add LRC timestamps like [00:12.50] Your line here, or switch 'timing_mode' to 'even_quiet'."
            )
        if not settings.get("song_title") and lrc_meta.get("ti"):
            settings["song_title"] = lrc_meta["ti"]
        if not settings.get("artist") and lrc_meta.get("ar"):
            settings["artist"] = lrc_meta["ar"]
        segments = build_timed_segments_from_lrc(entries, duration)
    else:
        timing_used = "even_quiet"
        plain_lines = parse_plain_lyrics(lyrics_text)
        if not plain_lines:
            raise RuntimeError(f"No readable lyric lines found in '{lyrics_path.name}'.")
        segments = build_timed_segments_plain(plain_lines, duration, rms_env, hop_s)

    if not segments:
        raise RuntimeError("No lyric lines fall within the length of the audio file.")

    width, height = VIDEO_PRESETS[str(settings["video_size"])]
    fps = int(settings["fps"])
    total_frames = max(1, int(math.ceil(duration * fps)))
    is_vertical = height > width

    palette = build_palette(str(settings["color_palette"]), str(settings["song_title"]))
    bg_colors = np.array(palette["colors"], dtype=np.float32)  # (4, 3)

    # Low-res gradient mesh (upscaled bilinearly — silky smooth and very fast)
    gw = 64 if is_vertical else 96
    gh = 96 if is_vertical else 54
    xs = np.linspace(0.0, 1.0, gw, dtype=np.float32)
    ys = np.linspace(0.0, 1.0, gh, dtype=np.float32)
    uu, vv = np.meshgrid(xs, ys)
    phase1_base = uu * 2.1 + vv * 1.4
    phase2_base = uu * 1.5 - vv * 2.0
    vmix_base = 0.35 + 0.65 * vv

    # Load font
    font_file = find_font_file(str(settings["font_path"]))
    base_font_size = int(settings["font_size"] or 0)
    if base_font_size <= 0:
        base_font_size = int(round(width * (0.056 if is_vertical else 0.036)))
    title_font_size = int(round(base_font_size * 1.15))
    sub_font_size = int(round(base_font_size * 0.56))

    if font_file:
        lyric_font = ImageFont.truetype(font_file, base_font_size)
        title_font = ImageFont.truetype(font_file, title_font_size)
        sub_font = ImageFont.truetype(font_file, sub_font_size)
    else:
        lyric_font = ImageFont.load_default()
        title_font = lyric_font
        sub_font = lyric_font

    max_text_w = int(width * (0.84 if is_vertical else 0.80))

    # Pre-render lyric cards + title card once
    card_cache: list[tuple[float, float, "object", int, int]] = []
    for s, e, txt in segments:
        card, cw, ch = render_text_card(txt, width, max_text_w, lyric_font, palette["text"])
        card_cache.append((s, e, card, cw, ch))

    title_text = str(settings["song_title"]).strip()
    artist_text = str(settings["artist"]).strip()
    title_card, title_w, title_h = render_text_card(title_text, width, max_text_w, title_font, palette["text"])
    artist_card, artist_w, artist_h = (
        render_text_card(artist_text, width, max_text_w, sub_font, palette["accent"])
        if artist_text else (None, 0, 0)
    )

    # Particles / twinkling stars
    use_stars = settings["background_style"] == "gradient_stars"
    particles = make_particles(width, height, f"{title_text}:{settings['color_palette']}", 72 if use_stars else 0)
    glow_sprites: dict[int, list] = {}
    for rad_key in (2, 3, 4):
        base_sp = make_glow_sprite(rad_key, palette["particle"])
        levels = []
        br, bg, bb, ba = base_sp.split()
        for step in range(1, 11):
            mult = step / 10.0
            sp = base_sp.copy()
            sp.putalpha(ba.point(lambda v, m=mult: int(v * m)))
            levels.append(sp)
        glow_sprites[rad_key] = levels

    # Layout coordinates
    if char_drawer is not None:
        if is_vertical:
            char_cx, char_cy = width * 0.5, height * 0.66
            char_scale = width / 620.0
            lyric_cy = height * 0.42
        else:
            char_cx, char_cy = width * 0.5, height * 0.67
            char_scale = height / 620.0
            lyric_cy = height * 0.36
    else:
        char_cx, char_cy, char_scale = 0.0, 0.0, 1.0
        lyric_cy = height * 0.50

    if output_path is None:
        safe_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", song_dir.name).strip("-") or "lyric-video"
        output_path = song_dir / f"{safe_slug}.mp4"
    else:
        output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    print("========================================")
    print("  Animated Lyric Video Maker")
    print("========================================")
    print(f"Song       : {title_text}")
    print(f"Audio      : {audio_path.name} ({format_elapsed(duration)})")
    print(f"Lyrics     : {lyrics_path.name} ({len(segments)} lines, timing={timing_used})")
    print(f"Tempo      : {bpm:.1f} BPM ({'manual' if float(settings['bpm']) > 0 else 'auto/fallback'})")
    print(f"Video      : {width}x{height} @ {fps} fps ({total_frames} frames)")
    print(f"Character  : {settings['character']} | Palette: {settings['color_palette']}")
    print(f"Output     : {output_path}\n")

    ffmpeg_cmd = [
        ffmpeg_bin,
        "-y",
        "-v", "error",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "pipe:0",
        "-i", str(audio_path),
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "21",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        "-movflags", "+faststart",
        str(output_path),
    ]

    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    start_time = time.perf_counter()
    is_tty = sys.stdout.isatty()
    last_print = 0.0
    last_pct_bucket = -1
    seg_idx = 0
    n_segs = len(card_cache)
    first_lyric_start = card_cache[0][0]
    fade_s = 0.35

    try:
        for frame_i in range(total_frames):
            t = frame_i / fps

            # 1. Animated shifting color gradient (computed at low res, upscaled bilinearly)
            p1 = (0.5 + 0.5 * np.sin(phase1_base + t * 0.22))[..., None]
            p2 = (0.5 + 0.5 * np.cos(phase2_base + t * 0.16))[..., None]
            blend_a = bg_colors[0] * (1.0 - p1) + bg_colors[1] * p1
            blend_b = bg_colors[2] * (1.0 - p2) + bg_colors[3] * p2
            v_mix = np.clip(vmix_base + 0.15 * math.sin(t * 0.19), 0.0, 1.0)[..., None]
            grad_arr = (blend_a * (1.0 - v_mix) + blend_b * v_mix).astype(np.uint8)
            frame = Image.fromarray(grad_arr, mode="RGB").resize((width, height), Image.BILINEAR).convert("RGBA")

            # 2. Soft twinkling stars / floating particles
            if particles:
                for p in particles:
                    px = (p["x"] + p["vx"] * t) % width
                    py = (p["y"] + p["vy"] * t) % height
                    tw = 0.45 + 0.55 * math.sin(t * p["twinkle_speed"] + p["phase"])
                    alpha = p["base_alpha"] * tw
                    if alpha < 0.08:
                        continue
                    rad_key = 2 if p["r"] < 2.5 else (3 if p["r"] < 3.6 else 4)
                    lvl = min(9, max(0, int(alpha * 10) - 1))
                    s_copy = glow_sprites[rad_key][lvl]
                    sw, sh = s_copy.size
                    frame.alpha_composite(s_copy, dest=(int(px - sw / 2), int(py - sh / 2)))

            # 3. Optional cartoon character bobbing to the beat
            if char_drawer is not None:
                beat_phase = t * (bpm / 60.0) * math.pi
                char_drawer(frame, char_cx, char_cy, char_scale, beat_phase, t, palette)

            # 4. Title card during intro before lyrics begin
            if first_lyric_start > 1.2 and t < first_lyric_start:
                t_in = min(1.0, t / 0.8)
                t_out = min(1.0, (first_lyric_start - t) / 0.6)
                t_alpha = min(t_in, t_out)
                if t_alpha > 0.02:
                    tc = apply_alpha(title_card, t_alpha)
                    ty = int(lyric_cy - title_h // 2 - (artist_h // 2 if artist_card else 0))
                    frame.alpha_composite(tc, dest=((width - title_w) // 2, ty))
                    if artist_card is not None:
                        ac = apply_alpha(artist_card, t_alpha)
                        frame.alpha_composite(ac, dest=((width - artist_w) // 2, ty + title_h + 6))

            # 5. Active lyric line with smooth fade-in / fade-out
            while seg_idx < n_segs and t > card_cache[seg_idx][1]:
                seg_idx += 1
            if seg_idx < n_segs:
                s, e, card, cw, ch = card_cache[seg_idx]
                if s <= t <= e:
                    seg_len = max(0.05, e - s)
                    eff_fade = min(fade_s, seg_len * 0.35)
                    a_in = min(1.0, (t - s) / eff_fade) if eff_fade > 0 else 1.0
                    a_out = min(1.0, (e - t) / eff_fade) if eff_fade > 0 else 1.0
                    alpha = min(a_in, a_out)
                    if alpha > 0.01:
                        draw_card = apply_alpha(card, alpha)
                        frame.alpha_composite(
                            draw_card,
                            dest=((width - cw) // 2, int(lyric_cy - ch // 2)),
                        )

            # Stream raw RGB24 bytes straight into ffmpeg
            proc.stdin.write(frame.convert("RGB").tobytes())

            # Live progress line (mirror-script style)
            now = time.perf_counter()
            pct = ((frame_i + 1) / total_frames) * 100.0
            if is_tty:
                if frame_i == total_frames - 1 or (now - last_print) >= 0.5:
                    elapsed_s = now - start_time
                    msg = f"  Rendering {pct:5.1f}% ({frame_i + 1}/{total_frames} frames)... {format_elapsed(elapsed_s)}"
                    sys.stdout.write("\r" + msg + "   ")
                    sys.stdout.flush()
                    last_print = now
            else:
                bucket = int(pct // 10)
                if bucket > last_pct_bucket or frame_i == total_frames - 1:
                    elapsed_s = now - start_time
                    print(f"  Rendering {pct:5.1f}% ({frame_i + 1}/{total_frames} frames)... {format_elapsed(elapsed_s)}", flush=True)
                    last_pct_bucket = bucket

        proc.stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait(timeout=300)
        if is_tty:
            sys.stdout.write("\n")
            sys.stdout.flush()
        if ret != 0:
            err_txt = stderr_bytes.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ffmpeg failed (exit {ret}):\n{err_txt}")
    except BrokenPipeError:
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        proc.wait(timeout=30)
        err_txt = stderr_bytes.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg stopped unexpectedly:\n{err_txt}")
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        if output_path.exists():
            try:
                output_path.unlink()
            except OSError:
                pass
        raise

    total_time = time.perf_counter() - start_time
    size_mb = output_path.stat().st_size / (1024 * 1024)
    print(f"\n[DONE] Saved {output_path.name} ({size_mb:.2f} MB) in {format_elapsed(total_time)} ({total_time:.1f} s).")
    return output_path


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create an animated MP4 lyric video using Python and ffmpeg (100% free & offline)."
    )
    parser.add_argument("song_folder", help="Path to the song folder containing audio, lyrics, and optional settings.json.")
    parser.add_argument("--output", "-o", default="", help="Optional output MP4 path.")
    parser.add_argument("--size", default="", choices=["", *VIDEO_PRESETS.keys()], help="Video size override.")
    parser.add_argument("--character", default="", help="Character override (e.g. cat, none).")
    parser.add_argument("--palette", default="", help="Color palette name or seed text (e.g. auto, sunset, ocean).")
    parser.add_argument("--timing", default="", choices=["", "auto", "lrc", "even_quiet"], help="Lyric timing mode override.")
    parser.add_argument("--fps", type=int, default=0, help="Frames per second override (10-60).")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    overrides = {
        "video_size": args.size or None,
        "character": args.character or None,
        "color_palette": args.palette or None,
        "timing_mode": args.timing or None,
        "fps": args.fps if args.fps else None,
    }
    out_path = Path(args.output) if args.output else None
    render_lyric_video(Path(args.song_folder), output_path=out_path, overrides=overrides)
    return 0


if __name__ == "__main__":
    code = 0
    try:
        code = main()
    except KeyboardInterrupt:
        print("\n[STOP] Cancelled by user.")
        code = 130
    except Exception as exc:
        print(f"\n[ERROR] {exc}")
        code = 1
    raise SystemExit(code)
