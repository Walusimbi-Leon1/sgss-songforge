#!/usr/bin/env python3
"""
Extract exact song lyrics from Songs.docx for a given Psalm number (and optional part)
using only the Python standard library (zipfile + xml.etree.ElementTree).
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

W_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
SONG_HEADER_RE = re.compile(r"^Song\s+(\d+)\b", re.I)
VERSION_HEADER_RE = re.compile(r"^Version\s+([\d.]+)\b", re.I)
META_PREFIX_RE = re.compile(
    r"^(Date|Description|Composed by|Written by|Created by|Title|Album|Genre|Year|Notes?)\s*:",
    re.I,
)
BRACKET_TAG_RE = re.compile(r"^\s*\[[^\]]+\]\s*$")
INLINE_BRACKET_RE = re.compile(
    r"\[(?:verse|chorus|pre-?chorus|bridge|outro|intro|hook|ref|refrain|\d+)[^\]]*\]",
    re.I,
)


@dataclass
class DocSong:
    song_num: int
    version: str = ""
    description: str = ""
    lyrics_lines: List[str] = field(default_factory=list)


def read_docx_paragraphs(docx_path: Path) -> List[str]:
    with zipfile.ZipFile(docx_path) as zf:
        xml_data = zf.read("word/document.xml")
    root = ET.fromstring(xml_data)
    paras: List[str] = []
    for p in root.findall(".//w:p", W_NS):
        texts = [t.text for t in p.findall(".//w:t", W_NS) if t.text]
        line = "".join(texts).strip()
        if line:
            paras.append(line)
    return paras


def parse_songs(paras: List[str]) -> List[DocSong]:
    """
    Parse every Song / Version entry separately.
    Multi-paragraph Description blocks are discarded safely by resetting lyrics
    whenever a metadata key (Composed by / Written by / Created by) appears.
    """
    songs: List[DocSong] = []
    current: Optional[DocSong] = None
    current_song_num = 0
    in_meta = False

    def flush():
        nonlocal current
        if current is not None and current.lyrics_lines:
            songs.append(current)
        current = None

    for line in paras:
        sm = SONG_HEADER_RE.match(line)
        if sm and len(line) < 28:
            flush()
            current_song_num = int(sm.group(1))
            current = DocSong(song_num=current_song_num)
            in_meta = True
            continue

        vm = VERSION_HEADER_RE.match(line)
        if vm and len(line) < 28:
            if current is not None and (current.version or current.lyrics_lines):
                # Start a fresh entry for the next Version (e.g. Version 27.2)
                prev_num = current.song_num
                flush()
                current = DocSong(song_num=prev_num, version=vm.group(1))
            elif current is not None:
                current.version = vm.group(1)
            else:
                current = DocSong(song_num=current_song_num, version=vm.group(1))
            in_meta = True
            continue

        if current is None:
            continue

        if META_PREFIX_RE.match(line):
            lower = line.lower()
            if lower.startswith("description:"):
                current.description = line.split(":", 1)[1].strip()
            # Anything seen before Composed/Written/Created was part of a multi-line Description
            if lower.startswith(("composed by:", "written by:", "created by:")):
                current.lyrics_lines = []
            in_meta = True
            continue

        if in_meta:
            # Skip continuation lines of a multi-paragraph Description until we hit Created/Written/Composed
            if current.description and not current.lyrics_lines:
                # If the line starts with [1] or looks like description continuation right after Description:
                # we keep going until a metadata tag resets or line looks like a real heading/lyric.
                pass
            in_meta = False

        if BRACKET_TAG_RE.match(line):
            continue
        cleaned = INLINE_BRACKET_RE.sub("", line).strip()
        cleaned = re.sub(r"^[,;:\s]+", "", cleaned).strip()
        cleaned = cleaned.replace("\u00a0", " ")
        cleaned = re.sub(r"\s{2,}", " ", cleaned)
        if cleaned:
            current.lyrics_lines.append(cleaned)

    flush()
    return songs


def psalm_match_score(song: DocSong, target_psalm: int, target_part: Optional[int] = None) -> int:
    desc = song.description
    first_line = song.lyrics_lines[0] if song.lyrics_lines else ""
    haystack = f"{desc} | {first_line}"

    patterns = [
        rf"\bpsalms?\s*[\(\[]?\s*chapter\s*{target_psalm}\b(?!\d)",
        rf"\bpsalms?\s+{target_psalm}\s*:\s*\d+",
        rf"\bpsalms?\s+{target_psalm}\b(?!\d)",
    ]
    matched = False
    score = 0
    for idx, pat in enumerate(patterns):
        if re.search(pat, haystack, re.I):
            matched = True
            score = 100 - idx * 10
            break
    if not matched or not song.lyrics_lines:
        return 0

    total_words = sum(len(l.split()) for l in song.lyrics_lines)
    if total_words < 15:
        return 0

    if re.search(rf"^\s*[\(\[]?\s*psalms?\b.*\b{target_psalm}\b(?!\d)", desc, re.I):
        score += 30
    if len(song.lyrics_lines) >= 4:
        score += 15
    if target_part is not None and re.search(rf"\bpart\s*{target_part}\b", haystack, re.I):
        score += 40
    # Prefer entries without stray bracket remnants
    if any("[" in l for l in song.lyrics_lines[:3]):
        score -= 5
    return score


def find_psalm_lyrics(
    docx_path: Path,
    psalm: int,
    part: Optional[int] = None,
) -> Optional[DocSong]:
    paras = read_docx_paragraphs(docx_path)
    songs = parse_songs(paras)
    scored: List[Tuple[int, DocSong]] = []
    for s in songs:
        sc = psalm_match_score(s, psalm, part)
        if sc > 0:
            scored.append((sc, s))
    if not scored:
        return None
    scored.sort(key=lambda pair: (pair[0], len(pair[1].lyrics_lines)), reverse=True)
    return scored[0][1]


def main() -> int:
    p = argparse.ArgumentParser(description="Extract exact Psalm lyrics from Songs.docx.")
    p.add_argument("--docx", required=True, help="Path to Songs.docx")
    p.add_argument("--psalm", type=int, required=True, help="Psalm number (1..150)")
    p.add_argument("--part", type=int, default=None, help="Optional part number for multi-part Psalms")
    p.add_argument("--output", required=True, help="Output lyrics .txt path")
    p.add_argument("--list-matches", action="store_true", help="Print candidate preview")
    args = p.parse_args()

    docx_path = Path(args.docx)
    if not docx_path.is_file():
        print(f"ERROR: Songs.docx not found at {docx_path}", file=sys.stderr)
        return 1

    match = find_psalm_lyrics(docx_path, args.psalm, args.part)
    if match is None:
        print(f"WARNING: No lyrics found for Psalm {args.psalm} in {docx_path}", file=sys.stderr)
        return 2

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(match.lyrics_lines) + "\n", encoding="utf-8")

    words = sum(len(l.split()) for l in match.lyrics_lines)
    print(
        f"Extracted Psalm {args.psalm} from Song {match.song_num} (v{match.version}): "
        f"{len(match.lyrics_lines)} lines, {words} words -> {out_path}"
    )
    if args.list_matches:
        print("--- PREVIEW ---")
        print("\n".join(match.lyrics_lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
