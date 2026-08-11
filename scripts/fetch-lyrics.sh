#!/usr/bin/env bash
# fetch-lyrics.sh — fetch the SGSS Bible songs TXT and extract one song
#
# Usage: bash scripts/fetch-lyrics.sh "Psalms 23" /tmp/lyrics.txt
#   arg1: the Description to match (e.g. "Psalms 23")
#   arg2: output file path
set -euo pipefail

TARGET="${1:?usage: fetch-lyrics.sh <Description> <outfile>}"
OUT="${2:?usage: fetch-lyrics.sh <Description> <outfile>}"

URL="https://walusimbi-leon1.github.io/sgss-bible/sgss-bible-songs.txt"
TXT=/tmp/sgss-songs.txt
curl -sfL "$URL" -o "$TXT"

# Extract from the matching "Description: <TARGET>" header through the
# next "Song N" header (exclusive). The block is:
#   Description: <TARGET>
#   Composed by: ...
#   Written by: ...
#   Created by: ...
#   <blank>
#   <Song title line>
#   <lyrics paragraphs...>
LINE=$(grep -n "^Description: ${TARGET}$" "$TXT" | head -1 | cut -d: -f1)
if [ -z "$LINE" ]; then
  echo "❌ Song not found: $TARGET" >&2
  exit 1
fi
END=$(awk -v start="$LINE" 'NR>start && /^Song [0-9]+$/ {print NR; exit}' "$TXT")
END=$(( END - 1 ))

# Body = title line + lyrics; drop the meta header lines
sed -n "${LINE},${END}p" "$TXT" \
  | grep -v "^Description:" \
  | grep -v "^Composed by:" \
  | grep -v "^Written by:" \
  | grep -v "^Created by:" \
  | grep -v "^Version" \
  | grep -v "^Date:" \
  | sed '/^$/N;/^\n$/D' \
  > "$OUT"

echo "✅ Extracted '$TARGET' → $OUT ($(wc -w < "$OUT") words)"
