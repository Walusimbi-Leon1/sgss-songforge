#!/usr/bin/env python3
"""
Generate tightly synchronized multi-line read-along .ass and .srt subtitles
for sung Psalm / song audio.

Alignment stack (in priority order):
1. Optional Demucs vocal isolation (separates singing from backing music).
2. stable-ts (stable_whisper) forced alignment against exact lyrics from Songs.docx
   -> 100% accurate words, zero hallucinations, strong singing timestamp lock.
3. Fallback: stable_whisper transcription when no lyrics are supplied.

Display layout (designed for comfortable first-listen follow-along):
- Displays ~20-30 words per screen in a steady, balanced 3-5 line card
  (never flashes tiny 3-6 word snippets)
- Rounded translucent midnight-obsidian card (Layer 0) positioned in the
  lower-middle safe area below the top song title & SGSS emblem
- Word-by-word highlight moves smoothly through the visible lyric block:
  - Active sung word: warm gold (#FFD154)
  - Already sung words: crisp soft silver-white (#C2CCD4)
  - Upcoming words: pure white (#FFFFFF)
- During mid-page singing pauses > 1.0s, the whole lyric page stays calmly
  on screen while the gold highlight rests after the sung word.
"""

from __future__ import annotations

import argparse
import math
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

# ASS color format is &HAABBGGRR& (Blue, Green, Red order!)
COLOR_ACTIVE_WORD = "&H0054D1FF&"    # Warm gold (#FFD154)
COLOR_SPOKEN_WORD = "&H00D4CCC2&"    # Soft cool silver-white (#C2CCD4)
COLOR_UPCOMING_WORD = "&H00FFFFFF&"  # Pure white (#FFFFFF)
BOX_BG_BGR = "&H1A0F0A&"             # Deep midnight obsidian (#0A0F1A)
BOX_BG_ALPHA = "&H5A&"               # ~65% opacity

SENTENCE_END_RE = re.compile(r"[.!?…]+[\"')\]]*$")
CLAUSE_END_RE = re.compile(r"[,;:—–-]+[\"')\]]*$")
HEADER_WORD_RE = re.compile(r"^(psalms?|chapters?|verses?|parts?|v\d+|\d+|[—–-]+|to|and)$", re.IGNORECASE)


@dataclass
class TimedWord:
    text: str
    start: float
    end: float
    break_after: bool = False


def isolate_vocals_demucs(audio_path: Path, work_dir: Path, model: str = "htdemucs") -> Path:
    """Separate vocals from accompaniment using Meta Demucs on CPU."""
    print(f"Isolating singing vocals with Demucs ({model})...", flush=True)
    t0 = time.time()
    cmd = [
        sys.executable,
        "-m",
        "demucs.separate",
        "--two-stems=vocals",
        "-n",
        model,
        "--shifts",
        "0",
        "--segment",
        "7",
        "-o",
        str(work_dir),
        str(audio_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(
            f"WARNING: Demucs failed (exit {res.returncode}); falling back to mixed audio.\n"
            f"{res.stderr[-400:]}",
            flush=True,
        )
        return audio_path

    candidates = list(work_dir.rglob("vocals.wav"))
    if not candidates:
        print("WARNING: Demucs produced no vocals.wav; falling back to mixed audio.", flush=True)
        return audio_path

    vocals_path = candidates[0]
    print(f"Vocals isolated in {time.time() - t0:.1f}s -> {vocals_path}", flush=True)
    return vocals_path


def _extract_words_from_stable_result(result) -> List[TimedWord]:
    words: List[TimedWord] = []
    for seg in getattr(result, "segments", []) or []:
        seg_words = getattr(seg, "words", None) or []
        for idx, w in enumerate(seg_words):
            txt = (getattr(w, "word", "") or "").strip()
            if not txt:
                continue
            start = max(0.0, float(getattr(w, "start", 0.0) or 0.0))
            end = max(start + 0.04, float(getattr(w, "end", start + 0.14) or (start + 0.14)))
            brk = idx == len(seg_words) - 1
            words.append(TimedWord(text=txt, start=start, end=end, break_after=brk))
    return words


def align_with_stable_ts(
    audio_path: Path,
    lyrics_text: str,
    model_name: str,
    device: str = "cpu",
) -> List[TimedWord]:
    import stable_whisper

    print(f"Loading stable-ts model '{model_name}' on {device} for exact forced alignment...", flush=True)
    t0 = time.time()
    model = stable_whisper.load_model(model_name, device=device)

    lines = [ln.strip() for ln in lyrics_text.splitlines() if ln.strip()]
    clean_lyrics = "\n".join(lines)

    print(f"Force-aligning {len(clean_lyrics.split())} exact lyric words ({len(lines)} lines)...", flush=True)
    try:
        result = model.align(
            str(audio_path),
            clean_lyrics,
            language="en",
            vad=False,
            only_voice_freq=True,
            regroup=False,
            original_split=True,
            suppress_silence=True,
            demucs=False,
        )
    except TypeError:
        result = model.align(
            str(audio_path),
            clean_lyrics,
            language="en",
            regroup=False,
            original_split=True,
        )
    words = _extract_words_from_stable_result(result)
    print(f"Forced alignment complete in {time.time() - t0:.1f}s ({len(words)} timed words).", flush=True)
    return words


def transcribe_with_stable_ts(
    audio_path: Path,
    model_name: str,
    device: str = "cpu",
) -> List[TimedWord]:
    import stable_whisper

    print(f"Loading stable-ts model '{model_name}' on {device} for fallback transcription...", flush=True)
    t0 = time.time()
    model = stable_whisper.load_model(model_name, device=device)
    result = model.transcribe(
        str(audio_path),
        language="en",
        vad=False,
        only_voice_freq=True,
        word_timestamps=True,
        condition_on_previous_text=False,
    )
    words = _extract_words_from_stable_result(result)
    print(f"Fallback transcription complete in {time.time() - t0:.1f}s ({len(words)} timed words).", flush=True)
    return words


def _default_min_words(max_words: int) -> int:
    if max_words <= 8:
        return max(2, max_words - 2)
    return max(10, min(max_words - 6, int(round(max_words * 0.65))))


def _default_max_chars(max_words: int) -> int:
    return max(42, max_words * 7)


def _default_line_wrap_chars(font_size: int, usable_width_px: int) -> int:
    # Reserve padding inside the card
    inner_px = max(400, usable_width_px - 168)
    return max(18, min(60, int(round(inner_px / (font_size * 0.61)))))


def group_phrases(
    words: Sequence[TimedWord],
    max_words: int = 30,
    min_words: Optional[int] = None,
    max_chars: Optional[int] = None,
    pause_break_sec: float = 4.5,
) -> List[List[TimedWord]]:
    """
    Group timed words into comfortable full-screen lyric blocks (typically 20-30 words).

    - Prefers breaking at sentence endings, then clause punctuation or original lyric
      line breaks once `min_words` is reached.
    - Looks slightly ahead (up to 4 words) to finish an imminent sentence instead of
      leaving a 1-3 word tail on the next page.
    - Keeps lyrics visible across short singing pauses; only forces a break on long
      instrumental gaps exceeding `pause_break_sec`.
    - Merges tiny trailing orphan pages into the preceding block.
    """
    if not words:
        return []

    eff_min = _default_min_words(max_words) if min_words is None else max(1, min(min_words, max_words))
    eff_chars = _default_max_chars(max_words) if max_chars is None else max(24, max_chars)

    phrases: List[List[TimedWord]] = []
    cur: List[TimedWord] = []
    cur_chars = 0
    n = len(words)
    i = 0

    while i < n:
        w = words[i]
        gap = (w.start - cur[-1].end) if cur else 0.0
        add_len = len(w.text) + (1 if cur else 0)

        # Hard break on long instrumental pause
        if cur and gap > pause_break_sec:
            phrases.append(cur)
            cur = []
            cur_chars = 0
            continue

        at_limit = bool(cur) and (len(cur) >= max_words or cur_chars + add_len > eff_chars)

        if at_limit:
            # Look ahead up to 4 words to finish an imminent sentence on this same screen
            lookahead_end = None
            la_chars = cur_chars
            for off in range(0, min(4, n - i)):
                lw = words[i + off]
                la_gap = lw.start - (cur[-1].end if off == 0 else words[i + off - 1].end)
                if la_gap > pause_break_sec:
                    break
                la_chars += len(lw.text) + 1
                if len(cur) + off + 1 > max_words + 4 or la_chars > eff_chars + 34:
                    break
                if SENTENCE_END_RE.search(lw.text):
                    lookahead_end = off + 1
                    break

            if lookahead_end is not None:
                for off in range(lookahead_end):
                    cur.append(words[i + off])
                phrases.append(cur)
                cur = []
                cur_chars = 0
                i += lookahead_end
                continue

            # Backtrack inside cur to the cleanest sentence, clause, or lyric line boundary
            cut = None
            min_cut = max(1, min(eff_min, len(cur)))
            for j in range(len(cur) - 1, min_cut - 2, -1):
                if SENTENCE_END_RE.search(cur[j].text):
                    cut = j + 1
                    break
            if cut is None:
                for j in range(len(cur) - 1, min_cut - 2, -1):
                    if CLAUSE_END_RE.search(cur[j].text):
                        cut = j + 1
                        break
            if cut is None:
                for j in range(len(cur) - 1, min_cut - 2, -1):
                    if cur[j].break_after:
                        cut = j + 1
                        break

            if cut is not None and 0 < cut < len(cur):
                phrases.append(cur[:cut])
                cur = cur[cut:]
                cur_chars = sum(len(x.text) for x in cur) + max(0, len(cur) - 1)
                continue

            phrases.append(cur)
            cur = []
            cur_chars = 0
            continue

        cur.append(w)
        cur_chars += len(w.text) + (1 if len(cur) > 1 else 0)
        i += 1

        # Soft break at a clean sentence end once we're comfortably in the target window
        if i < n and len(cur) >= eff_min:
            next_gap = words[i].start - cur[-1].end
            if next_gap <= pause_break_sec:
                prev_txt = cur[-1].text
                if SENTENCE_END_RE.search(prev_txt) and len(cur) >= max(eff_min, int(round(max_words * 0.72))):
                    phrases.append(cur)
                    cur = []
                    cur_chars = 0
                elif (
                    len(cur) >= max(eff_min + 4, int(round(max_words * 0.86)))
                    and (CLAUSE_END_RE.search(prev_txt) or cur[-1].break_after)
                ):
                    phrases.append(cur)
                    cur = []
                    cur_chars = 0

    if cur:
        phrases.append(cur)

    # Merge tiny trailing orphan page (< 8 words) into previous page so the ending stays readable
    if len(phrases) >= 2 and len(phrases[-1]) < 8:
        merged_words = len(phrases[-2]) + len(phrases[-1])
        merged_chars = len(" ".join(x.text for x in phrases[-2] + phrases[-1]))
        prev_gap = phrases[-1][0].start - phrases[-2][-1].end
        if len(phrases[-1]) <= 3 or (
            prev_gap <= pause_break_sec + 2.0
            and merged_words <= max_words + 8
            and merged_chars <= eff_chars + 55
        ):
            phrases[-2] = phrases[-2] + phrases[-1]
            phrases.pop()

    # Also avoid a tiny orphan penultimate page caused by a long intro break
    if len(phrases) >= 2 and len(phrases[0]) <= 3:
        first_gap = phrases[1][0].start - phrases[0][-1].end
        if first_gap <= pause_break_sec and len(phrases[0]) + len(phrases[1]) <= max_words + 6:
            phrases[1] = phrases[0] + phrases[1]
            phrases.pop(0)

    return phrases


def _detect_opening_header_end(phrase: Sequence[TimedWord]) -> Optional[int]:
    """
    Detect an opening title line like 'Psalms chapter 1 verse 1 to 6' so it renders
    cleanly on its own top line rather than colliding with the first sung lyric word.
    """
    if len(phrase) < 4:
        return None
    limit = min(9, len(phrase) - 2)
    first = phrase[0].text.strip(".,:;\"'“”‘’()[]").lower()
    if first not in ("psalm", "psalms", "song", "chapter"):
        return None
    end_idx = 0
    for idx in range(limit):
        cleaned = phrase[idx].text.strip(".,:;\"'“”‘’()[]")
        if HEADER_WORD_RE.match(cleaned) or phrase[idx].break_after and idx <= 6:
            if HEADER_WORD_RE.match(cleaned):
                end_idx = idx + 1
            else:
                break
        else:
            break
    if 2 <= end_idx < len(phrase) - 1:
        line_len = len(" ".join(w.text for w in phrase[:end_idx]))
        if line_len <= 44:
            return end_idx
    return None


def wrap_phrase_lines(
    phrase: Sequence[TimedWord],
    line_wrap_chars: int = 44,
    is_first_phrase: bool = False,
) -> List[Tuple[int, int]]:
    """
    Split a phrase into visually balanced multi-line spans using dynamic programming.
    Respects opening Psalm header lines, punctuation, and natural lyric line breaks.
    """
    n = len(phrase)
    if n == 0:
        return []

    spans: List[Tuple[int, int]] = []
    start_offset = 0

    if is_first_phrase:
        hdr_end = _detect_opening_header_end(phrase)
        if hdr_end is not None:
            spans.append((0, hdr_end))
            start_offset = hdr_end

    rem = phrase[start_offset:]
    m = len(rem)
    if m == 0:
        return spans

    words = [w.text for w in rem]
    total_len = sum(len(x) for x in words) + max(0, m - 1)
    if total_len <= line_wrap_chars:
        spans.append((start_offset, start_offset + m))
        return spans

    target_lines = max(2, math.ceil(total_len / max(12, line_wrap_chars)))
    target_len = total_len / target_lines

    inf = 1e18
    dp = [inf] * (m + 1)
    nxt = [m] * (m + 1)
    dp[m] = 0.0

    for i in range(m - 1, -1, -1):
        line_len = 0
        for j in range(i + 1, m + 1):
            line_len += len(words[j - 1]) + (1 if j - 1 > i else 0)
            if j > i + 1 and line_len > line_wrap_chars + 5:
                break
            over = max(0, line_len - line_wrap_chars)
            diff = line_len - target_len
            cost = diff * diff + (over * over * 28.0)

            if j < m:
                prev_word = rem[j - 1]
                if SENTENCE_END_RE.search(prev_word.text):
                    cost -= 42.0
                elif CLAUSE_END_RE.search(prev_word.text):
                    cost -= 22.0
                elif prev_word.break_after:
                    cost -= 16.0
                # Strongly discourage leaving a single-word widow on the last line
                if m - j == 1 and line_len > 14:
                    cost += 260.0

            if cost + dp[j] < dp[i]:
                dp[i] = cost + dp[j]
                nxt[i] = j

    idx = 0
    while idx < m:
        spans.append((start_offset + idx, start_offset + nxt[idx]))
        idx = nxt[idx]
    return spans


def _load_pil_font(font_name: str, font_size: int):
    """Best-effort PIL TrueType font loader for pixel-exact obsidian card sizing."""
    try:
        from PIL import ImageFont
    except ImportError:
        return None

    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    ]
    # Also try fc-match for custom font names
    try:
        res = subprocess.run(
            ["fc-match", "-f", "%{file}", f"{font_name}:bold"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        fp = res.stdout.strip()
        if fp:
            candidates.insert(0, fp)
    except Exception:
        pass

    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, font_size)
            except Exception:
                continue
    return None


def _estimate_text_width_px(text: str, font_size: int, pil_font=None) -> float:
    if pil_font is not None:
        try:
            bbox = pil_font.getbbox(text)
            return float(bbox[2] - bbox[0])
        except Exception:
            pass
    # Accurate fallback metrics for bold DejaVu Sans
    units = 0.0
    for ch in text:
        if ch == " ":
            units += 0.34
        elif ch in "ilIjtf r.,:;!'’\"|()[]":
            units += 0.37
        elif ch in "mwMW@%—–":
            units += 0.88
        elif ch.isupper():
            units += 0.70
        elif ch.isdigit():
            units += 0.62
        else:
            units += 0.60
    return units * font_size


def _rounded_rect_ass_path(x: int, y: int, rw: int, rh: int, rad: int) -> str:
    rad = max(0, min(rad, rw // 2, rh // 2))
    k = int(round(rad * 0.55228))
    x1, y1 = x + rw, y + rh
    return (
        f"m {x + rad} {y} "
        f"l {x1 - rad} {y} "
        f"b {x1 - rad + k} {y} {x1} {y + rad - k} {x1} {y + rad} "
        f"l {x1} {y1 - rad} "
        f"b {x1} {y1 - rad + k} {x1 - rad + k} {y1} {x1 - rad} {y1} "
        f"l {x + rad} {y1} "
        f"b {x + rad - k} {y1} {x} {y1 - rad + k} {x} {y1 - rad} "
        f"l {x} {y + rad} "
        f"b {x} {y + rad - k} {x + rad - k} {y} {x + rad} {y}"
    )


def _escape_ass(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")


def _format_ass_time(seconds: float) -> str:
    total_cs = max(0, int(round(seconds * 100)))
    h, rem = divmod(total_cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _format_srt_time(seconds: float) -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    h, rem = divmod(total_ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _render_styled_phrase(
    phrase: Sequence[TimedWord],
    spans: Sequence[Tuple[int, int]],
    active_idx: int,
    spoken_up_to: int,
) -> str:
    """
    Build ASS dialogue text for one frame state.
    - active_idx: index highlighted in warm gold (-1 during resting mid-page pauses)
    - spoken_up_to: all indices <= spoken_up_to (and != active_idx) are silver-white
    """
    line_strs: List[str] = []
    for a, b in spans:
        parts: List[str] = []
        for k in range(a, b):
            if k > a:
                parts.append(" ")
            esc = _escape_ass(phrase[k].text)
            if k == active_idx:
                parts.append(f"{{\\c{COLOR_ACTIVE_WORD}}}{esc}")
            elif k <= spoken_up_to:
                parts.append(f"{{\\c{COLOR_SPOKEN_WORD}}}{esc}")
            else:
                parts.append(f"{{\\c{COLOR_UPCOMING_WORD}}}{esc}")
        line_strs.append("".join(parts))
    return r"\N".join(line_strs)


def write_ass_subtitles(
    phrases: Sequence[Sequence[TimedWord]],
    output_path: Path,
    pause_clear_sec: float = 4.5,
    font_name: str = "DejaVu Sans",
    font_size: int = 58,
    alignment: int = 5,
    margin_v: int = 0,
    margin_l: int = 100,
    margin_r: int = 100,
    play_res_x: int = 1920,
    play_res_y: int = 1080,
    line_wrap_chars: Optional[int] = None,
    center_y: Optional[int] = None,
) -> int:
    usable_w = max(480, play_res_x - margin_l - margin_r)
    eff_wrap = (
        _default_line_wrap_chars(font_size, usable_w)
        if not line_wrap_chars
        else line_wrap_chars
    )

    # Position the lyric card cleanly in the lower-middle safe zone below title & SGSS
    cx = play_res_x // 2
    if center_y is not None and center_y > 0:
        cy = center_y
    elif alignment in (1, 2, 3):
        cy = play_res_y - max(180, margin_v + 170)
    else:
        cy = int(round(play_res_y * 0.615))  # ~664px on 1080p

    pil_font = _load_pil_font(font_name, font_size)

    header = "\n".join([
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "ScaledBorderAndShadow: yes",
        "WrapStyle: 2",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding"
        ),
        (
            f"Style: Card,{font_name},10,&H00000000&,&H00000000&,&H00000000&,&H00000000&,"
            "0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1"
        ),
        (
            f"Style: ReadAlong,{font_name},{font_size},{COLOR_UPCOMING_WORD},"
            f"{COLOR_ACTIVE_WORD},&H9006090F&,&H9006090F&,"
            f"-1,0,0,0,100,100,0,0,1,2,2,{alignment},{margin_l},{margin_r},{margin_v},1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])

    num_phrases = len(phrases)
    phrase_bounds: List[Tuple[float, float]] = []
    for p_idx, phrase in enumerate(phrases):
        if not phrase:
            phrase_bounds.append((0.0, 0.0))
            continue
        p_start = phrase[0].start
        if p_idx == 0 or (p_start - phrases[p_idx - 1][-1].end) >= 0.12:
            # Show the page slightly early so first-time listeners can read ahead effortlessly
            lead = 0.25 if p_idx == 0 or (p_start - phrases[p_idx - 1][-1].end) >= 0.45 else 0.08
            prev_limit = phrase_bounds[-1][1] if phrase_bounds else 0.0
            p_start = max(prev_limit, max(0.0, p_start - lead))
        else:
            p_start = max(phrase_bounds[-1][1], p_start) if phrase_bounds else p_start

        p_end = phrase[-1].end + 0.55
        if p_idx + 1 < num_phrases and phrases[p_idx + 1]:
            next_start = phrases[p_idx + 1][0].start
            gap = next_start - phrase[-1].end
            if gap <= pause_clear_sec:
                p_end = max(phrase[-1].end + 0.10, next_start - 0.05)
            else:
                p_end = min(phrase[-1].end + 1.10, max(phrase[-1].end + 0.10, next_start - 0.25))
        phrase_bounds.append((p_start, max(p_start + 0.08, p_end)))

    events: List[str] = []
    prev_ev_end = 0.0
    text_event_count = 0

    for p_idx, phrase in enumerate(phrases):
        if not phrase:
            continue
        spans = wrap_phrase_lines(phrase, line_wrap_chars=eff_wrap, is_first_phrase=(p_idx == 0))
        p_start, p_end = phrase_bounds[p_idx]

        # Measure pixel geometry once per page so the obsidian card stays 100% steady
        line_texts = [" ".join(w.text for w in phrase[a:b]) for a, b in spans]
        max_line_px = max(
            (_estimate_text_width_px(lt, font_size, pil_font) for lt in line_texts),
            default=400.0,
        )
        card_w = int(min(play_res_x - 96, max(640, round(max_line_px + 156))))
        # libass DejaVu Sans bold renders close to 1.01x font_size per line
        text_h = len(spans) * font_size * 1.02
        card_h = int(min(play_res_y - 340, max(120, round(text_h + 74))))

        # Clamp vertical center so card never overlaps the top title/SGSS area (~290px)
        min_cy = 315 + card_h // 2
        max_cy = play_res_y - 52 - card_h // 2
        eff_cy = max(min_cy, min(max_cy, cy)) if max_cy >= min_cy else (play_res_y // 2)

        x0 = cx - card_w // 2
        y0 = eff_cy - card_h // 2
        rad = min(28, max(16, int(round(font_size * 0.42))))
        rect_path = _rounded_rect_ass_path(x0, y0, card_w, card_h, rad)

        events.append(
            f"Dialogue: 0,{_format_ass_time(p_start)},{_format_ass_time(p_end)},"
            f"Card,,0,0,0,,{{\\an7\\pos(0,0)\\bord0\\shad0\\1c{BOX_BG_BGR}\\1a{BOX_BG_ALPHA}\\p1}}"
            f"{rect_path}{{\\p0}}"
        )

        # Slight text nudge up (-3px) optically centers DejaVu Sans ascenders/descenders
        pos_tag = f"{{\\an5\\pos({cx},{eff_cy - 3})}}"

        # Brief lead-in before word 0 lights up so viewers see upcoming words ready to sing
        if phrase[0].start - p_start >= 0.08:
            lead_end = phrase[0].start
            body = _render_styled_phrase(phrase, spans, active_idx=-1, spoken_up_to=-1)
            events.append(
                f"Dialogue: 1,{_format_ass_time(p_start)},{_format_ass_time(lead_end)},"
                f"ReadAlong,,0,0,0,,{pos_tag}{body}"
            )
            prev_ev_end = lead_end
            text_event_count += 1

        for w_idx, word in enumerate(phrase):
            ev_start = max(prev_ev_end, p_start if w_idx == 0 else word.start)
            if w_idx + 1 < len(phrase):
                next_start = phrase[w_idx + 1].start
                gap = next_start - word.end
                if gap > 1.0:
                    # Gold highlight rests shortly after sung word during mid-page pauses
                    active_end = min(p_end, min(next_start - 0.02, max(ev_start + 0.06, word.end + 0.25)))
                    if active_end > ev_start:
                        body = _render_styled_phrase(phrase, spans, active_idx=w_idx, spoken_up_to=w_idx - 1)
                        events.append(
                            f"Dialogue: 1,{_format_ass_time(ev_start)},{_format_ass_time(active_end)},"
                            f"ReadAlong,,0,0,0,,{pos_tag}{body}"
                        )
                        text_event_count += 1
                    rest_start = active_end
                    rest_end = min(p_end, next_start)
                    if rest_end > rest_start:
                        body = _render_styled_phrase(phrase, spans, active_idx=-1, spoken_up_to=w_idx)
                        events.append(
                            f"Dialogue: 1,{_format_ass_time(rest_start)},{_format_ass_time(rest_end)},"
                            f"ReadAlong,,0,0,0,,{pos_tag}{body}"
                        )
                        text_event_count += 1
                    prev_ev_end = max(active_end, rest_end)
                    continue
                ev_end = min(p_end, max(ev_start + 0.02, next_start))
            else:
                # Hold last word gold briefly, then settle to spoken silver until page ends
                tail_active = min(p_end, max(ev_start + 0.06, word.end + 0.30))
                if tail_active > ev_start:
                    body = _render_styled_phrase(phrase, spans, active_idx=w_idx, spoken_up_to=w_idx - 1)
                    events.append(
                        f"Dialogue: 1,{_format_ass_time(ev_start)},{_format_ass_time(tail_active)},"
                        f"ReadAlong,,0,0,0,,{pos_tag}{body}"
                    )
                    text_event_count += 1
                if p_end - tail_active >= 0.08:
                    body = _render_styled_phrase(phrase, spans, active_idx=-1, spoken_up_to=w_idx)
                    events.append(
                        f"Dialogue: 1,{_format_ass_time(tail_active)},{_format_ass_time(p_end)},"
                        f"ReadAlong,,0,0,0,,{pos_tag}{body}"
                    )
                    text_event_count += 1
                prev_ev_end = max(tail_active, p_end)
                continue

            if ev_end <= ev_start:
                continue
            prev_ev_end = ev_end
            body = _render_styled_phrase(phrase, spans, active_idx=w_idx, spoken_up_to=w_idx - 1)
            events.append(
                f"Dialogue: 1,{_format_ass_time(ev_start)},{_format_ass_time(ev_end)},"
                f"ReadAlong,,0,0,0,,{pos_tag}{body}"
            )
            text_event_count += 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(header + "\n" + "\n".join(events) + "\n", encoding="utf-8")
    return text_event_count


def write_srt_subtitles(
    phrases: Sequence[Sequence[TimedWord]],
    output_path: Path,
    pause_clear_sec: float = 4.5,
    line_wrap_chars: int = 44,
) -> int:
    blocks: List[str] = []
    num_phrases = len(phrases)
    for idx, phrase in enumerate(phrases, start=1):
        if not phrase:
            continue
        start = phrase[0].start
        end = phrase[-1].end + 0.55
        if idx < num_phrases and phrases[idx]:
            next_start = phrases[idx][0].start
            if next_start - phrase[-1].end <= pause_clear_sec:
                end = max(phrase[-1].end + 0.10, next_start - 0.05)
        spans = wrap_phrase_lines(phrase, line_wrap_chars=line_wrap_chars, is_first_phrase=(idx == 1))
        body = "\n".join(" ".join(w.text for w in phrase[a:b]) for a, b in spans)
        blocks.append(f"{idx}\n{_format_srt_time(start)} --> {_format_srt_time(end)}\n{body}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return len(blocks)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Force-align exact lyrics (with optional Demucs vocal isolation) into multi-line .ass/.srt subtitles."
    )
    p.add_argument("--audio", required=True, help="Input audio MP3/WAV path.")
    p.add_argument("--lyrics", default="", help="Exact lyrics .txt file for forced alignment.")
    p.add_argument("--output", required=True, help="Output .ass subtitle path.")
    p.add_argument("--srt-output", default="", help="Optional output .srt subtitle path.")
    p.add_argument("--model", default="small.en", help="Whisper / stable-ts model (default: small.en).")
    p.add_argument("--isolate-vocals", action="store_true", help="Isolate vocals using Demucs before alignment.")
    p.add_argument("--demucs-model", default="htdemucs", help="Demucs model name (default: htdemucs).")
    p.add_argument("--max-words", type=int, default=30, help="Target max words per screen (default: 30).")
    p.add_argument("--min-words", type=int, default=0, help="Min words before changing screen (0 = auto).")
    p.add_argument("--max-chars", type=int, default=0, help="Max chars per screen (0 = auto from max-words).")
    p.add_argument("--pause-clear", type=float, default=4.5, help="Seconds of silence before clearing screen (default: 4.5).")
    p.add_argument("--font", default="DejaVu Sans")
    p.add_argument("--font-size", type=int, default=58, help="Overlay caption font size (default: 58).")
    p.add_argument("--alignment", type=int, default=5)
    p.add_argument("--margin-v", type=int, default=0)
    p.add_argument("--margin-l", type=int, default=100)
    p.add_argument("--margin-r", type=int, default=100)
    p.add_argument("--play-res-x", type=int, default=1920)
    p.add_argument("--play-res-y", type=int, default=1080)
    p.add_argument("--line-wrap-chars", type=int, default=0, help="Chars per wrapped line (0 = auto from font size).")
    p.add_argument("--center-y", type=int, default=0, help="Vertical center px for lyric card (0 = lower-middle safe zone).")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    audio_path = Path(args.audio)
    if not audio_path.is_file():
        print(f"ERROR: Audio input not found: {audio_path}", file=sys.stderr)
        return 1

    lyrics_text = ""
    lyrics_arg = (args.lyrics or "").strip()
    if lyrics_arg:
        lp = Path(lyrics_arg)
        if lp.is_file():
            lyrics_text = lp.read_text(encoding="utf-8").strip()

    with tempfile.TemporaryDirectory(prefix="song_align_") as tmp_dir:
        align_audio = audio_path
        if args.isolate_vocals:
            align_audio = isolate_vocals_demucs(audio_path, Path(tmp_dir), model=args.demucs_model)

        if lyrics_text:
            words = align_with_stable_ts(align_audio, lyrics_text, model_name=args.model)
        else:
            print("No lyrics file provided; running stable-ts transcription fallback...", flush=True)
            words = transcribe_with_stable_ts(align_audio, model_name=args.model)

    if not words:
        print("ERROR: No timed words produced.", file=sys.stderr)
        return 1

    usable_w = max(480, args.play_res_x - args.margin_l - args.margin_r)
    eff_min = args.min_words if args.min_words > 0 else None
    eff_chars = args.max_chars if args.max_chars > 0 else None
    eff_wrap = (
        args.line_wrap_chars
        if args.line_wrap_chars > 0
        else _default_line_wrap_chars(args.font_size, usable_w)
    )

    phrases = group_phrases(
        words,
        max_words=args.max_words,
        min_words=eff_min,
        max_chars=eff_chars,
        pause_break_sec=args.pause_clear,
    )
    ass_count = write_ass_subtitles(
        phrases,
        Path(args.output),
        pause_clear_sec=args.pause_clear,
        font_name=args.font,
        font_size=args.font_size,
        alignment=args.alignment,
        margin_v=args.margin_v,
        margin_l=args.margin_l,
        margin_r=args.margin_r,
        play_res_x=args.play_res_x,
        play_res_y=args.play_res_y,
        line_wrap_chars=eff_wrap,
        center_y=(args.center_y if args.center_y > 0 else None),
    )
    avg_words = sum(len(p) for p in phrases) / max(1, len(phrases))
    print(
        f"Wrote {ass_count} live word events across {len(phrases)} lyric screens "
        f"(avg {avg_words:.1f} words/screen, font {args.font_size}pt, wrap {eff_wrap} chars) -> {args.output}"
    )
    if args.srt_output:
        srt_count = write_srt_subtitles(
            phrases,
            Path(args.srt_output),
            pause_clear_sec=args.pause_clear,
            line_wrap_chars=eff_wrap,
        )
        print(f"Wrote {srt_count} SRT cues -> {args.srt_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
