#!/usr/bin/env python3
"""
Generate synchronized centered live-word-highlighted .ass and .srt subtitles
for sung Psalm / song audio using faster-whisper.

Adapted from the audiobook overlay style:
- Centered phrase display (alignment=5, DejaVu Sans, bold, 104pt default)
- Active sung word highlighted in warm gold (#FFD154)
- Previously sung words in crisp soft white (#F5EEE8)
- Upcoming words in pure white (#FFFFFF)
- Deep translucent obsidian pill-less caption box (#0A0F1A @ ~60% opacity)
- vad_filter defaults to False so singing with backing music is preserved
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

COLOR_ACTIVE_WORD = "&H0054D1FF&"    # Warm gold (#FFD154)
COLOR_SPOKEN_WORD = "&H00E8EEF5&"    # Crisp soft white (#F5EEE8)
COLOR_UPCOMING_WORD = "&H00FFFFFF&"  # Pure white (#FFFFFF)
BOX_BG_COLOR = "&H680A0F1A&"         # Deep translucent obsidian (#0A0F1A @ ~60% opacity)

SENTENCE_END_RE = re.compile(r"[.!?…]+[\"')\]]*$")
SECTION_TAG_RE = re.compile(r"^\s*\[[^\]]+\]\s*$")


@dataclass
class TimedWord:
    text: str
    start: float
    end: float
    break_after: bool = False


def norm_word(token: str) -> str:
    s = token.strip().replace("ß", "ss").replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"').lower()
    s = re.sub(r"[^a-z0-9']", "", s)
    return s.strip("'")


def parse_lyrics_tokens(lyrics_path: Path) -> List[Tuple[str, str, bool]]:
    tokens: List[Tuple[str, str, bool]] = []
    for raw in lyrics_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            if tokens:
                tokens[-1] = (tokens[-1][0], tokens[-1][1], True)
            continue
        if SECTION_TAG_RE.match(line):
            if tokens:
                tokens[-1] = (tokens[-1][0], tokens[-1][1], True)
            continue
        words = [w for w in line.split() if w]
        for idx, w in enumerate(words):
            tokens.append((w, norm_word(w), idx == len(words) - 1))
    return tokens


def transcribe_words(
    audio_path: Path,
    model_name: str,
    device: str = "cpu",
    compute_type: str = "int8",
    vad_filter: bool = False,
) -> Tuple[List[TimedWord], float]:
    from faster_whisper import WhisperModel

    print(
        f"Loading faster-whisper model '{model_name}' "
        f"({device}/{compute_type}, vad_filter={vad_filter})...",
        flush=True,
    )
    t0 = time.time()
    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    kwargs = {
        "language": "en",
        "word_timestamps": True,
        "vad_filter": vad_filter,
        "condition_on_previous_text": False,
    }
    if vad_filter:
        kwargs["vad_parameters"] = {"min_silence_duration_ms": 350}

    segments, info = model.transcribe(str(audio_path), **kwargs)
    duration = float(getattr(info, "duration", 0.0) or 0.0)
    words: List[TimedWord] = []

    for seg in segments:
        seg_words = getattr(seg, "words", None) or []
        for w in seg_words:
            txt = (w.word or "").strip()
            if not txt:
                continue
            start = max(0.0, float(w.start or 0.0))
            end = max(start + 0.05, float(w.end or start + 0.15))
            words.append(TimedWord(text=txt, start=start, end=end))

    print(
        f"Transcribed {len(words)} words across {duration / 60:.2f} min "
        f"in {time.time() - t0:.1f}s.",
        flush=True,
    )
    return words, duration


def align_lyrics_to_whisper(
    lyrics_tokens: Sequence[Tuple[str, str, bool]],
    whisper_words: Sequence[TimedWord],
    total_duration: float,
) -> Tuple[List[TimedWord], float]:
    if not lyrics_tokens or not whisper_words:
        return list(whisper_words), 0.0

    src_norms = [t[1] for t in lyrics_tokens]
    hyp_norms = [norm_word(w.text) for w in whisper_words]
    matcher = difflib.SequenceMatcher(a=src_norms, b=hyp_norms, autojunk=False)
    blocks = matcher.get_matching_blocks()

    anchors: List[Optional[Tuple[float, float]]] = [None] * len(lyrics_tokens)
    matched = 0
    for block in blocks:
        for k in range(block.size):
            si = block.a + k
            hi = block.b + k
            anchors[si] = (whisper_words[hi].start, whisper_words[hi].end)
            matched += 1

    match_ratio = matched / max(1, len(lyrics_tokens))
    # Fill unmatched gaps linearly between neighboring anchors
    n = len(lyrics_tokens)
    out: List[TimedWord] = []
    known_indices = [i for i, a in enumerate(anchors) if a is not None]
    if not known_indices:
        return list(whisper_words), 0.0

    for i in range(n):
        text, _norm, brk = lyrics_tokens[i]
        if anchors[i] is not None:
            st, en = anchors[i]  # type: ignore[misc]
        else:
            prev_idx = max((j for j in known_indices if j < i), default=None)
            next_idx = min((j for j in known_indices if j > i), default=None)
            if prev_idx is not None and next_idx is not None:
                p_end = anchors[prev_idx][1]  # type: ignore[index]
                n_start = anchors[next_idx][0]  # type: ignore[index]
                span = max(0.05, n_start - p_end)
                frac = (i - prev_idx) / (next_idx - prev_idx)
                step = span / max(1, next_idx - prev_idx)
                st = p_end + frac * span
                en = st + max(0.05, step * 0.9)
            elif prev_idx is not None:
                p_end = anchors[prev_idx][1]  # type: ignore[index]
                rem = max(0.2, total_duration - p_end)
                step = rem / max(1, n - prev_idx)
                st = p_end + (i - prev_idx - 1) * step
                en = st + max(0.05, step * 0.9)
            else:
                n_start = anchors[next_idx][0]  # type: ignore[index]
                step = max(0.05, n_start / max(1, next_idx))
                st = max(0.0, i * step)
                en = st + max(0.05, step * 0.9)
        out.append(TimedWord(text=text, start=max(0.0, st), end=max(st + 0.04, en), break_after=brk))

    return out, match_ratio


def group_phrases(
    words: Sequence[TimedWord],
    max_words: int = 6,
    max_chars: int = 40,
    pause_break_sec: float = 0.65,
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
    pause_clear_sec: float = 0.65,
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
        p_end = phrase[-1].end + 0.18
        if p_idx + 1 < num_phrases and phrases[p_idx + 1]:
            next_start = phrases[p_idx + 1][0].start
            gap = next_start - phrase[-1].end
            if gap <= pause_clear_sec:
                p_end = max(phrase[-1].end + 0.04, next_start)
            else:
                p_end = min(phrase[-1].end + 0.28, max(phrase[-1].end + 0.04, next_start - 0.05))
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
    pause_clear_sec: float = 0.65,
    line_wrap_chars: int = 19,
) -> int:
    blocks: List[str] = []
    num_phrases = len(phrases)
    for idx, phrase in enumerate(phrases, start=1):
        if not phrase:
            continue
        start = phrase[0].start
        end = phrase[-1].end + 0.18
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
    p = argparse.ArgumentParser(description="Generate live-word-highlighted .ass/.srt subtitles for songs.")
    p.add_argument("--audio", required=True, help="Input audio WAV/MP3 path.")
    p.add_argument("--lyrics", default="", help="Optional lyrics .txt path for exact spelling alignment.")
    p.add_argument("--output", required=True, help="Output .ass path.")
    p.add_argument("--srt-output", default="", help="Optional output .srt path.")
    p.add_argument("--model", default="base.en", help="faster-whisper model (default: base.en).")
    p.add_argument("--max-words", type=int, default=6)
    p.add_argument("--max-chars", type=int, default=40)
    p.add_argument("--pause-clear", type=float, default=0.65)
    p.add_argument("--font", default="DejaVu Sans")
    p.add_argument("--font-size", type=int, default=104)
    p.add_argument("--alignment", type=int, default=5)
    p.add_argument("--margin-v", type=int, default=0)
    p.add_argument("--margin-l", type=int, default=90)
    p.add_argument("--margin-r", type=int, default=90)
    p.add_argument("--play-res-x", type=int, default=1920)
    p.add_argument("--play-res-y", type=int, default=1080)
    p.add_argument("--line-wrap-chars", type=int, default=19)
    p.add_argument("--vad-filter", action="store_true", help="Enable Whisper VAD filter (off by default for music).")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    audio_path = Path(args.audio)
    if not audio_path.is_file():
        print(f"ERROR: Audio input not found: {audio_path}", file=sys.stderr)
        return 1

    whisper_words, duration = transcribe_words(
        audio_path,
        model_name=args.model,
        vad_filter=bool(args.vad_filter),
    )
    if not whisper_words:
        print("ERROR: No sung words detected in audio.", file=sys.stderr)
        return 1

    final_words = whisper_words
    lyrics_arg = (args.lyrics or "").strip()
    if lyrics_arg:
        lyrics_path = Path(lyrics_arg)
        if lyrics_path.is_file():
            tokens = parse_lyrics_tokens(lyrics_path)
            aligned, ratio = align_lyrics_to_whisper(tokens, whisper_words, total_duration=duration)
            print(f"Lyrics alignment ratio: {ratio * 100:.1f}%", flush=True)
            if ratio >= 0.30:
                final_words = aligned
            else:
                print("WARNING: Alignment ratio < 30%; using Whisper lyrics directly.", flush=True)

    phrases = group_phrases(
        final_words,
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
