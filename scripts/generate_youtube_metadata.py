#!/usr/bin/env python3
"""
Generate a batch-level `YouTube metadata.txt` file containing copy-paste-ready
TITLE, DESCRIPTION, AI disclosure, author bio/links, and hashtags for every video
in a songforge batch release.

Reuses `extract_lyrics_from_docx.py` (when Songs.docx is available) to pull
accurate verse ranges, thematic summaries, and Psalm-specific hashtags so every
batch (Batch 1 through Batch 64+) receives tailored metadata with zero extra API calls.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    import extract_lyrics_from_docx as docx_extractor
except Exception:
    docx_extractor = None  # type: ignore

COMMON_TAGS = [
    "#Walusimbi Leon",
    "#Songs",
    "#sgss",
    "#Psalms",
    "#Bible",
    "#King David",
    "#God",
    "#Christian",
    "#Church",
]

BOOK_PROMO = (
    "Support me by buying my latest book on Amazon: https://www.amazon.com/dp/B0HRS67BV8\n"
    "The Architect's Labyrinth is one of the best books you will ever read—a thriller "
    "you don't just read, you play, because every chapter makes you choose your move "
    "before the hero does."
)

AI_DISCLOSURE = (
    "AI Disclosure: This song was created with the help of AI tools. The singing voice "
    "you hear is not a real human voice, but the creation, lyric selection, and "
    "direction of the song were guided by Walusimbi Leon."
)

AUTHOR_BLOCK = (
    "ABOUT THE AUTHOR:\n"
    "Walusimbi Leon is a software developer, self-publishing author, and the founder of SGSS. "
    "SGSS began as a self-help initiative for spiritual growth and has grown into a parent "
    "brand for Discord games, web and mobile apps, and entertainment media, including books, "
    "audiobooks, and songs.\n\n"
    "Walusimbi builds software that delivers engaging digital experiences to people around the "
    "world. He has self-published more than 10 books across multiple genres, including public "
    "domain works available for free reading and PDF download alongside his Amazon Kindle "
    "releases. He has also built and deployed more than 10 open-source web and mobile apps "
    "and games on GitHub.\n\n"
    "Walusimbi Leon\n"
    "Author · Developer · Founder, SGSS\n"
    "Amazon Author Page: https://www.amazon.com/author/walusimbileon\n"
    "GitHub: https://www.github.com/Walusimbi-Leon\n"
    "LinkedIn: https://www.linkedin.com/in/walusimbileon\n"
    "SGSS on LinkedIn: https://www.linkedin.com/company/sgss-org\n"
    "Join the community on Discord: https://discord.gg/sRdgEJmDwp"
)

# Handcrafted notes for Batch 1 (Psalms 1–3) so descriptions read naturally & faithfully.
CURATED_PSALMS: Dict[int, Dict[str, object]] = {
    1: {
        "verses": "1–6",
        "lead": (
            "A peaceful musical setting of Psalm 1—a timeless reflection on choosing "
            "wisdom, turning away from harmful advice, and meditating on God’s teachings day and night."
        ),
        "body": (
            "Psalm 1 compares a life rooted in God’s Word to a strong tree planted beside "
            "flowing water: steady, fruitful, and evergreen even when seasons change. In contrast, "
            "the way of the wicked drifts away like chaff in the wind. Listen along with synchronized "
            "on-screen lyrics that make it easy to follow every verse from start to finish."
        ),
        "tags": ["#Blessings", "#Wisdom", "#Righteousness", "#Scripture", "#Meditation"],
    },
    2: {
        "verses": "1–12",
        "lead": (
            "A dramatic musical setting of Psalm 2—proclaiming God’s unshakable sovereignty "
            "even when nations and earthly rulers conspire against His anointed King."
        ),
        "body": (
            "From the opening question of why nations rebel to the call to serve the Lord with "
            "reverence and humility, Psalm 2 reminds listeners that no human scheme can overturn "
            "God’s purpose and that blessing belongs to those who take refuge in Him. Follow every "
            "verse effortlessly with synchronized on-screen lyrics."
        ),
        "tags": ["#Sovereignty", "#Kingship", "#Trust", "#Faith", "#Reverence"],
    },
    3: {
        "verses": "1–8",
        "lead": (
            "A heartfelt musical setting of Psalm 3—David’s prayer of trust and quiet peace "
            "while surrounded by enemies, knowing the Lord is his shield and salvation."
        ),
        "body": (
            "Written as a cry for help in the midst of opposition, Psalm 3 moves from honest "
            "distress to steady confidence: David lies down and sleeps in peace because God "
            "sustains him and answers from His holy hill. Sing or read along with synchronized "
            "on-screen lyrics highlighting every word as it plays."
        ),
        "tags": ["#Protection", "#Prayer", "#Peace", "#Salvation", "#Refuge"],
    },
}

# Automated keyword -> (hashtag, human theme phrase) table covering all 150 Psalms.
THEME_RULES: List[Tuple[str, str, str, Tuple[str, ...]]] = [
    ("#Repentance", "repentance", "turning back to God in repentance", (
        "repent", "confess", "iniquity", "transgress", "sinful", "wash me", "cleanse", "contrite", "broken spirit",
    )),
    ("#Forgiveness", "forgiveness", "seeking God’s forgiveness", (
        "forgiv", "pardon", "blotted out", "blot out", "guilt", "my sin", "our sins", "take away my sin",
    )),
    ("#Sorrow", "sorrow", "honest sorrow and lament", (
        "sorrow", "weeping", "tears", "grief", "mourn", "groan", "anguish", "afflict", "heavy heart", "sighing",
    )),
    ("#Praise", "praise", "lifting up joyful praise", (
        "praise", "hallelujah", "sing to the lord", "shout for joy", "extol", "glorify", "magnify", "new song",
    )),
    ("#Worship", "worship", "reverent worship", (
        "worship", "bow down", "sanctuary", "temple", "altar", "holy hill", "courts of the lord",
    )),
    ("#Thanksgiving", "thanksgiving", "grateful thanksgiving", (
        "give thanks", "thankful", "thanksgiving", "grateful", "steadfast love",
    )),
    ("#Protection", "protection", "God’s steady protection", (
        "shield", "protect", "fortress", "stronghold", "shelter", "shadow of", "wings", "guard", "keep you",
    )),
    ("#Refuge", "refuge", "finding refuge in God", (
        "refuge", "rock", "tower", "hide me", "hiding place", "safe", "secure",
    )),
    ("#Salvation", "salvation", "salvation and deliverance", (
        "salvation", "save me", "deliver", "rescue", "redeem", "savior", "saviour",
    )),
    ("#Prayer", "prayer", "earnest prayer", (
        "cry aloud", "cried", "hear my prayer", "listen to my", "answer me", "call upon", "plea", "supplication",
    )),
    ("#Trust", "trust", "trusting in the Lord", (
        "trust", "rely", "depend", "confident", "confidence", "refuge in",
    )),
    ("#Strength", "strength", "strength and courage", (
        "strength", "strong", "courage", "fear not", "will not fear", "not be afraid", "mighty",
    )),
    ("#Peace", "peace", "peace and rest", (
        "peace", "rest", "still waters", "lie down", "slept", "comfort", "quiet", "calm",
    )),
    ("#Guidance", "guidance", "God’s guidance", (
        "lead me", "guide", "path", "shepherd", "lamp", "light", "teach me", "show me", "direct",
    )),
    ("#Wisdom", "wisdom", "wisdom and understanding", (
        "wisdom", "wise", "understanding", "instruction", "law", "command", "precept", "statute", "teachings",
    )),
    ("#Righteousness", "righteousness", "righteousness and integrity", (
        "righteous", "upright", "blameless", "integrity", "just", "justice", "faithful",
    )),
    ("#Hope", "hope", "hope and waiting on God", (
        "hope", "wait for the lord", "endures forever", "morning", "renew",
    )),
    ("#Joy", "joy", "joy and gladness", (
        "joy", "glad", "gladness", "rejoice", "delight", "blessed", "blessing",
    )),
    ("#Creation", "creation", "God’s majesty in creation", (
        "heavens", "earth", "stars", "sun", "moon", "seas", "mountains", "trees", "rivers", "creator", "handiwork",
    )),
    ("#Sovereignty", "sovereignty", "God’s kingship and sovereignty", (
        "throne", "king", "nations", "kingdom", "reign", "rulers", "dominion", "majesty",
    )),
    ("#Healing", "healing", "healing and restoration", (
        "heal", "restore", "soul", "bones", "sick", "wounds", "bind up", "lift me",
    )),
    ("#Mercy", "mercy", "mercy and compassion", (
        "compassion", "gracious", "lovingkindness", "unfailing love", "kindness", "slow to anger",
    )),
    ("#Judgment", "judgment", "justice and righteous judgment", (
        "judgment", "judge", "evildoers", "vengeance", "justice",
    )),
]


def _extract_verse_range(desc: str, first_line: str) -> str:
    hay = f"{desc} | {first_line}"
    m = re.search(r"verses?\s*(\d+)\s*(?:to|-|–|through)\s*(\d+)", hay, re.I)
    if m:
        return f"{m.group(1)}–{m.group(2)}"
    m2 = re.search(r":\s*(\d+)\s*(?:to|-|–)\s*(\d+)", hay, re.I)
    if m2:
        return f"{m2.group(1)}–{m2.group(2)}"
    m3 = re.search(r"verses?\s*(\d+)\b", hay, re.I)
    if m3:
        return m3.group(1)
    return ""


def _analyze_themes(text: str, max_tags: int = 5) -> Tuple[List[str], List[str]]:
    low = text.lower()
    scored: List[Tuple[int, str, str]] = []
    for tag, short_name, phrase, keywords in THEME_RULES:
        hits = 0
        for kw in keywords:
            if kw in low:
                # Word-boundary weighting for short keywords
                if len(kw) <= 5:
                    hits += len(re.findall(rf"\b{re.escape(kw)}", low))
                else:
                    hits += low.count(kw)
        if hits > 0:
            scored.append((hits, tag, phrase))
    scored.sort(key=lambda t: (-t[0], t[1]))
    tags = [t[1] for t in scored[:max_tags]]
    phrases = [t[2] for t in scored[:3]]
    if len(tags) < 3:
        for fallback_tag in ("#Scripture", "#Worship", "#Faith", "#Devotional"):
            if fallback_tag not in tags:
                tags.append(fallback_tag)
            if len(tags) >= 4:
                break
    return tags, phrases


def _build_entry(
    idx: int,
    item: dict,
    docx_path: Optional[Path],
) -> str:
    title = (item.get("displayTitle") or item.get("title") or item.get("id") or f"Song {idx}").strip()
    psalm_num = item.get("psalm")
    part_num = item.get("part")
    variation = item.get("variation")
    if variation is None:
        vm = re.search(r"\bV(\d+)\b", title)
        if vm:
            variation = int(vm.group(1))
    song_id = item.get("id") or f"song-{idx:03d}"
    video_name = f"{song_id}_Text.mp4"

    lyrics_text = ""
    desc_text = ""
    first_line = ""
    if docx_path and docx_path.is_file() and docx_extractor and psalm_num is not None:
        try:
            match = docx_extractor.find_psalm_lyrics(docx_path, int(psalm_num), part_num)
            if match is not None:
                desc_text = match.description or ""
                first_line = match.lyrics_lines[0] if match.lyrics_lines else ""
                lyrics_text = " ".join(match.lyrics_lines)
        except Exception:
            pass

    curated = CURATED_PSALMS.get(int(psalm_num)) if psalm_num is not None else None
    part_suffix = f" (Part {part_num})" if part_num is not None else ""
    var_note = ""
    if variation == 1:
        var_note = " This is Variation 1, offering its own distinct musical arrangement and cover artwork."
    elif variation == 2:
        var_note = " This is Variation 2, presenting an alternate musical arrangement and cover artwork of the same Psalm."
    elif variation is not None:
        var_note = f" This is Variation {variation}, featuring its own musical arrangement and cover artwork."

    if curated and part_num is None:
        verses = str(curated["verses"])
        lead = str(curated["lead"])
        body = f"{curated['body']}{var_note}"
        specific_tags = list(curated["tags"])  # type: ignore
    else:
        verses = _extract_verse_range(desc_text, first_line)
        verse_label = f" (verses {verses})" if verses else ""
        specific_tags, phrases = _analyze_themes(f"{desc_text} {lyrics_text}")
        if phrases:
            if len(phrases) == 1:
                theme_str = phrases[0]
            elif len(phrases) == 2:
                theme_str = f"{phrases[0]} and {phrases[1]}"
            else:
                theme_str = f"{phrases[0]}, {phrases[1]}, and {phrases[2]}"
        else:
            theme_str = "scripture, faith, and reflection"

        subject = f"Psalm {psalm_num}{part_suffix}" if psalm_num is not None else title
        lead = (
            f"A musical setting of {subject}{verse_label}—reflecting on {theme_str}."
        )
        body = (
            f"Bring {subject} to life through music and synchronized read-along lyrics. "
            f"Whether you are listening for devotion, encouragement, or quiet reflection, "
            f"this setting highlights every word on screen so you can follow along comfortably "
            f"from the first line to the last.{var_note}"
        )

    # Deduplicate tags preserving order (common tags first, then Psalm-specific tags)
    seen = set()
    all_tags: List[str] = []
    for t in COMMON_TAGS + specific_tags:
        key = t.lower()
        if key not in seen:
            seen.add(key)
            all_tags.append(t)

    description = "\n\n".join([
        lead,
        BOOK_PROMO,
        body,
        (
            "If you enjoy this song, please LIKE this video, SUBSCRIBE to the channel, "
            "and turn on notifications so you don't miss more Psalms and upcoming SGSS songs!"
        ),
        AI_DISCLOSURE,
        "---",
        AUTHOR_BLOCK,
        ", ".join(all_tags),
    ])

    bar = "=" * 80
    return (
        f"{bar}\n"
        f"SECTION {idx} — {title.upper()} ({video_name})\n"
        f"{bar}\n"
        f"TITLE:\n"
        f"{title}\n\n"
        f"DESCRIPTION:\n"
        f"{description}\n"
    )


def generate_batch_metadata(
    items: Sequence[dict],
    batch_label: str,
    docx_path: Optional[Path] = None,
    album_name: str = "Psalms",
) -> str:
    bar = "=" * 80
    header = (
        f"{bar}\n"
        f"YOUTUBE UPLOAD METADATA — {album_name.upper()} {batch_label.upper()} ({len(items)} VIDEOS)\n"
        f"{bar}\n"
        f"Artist / Publisher: SGSS (created with AI tools, guided by Walusimbi Leon)\n"
        f"Source Lyrics: Book of Psalms (Public Domain)\n"
        f"YouTube Studio Setting: Select \"No, it's not made for kids\" and leave 18+ age restriction OFF.\n"
        f"Altered / Synthetic Content Disclosure: Yes — AI-assisted music and synthetic singing voice.\n"
    )
    sections = [_build_entry(idx, it, docx_path) for idx, it in enumerate(items, start=1)]
    return header + "\n" + "\n".join(sections)


def main() -> int:
    p = argparse.ArgumentParser(description="Generate YouTube metadata.txt for a batch of rendered song videos.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--batch-json", help="Path to catalog/psalms/batches/batch-XXX.json")
    src.add_argument("--items-json", help="Path to resolved items JSON array")
    p.add_argument("--docx", default="Songs.docx", help="Path to Songs.docx for verse & theme lookup")
    p.add_argument("--batch-label", default="", help="Display label (e.g. 'Batch 1')")
    p.add_argument("--album", default="Psalms", help="Collection/album label (default: Psalms)")
    p.add_argument("--output", required=True, help="Output text file path (e.g. 'release-assets/YouTube metadata.txt')")
    args = p.parse_args()

    if args.batch_json:
        raw = json.loads(Path(args.batch_json).read_text(encoding="utf-8"))
        items = raw.get("videos", []) if isinstance(raw, dict) else raw
        batch_num = raw.get("batch") if isinstance(raw, dict) else None
        batch_label = args.batch_label or (f"Batch {batch_num}" if batch_num else Path(args.batch_json).stem)
    else:
        items = json.loads(Path(args.items_json).read_text(encoding="utf-8"))
        batch_label = args.batch_label or "Custom Batch"

    if not items:
        print("ERROR: No song items supplied for YouTube metadata.", file=sys.stderr)
        return 1

    docx_path = Path(args.docx) if args.docx else None
    text = generate_batch_metadata(
        items,
        batch_label=batch_label,
        docx_path=docx_path if (docx_path and docx_path.is_file()) else None,
        album_name=args.album,
    )
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    print(f"Wrote YouTube metadata for {len(items)} videos -> {out_path} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
