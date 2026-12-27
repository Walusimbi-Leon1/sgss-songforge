#!/usr/bin/env python3
"""
Generate tightly synchronized centered live-word-highlighted .ass and .srt subtitles
for sung Psalm / song audio.

Alignment stack (in priority order):
1. Optional Demucs vocal isolation (separates singing from backing music).
2. stable-ts (stable_whisper) forced alignment against exact lyrics from Songs.docx
   -> 100% accurate words, zero hallucinations, strong singing timestamp lock.
3. Fallback: stable_whisper / faster-whisper transcription when no lyrics are supplied.

Overlay styling matches the audiobook text-overlay system:
- Centered phrase display (alignment=5, DejaVu Sans, bold, 104pt default)
- Active sung word highlighted in warm gold (#FFD154)
- Previously sung words in crisp soft white (#F5EEE8)
- Upcoming words in pure white (#FFFFFF)
- Deep translucent obsidian caption box (#0A0F1A @ ~60% opacity)
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

COLOR_ACTIVE_WORD = "&H0054D1FF&"    # Warm gold (#FFD154)
COLOR_SPOKEN_WORD = "&H00E8EEF5&"    # Crisp soft white (#F5EEE8)
COLOR_UPCOMING_WORD = "&H00FFFFFF&"  # Pure white (#FFFFFF)
BOX_BG_COLOR = "&H680A0F1A&"         # Deep translucent obsidian (#0A0F1A @ ~60% opacity)

SENTENCE_END_RE = re.compile(r"[.!?…]+[\"')\]]*$")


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


def _extract_words_from_stable_result(result, line_break_tokens: Optional[set] = None) -> List[TimedWord]:
    words: List[TimedWord] = []
    for seg in getattr(result, "segments", []) or []:
        seg_words = getattr(seg, "words", None) or []
        for idx, w in enumerate(seg_words):
            txt = (getattr(w, "word", "") or "").strip()
            if not txt:
                continue
            start = max(0.0, float(getattr(w, "start", 0.0) or 0.0))
            end = max(start + 0.04, float(getattr(w, "end", start + 0.14) or (start + 0.14)))
            # Keep original line boundaries when stable-ts splits by newline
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

    # Collapse blank lines while preserving lyric line structure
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


def group_phrases(
    words: Sequence[TimedWord],
    max_words: int = 6,
    max_chars: int = 38,
    pause_break_sec: float = 0.70,
) -> List[List[TimedWord]]:
    phrases: List[List[TimedWord]] = []
    cur: List[TimedWord] = []
    cur_chars = 0

    for w in words:
        gap = (w.start - cur[-1].end) if cur else 0.0
        add_len = len(w.text) + (1 if cur else 0)
        should_break = bool(cur) and (
            len(cur) >= max_words
            or cur_chars + add_len > max_chars
            or gap > pause_break_sec
            or cur[-1].break_after
            or bool(SENTENCE_END_RE.search(cur[-1].text))
        )
        if should_break:
            phrases.append(cur)
            cur = []
            cur_chars = 0
        cur.append(w)
        cur_chars += len(w.text) + (1 if len(cur) > 1 else 0)

    if cur:
        phrases.append(cur)
    return phrases


def _choose_line_break(phrase: Sequence[TimedWord], line_wrap_chars: int = 19) -> Optional[int]:
    total = " ".join(w.text for w in phrase)
    if len(phrase) < 2 or len(total) <= line_wrap_chars:
        return None
    best_idx = 1
    best_diff = 10**9
    for idx in range(1, len(phrase)):
        l1 = len(" ".join(w.text for w in phrase[:idx]))
        l2 = len(" ".join(w.text for w in phrase[idx:]))
        diff = abs(l1 - l2)
        if diff < best_diff:
            best_diff = diff
            best_idx = idx
    return best_idx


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


def write_ass_subtitles(
    phrases: Sequence[Sequence[TimedWord]],
    output_path: Path,
    pause_clear_sec: float = 0.70,
    font_name: str = "DejaVu Sans",
    font_size: int = 104,
    alignment: int = 5,
    margin_v: int = 0,
    margin_l: int = 90,
    margin_r: int = 90,
    play_res_x: int = 1920,
    play_res_y: int = 1080,
    line_wrap_chars: int = 19,
) -> int:
    outline_px = max(16, int(round(font_size * 0.28)))
    header = "\n".join([
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "ScaledBorderAndShadow: yes",
        "WrapStyle: 0",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding"
        ),
        (
            f"Style: ReadAlong,{font_name},{font_size},{COLOR_UPCOMING_WORD},"
            f"{COLOR_ACTIVE_WORD},{BOX_BG_COLOR},{BOX_BG_COLOR},"
            f"-1,0,0,0,100,100,0,0,3,{outline_px},0,{alignment},{margin_l},{margin_r},{margin_v},1"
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
            p_start = max(0.0, p_start - 0.03)
        else:
            p_start = max(phrase_bounds[-1][1], p_start) if phrase_bounds else p_start
        p_end = phrase[-1].end + 0.20
        if p_idx + 1 < num_phrases and phrases[p_idx + 1]:
            next_start = phrases[p_idx + 1][0].start
            gap = next_start - phrase[-1].end
            if gap <= pause_clear_sec:
                p_end = max(phrase[-1].end + 0.04, next_start)
            else:
                p_end = min(phrase[-1].end + 0.30, max(phrase[-1].end + 0.04, next_start - 0.05))
        phrase_bounds.append((p_start, max(p_start + 0.04, p_end)))

    events: List[str] = []
    prev_ev_end = 0.0
    for p_idx, phrase in enumerate(phrases):
        if not phrase:
            continue
        split_idx = _choose_line_break(phrase, line_wrap_chars=line_wrap_chars)
        p_start, p_end = phrase_bounds[p_idx]
        for w_idx, word in enumerate(phrase):
            ev_start = max(prev_ev_end, p_start if w_idx == 0 else word.start)
            if w_idx + 1 < len(phrase):
                ev_end = min(p_end, max(ev_start + 0.02, phrase[w_idx + 1].start))
            else:
                ev_end = p_end
            if ev_end <= ev_start:
                continue
            prev_ev_end = ev_end
            parts: List[str] = []
            for k, token in enumerate(phrase):
                if k > 0:
                    parts.append("\\N" if split_idx is not None and k == split_idx else " ")
                esc = _escape_ass(token.text)
                if k == w_idx:
                    parts.append(f"{{\\c{COLOR_ACTIVE_WORD}}}{esc}")
                elif k < w_idx:
                    parts.append(f"{{\\c{COLOR_SPOKEN_WORD}}}{esc}")
                else:
                    parts.append(f"{{\\c{COLOR_UPCOMING_WORD}}}{esc}")
            events.append(
                f"Dialogue: 0,{_format_ass_time(ev_start)},{_format_ass_time(ev_end)},"
                f"ReadAlong,,0,0,0,,{''.join(parts)}"
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(header + "\n" + "\n".join(events) + "\n", encoding="utf-8")
    return len(events)


def write_srt_subtitles(
    phrases: Sequence[Sequence[TimedWord]],
    output_path: Path,
    pause_clear_sec: float = 0.70,
    line_wrap_chars: int = 19,
) -> int:
    blocks: List[str] = []
    num_phrases = len(phrases)
    for idx, phrase in enumerate(phrases, start=1):
        if not phrase:
            continue
        start = phrase[0].start
        end = phrase[-1].end + 0.20
        if idx < num_phrases and phrases[idx]:
            next_start = phrases[idx][0].start
            if next_start - phrase[-1].end <= pause_clear_sec:
                end = max(phrase[-1].end + 0.04, next_start)
        split_idx = _choose_line_break(phrase, line_wrap_chars=line_wrap_chars)
        if split_idx is not None:
            body = (
                " ".join(w.text for w in phrase[:split_idx])
                + "\n"
                + " ".join(w.text for w in phrase[split_idx:])
            )
        else:
            body = " ".join(w.text for w in phrase)
        blocks.append(f"{idx}\n{_format_srt_time(start)} --> {_format_srt_time(end)}\n{body}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return len(blocks)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Force-align exact lyrics (with optional Demucs vocal isolation) into .ass/.srt subtitles."
    )
    p.add_argument("--audio", required=True, help="Input audio MP3/WAV path.")
    p.add_argument("--lyrics", default="", help="Exact lyrics .txt file for forced alignment.")
    p.add_argument("--output", required=True, help="Output .ass subtitle path.")
    p.add_argument("--srt-output", default="", help="Optional output .srt subtitle path.")
    p.add_argument("--model", default="small.en", help="Whisper / stable-ts model (default: small.en).")
    p.add_argument("--isolate-vocals", action="store_true", help="Isolate vocals using Demucs before alignment.")
    p.add_argument("--demucs-model", default="htdemucs", help="Demucs model name (default: htdemucs).")
    p.add_argument("--max-words", type=int, default=6)
    p.add_argument("--max-chars", type=int, default=38)
    p.add_argument("--pause-clear", type=float, default=0.70)
    p.add_argument("--font", default="DejaVu Sans")
    p.add_argument("--font-size", type=int, default=104)
    p.add_argument("--alignment", type=int, default=5)
    p.add_argument("--margin-v", type=int, default=0)
    p.add_argument("--margin-l", type=int, default=90)
    p.add_argument("--margin-r", type=int, default=90)
    p.add_argument("--play-res-x", type=int, default=1920)
    p.add_argument("--play-res-y", type=int, default=1080)
    p.add_argument("--line-wrap-chars", type=int, default=19)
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

    phrases = group_phrases(
        words,
        max_words=args.max_words,
        max_chars=args.max_chars,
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
        line_wrap_chars=args.line_wrap_chars,
    )
    print(f"Wrote {ass_count} live word events across {len(phrases)} phrases -> {args.output}")
    if args.srt_output:
        srt_count = write_srt_subtitles(
            phrases,
            Path(args.srt_output),
            pause_clear_sec=args.pause_clear,
            line_wrap_chars=args.line_wrap_chars,
        )
        print(f"Wrote {srt_count} SRT cues -> {args.srt_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
