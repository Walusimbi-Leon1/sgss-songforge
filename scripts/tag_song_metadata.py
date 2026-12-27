#!/usr/bin/env python3
"""
Embed cover thumbnail artwork and full Windows-compatible ID3v2.3 metadata
into an MP3 file using mutagen.

All text frames are saved as ID3v2.3 (UTF-16) so Windows Explorer Details,
VLC, macOS, and mobile music players read every tag cleanly.
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    ID3NoHeaderError,
    TALB,
    TCOM,
    TCON,
    TCOP,
    TENC,
    TIT1,
    TIT2,
    TIT3,
    TPE1,
    TPE2,
    TPE3,
    TPUB,
    TRCK,
    TDRC,
    TXXX,
    TYER,
    WOAR,
)


def load_cover_jpeg(image_path: Path, max_dim: int = 1280) -> bytes:
    """Convert/resize cover image to a clean baseline JPEG for maximum ID3 compatibility."""
    try:
        from PIL import Image

        with Image.open(image_path) as im:
            rgb = im.convert("RGB")
            if max(rgb.size) > max_dim:
                rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=90, optimize=True)
            return buf.getvalue()
    except Exception:
        return image_path.read_bytes()


def tag_mp3(args: argparse.Namespace) -> None:
    mp3_path = Path(args.mp3)
    if not mp3_path.is_file():
        raise FileNotFoundError(f"MP3 not found: {mp3_path}")

    try:
        tags = ID3(str(mp3_path))
    except ID3NoHeaderError:
        tags = ID3()

    # Clear previous tags that we are replacing cleanly
    for frame in (
        "APIC",
        "TIT2",
        "TIT3",
        "COMM",
        "TPE1",
        "TPE2",
        "TALB",
        "TYER",
        "TDRC",
        "TRCK",
        "TCON",
        "TPUB",
        "TENC",
        "WOAR",
        "TCOP",
        "TCOM",
        "TPE3",
        "TIT1",
    ):
        tags.delall(frame)

    # Remove stale TXXX tags we manage
    managed_txxx = {
        "AUTHOR_URL",
        "PUBLISHER_EMAIL",
        "ENCODED_BY_EMAIL",
        "WEBSITE",
        "SUBTITLE",
        "GROUP_DESCRIPTION",
    }
    for key in list(tags.keys()):
        if key.startswith("TXXX:"):
            desc = key.split(":", 1)[1].upper()
            if desc in managed_txxx:
                del tags[key]

    # Core song metadata (encoding=1 => UTF-16 for broad ID3v2.3 compatibility)
    if args.title:
        tags.add(TIT2(encoding=1, text=args.title))
    if args.subtitle:
        tags.add(TIT3(encoding=1, text=args.subtitle))
        tags.add(TXXX(encoding=1, desc="SUBTITLE", text=args.subtitle))
    if args.comment:
        tags.add(COMM(encoding=1, lang="eng", desc="", text=args.comment))
    if args.artist:
        tags.add(TPE1(encoding=1, text=args.artist))
    if args.album_artist:
        tags.add(TPE2(encoding=1, text=args.album_artist))
    if args.album:
        tags.add(TALB(encoding=1, text=args.album))
    if args.year:
        year_str = str(args.year).strip()
        tags.add(TYER(encoding=1, text=year_str))
        tags.add(TDRC(encoding=1, text=year_str))
    if args.track:
        tags.add(TRCK(encoding=1, text=str(args.track).strip()))
    if args.genre:
        tags.add(TCON(encoding=1, text=args.genre))

    # Origin & publishing metadata
    if args.publisher:
        tags.add(TPUB(encoding=1, text=args.publisher))
    if args.encoded_by:
        tags.add(TENC(encoding=1, text=args.encoded_by))
    if args.author_url:
        full_url = args.author_url if "://" in args.author_url else f"https://{args.author_url}"
        tags.add(WOAR(url=full_url))
        tags.add(TXXX(encoding=1, desc="AUTHOR_URL", text=args.author_url))
        tags.add(TXXX(encoding=1, desc="WEBSITE", text=args.author_url))
    if args.email:
        tags.add(TXXX(encoding=1, desc="PUBLISHER_EMAIL", text=args.email))
        tags.add(TXXX(encoding=1, desc="ENCODED_BY_EMAIL", text=args.email))
    if args.copyright:
        tags.add(TCOP(encoding=1, text=args.copyright))

    # Content credits
    if args.composer:
        tags.add(TCOM(encoding=1, text=args.composer))
    if args.conductor:
        tags.add(TPE3(encoding=1, text=args.conductor))
    if args.group_description:
        tags.add(TIT1(encoding=1, text=args.group_description))
        tags.add(TXXX(encoding=1, desc="GROUP_DESCRIPTION", text=args.group_description))

    # Cover art thumbnail (front cover, type=3)
    if args.cover:
        cover_path = Path(args.cover)
        if not cover_path.is_file():
            raise FileNotFoundError(f"Cover image not found: {cover_path}")
        cover_bytes = load_cover_jpeg(cover_path)
        tags.add(
            APIC(
                encoding=1,
                mime="image/jpeg",
                type=3,
                desc="Cover",
                data=cover_bytes,
            )
        )
        print(f"Embedded cover thumbnail ({len(cover_bytes) // 1024} KB) from {cover_path}")

    tags.save(str(mp3_path), v2_version=3)
    print(f"Tagged MP3 successfully -> {mp3_path}")
    print(f"  Title: {args.title} | Subtitle: {args.subtitle} | Track: {args.track} | Album: {args.album}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Embed cover artwork and ID3v2.3 metadata into an MP3 file.")
    p.add_argument("--mp3", required=True)
    p.add_argument("--cover", default="")
    p.add_argument("--title", required=True)
    p.add_argument("--subtitle", default="")
    p.add_argument("--comment", default="Created by SGSS")
    p.add_argument("--artist", default="SGSS")
    p.add_argument("--album-artist", default="SGSS")
    p.add_argument("--album", default="Psalms")
    p.add_argument("--year", default="2026")
    p.add_argument("--track", default="")
    p.add_argument("--genre", default="Psalms")
    p.add_argument("--publisher", default="SGSS")
    p.add_argument("--encoded-by", default="SGSS")
    p.add_argument("--author-url", default="yousongs.web.app")
    p.add_argument("--email", default="walusimbileon2@gmail.com")
    p.add_argument("--copyright", default="Public Domain")
    p.add_argument("--composer", default="Walusimbi Leon; David (The Servant of The LORD)")
    p.add_argument("--conductor", default="Walusimbi Leon")
    p.add_argument("--group-description", default="SGSS")
    return p


def main() -> int:
    args = build_parser().parse_args()
    tag_mp3(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
