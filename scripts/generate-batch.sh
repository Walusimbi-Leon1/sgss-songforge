#!/usr/bin/env bash
# generate-batch.sh — generate a BATCH of songs sequentially with ACE-Step 1.5
#
# One server instance (model loaded ONCE) serves all songs in the batch.
# Each song is fetched, generated, downloaded and PUBLISHED as its own
# GitHub Release immediately — then the next song starts (one by one).
#
# Env:
#   SONG_LIST      pipe-separated song descriptions, e.g. "Psalms 1|Psalms 2"
#   PROMPT         music style description (female voice!)
#   REF_AUDIO      path to a female-voice reference audio (in /tmp!) or empty
#   ACESTEP_DIR    ACE-Step checkout
#   OUT_DIR        output dir
#   MODEL_NAME     ACE-Step model
#   GH_TOKEN       for gh release creation
set -euo pipefail

SONG_LIST="${SONG_LIST:?SONG_LIST required (pipe-separated)}"
PROMPT="${PROMPT:-a gentle, reverent hymn sung by a clear female vocalist with soft piano and warm strings, slow and peaceful}"
ACESTEP_DIR="${ACESTEP_DIR:-$HOME/ACE-Step-1.5}"
OUT_DIR="${OUT_DIR:-/tmp/songforge-out}"
MODEL_NAME="${MODEL_NAME:-acestep-v15-turbo}"
REF_AUDIO="${REF_AUDIO:-}"
REPO="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY required}"

mkdir -p "$OUT_DIR"
IFS='|' read -ra SONGS <<< "$SONG_LIST"
echo "🎵 Batch of ${#SONGS[@]} songs: ${SONGS[*]}"

# ── 1. Start ACE-Step API server ONCE ────────────────────
cd "$ACESTEP_DIR"
export ACESTEP_DEVICE=cpu
export ACESTEP_INIT_LLM=false
export ACESTEP_CONFIG_PATH="$MODEL_NAME"
export ACESTEP_API_HOST=127.0.0.1
export ACESTEP_API_PORT=8001

echo "⏳ Starting ACE-Step API server…"
nohup acestep-api --host 127.0.0.1 --port 8001 > /tmp/acestep-server.log 2>&1 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null || true' EXIT

for i in $(seq 1 120); do
  if curl -sf --max-time 3 http://127.0.0.1:8001/health >/dev/null 2>&1; then
    echo "  ✅ server up after ${i}0s"; break
  fi
  sleep 10
  [ "$i" = 120 ] && { echo "❌ server never came up:"; tail -30 /tmp/acestep-server.log; exit 1; }
done

# ── 2. Per-song: fetch → generate → download → publish ──
idx=0
for SONG in "${SONGS[@]}"; do
  idx=$((idx+1))
  echo ""
  echo "══════════════════════════════════════════════════════"
  echo "  [${idx}/${#SONGS[@]}] 🎵 ${SONG}"
  echo "══════════════════════════════════════════════════════"

  # -- 2a. Fetch lyrics from the SGSS site --
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  bash "$SCRIPT_DIR/fetch-lyrics.sh" "$SONG" "/tmp/lyrics-${idx}.txt"
  LYRICS=$(cat "/tmp/lyrics-${idx}.txt")
  WORDS=$(wc -w <<< "$LYRICS")
  echo "  words: ${WORDS}"

  # -- 2b. Structure lyrics for ACE-Step: 4-line [verse] blocks --
  STRUCTURED=$(python3 - "$LYRICS" <<'PY'
import sys
text = sys.argv[1]
lines = [l.strip() for l in text.splitlines() if l.strip()]
blocks = []
for i in range(0, len(lines), 4):
    chunk = "\n".join(lines[i:i+4])
    blocks.append(f"[verse]\n{chunk}")
print("\n\n".join(blocks))
PY
)

  # -- 2c. Duration from word count (~2.2 wps + 10s margin, 60-240s) --
  DUR=$(python3 -c "print(max(60, min(240, int($WORDS / 2.2) + 10)))")
  echo "  duration: ${DUR}s"

  # -- 2d. Submit generation task --
  TASK_JSON=$(python3 - "$PROMPT" "$STRUCTURED" "$DUR" <<'PY'
import json, sys
prompt, lyrics, dur = sys.argv[1], sys.argv[2], int(sys.argv[3])
body = {
    "prompt": prompt,
    "lyrics": lyrics,
    "thinking": False,
    "audio_format": "mp3",
    "audio_duration": dur,
    "inference_steps": 8,
    "batch_size": 1,
    "vocal_language": "en",
    "use_cot_caption": False,
    "use_cot_language": False,
}
if sys.argv[4]:
    body["reference_audio_path"] = sys.argv[4]
print(json.dumps(body))
PY
"$REF_AUDIO")
  RESP=$(curl -sf -X POST http://127.0.0.1:8001/release_task \
    -H 'Content-Type: application/json' -d "$TASK_JSON")
  TASK_ID=$(echo "$RESP" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["task_id"])')
  echo "  task: $TASK_ID"
  [ -n "$TASK_ID" ] || { echo "❌ no task_id"; exit 1; }

  # -- 2e. Poll until done --
  STATUS=""
  for i in $(seq 1 160); do
    sleep 15
    Q=$(curl -sf -X POST http://127.0.0.1:8001/query_result \
      -H 'Content-Type: application/json' \
      -d "{\"task_id_list\": [\"$TASK_ID\"]}" || echo "")
    STATUS=$(echo "$Q" | python3 -c 'import json,sys
try:
  d=json.load(sys.stdin); items=d.get("data") or []
  print(items[0].get("status","") if items else "")
except Exception: print("")' 2>/dev/null || echo "")
    echo "  [${i}] status=${STATUS}"
    [ "$STATUS" = "1" ] && break
    [ "$STATUS" = "2" ] && { echo "❌ task failed:"; echo "$Q" | head -c 600; exit 1; }
    [ "$i" = 160 ] && { echo "❌ timeout"; exit 1; }
  done

  # -- 2f. Download audio --
  AUDIO_PATH=$(echo "$Q" | python3 -c 'import json,sys
d=json.load(sys.stdin); items=d.get("data") or []
if not items: sys.exit(0)
res=items[0].get("result") or ""
try:
  parsed=json.loads(res) if isinstance(res,str) else res
  print(parsed[0].get("file","") if isinstance(parsed,list) and parsed else "")
except Exception: print("")' 2>/dev/null || echo "")
  [ -n "$AUDIO_PATH" ] || { echo "❌ no audio path"; echo "$Q" | head -c 600; exit 1; }

  SAFE_NAME=$(echo "$SONG" | tr ' :' '_-')
  MP3="$OUT_DIR/${SAFE_NAME}.mp3"
  if [[ "$AUDIO_PATH" == /v1/audio?* ]]; then
    DL_URL="http://127.0.0.1:8001${AUDIO_PATH}"
  else
    ENC=$(python3 -c "import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1]))" "$AUDIO_PATH")
    DL_URL="http://127.0.0.1:8001/v1/audio?path=${ENC}"
  fi
  curl -sf "$DL_URL" -o "$MP3"
  echo "  ✅ downloaded: $MP3 ($(stat -c%s "$MP3") bytes)"

  # -- 2g. Publish THIS song as its own release (immediately) --
  TAG="psalm-$(printf '%02d' $idx)-$(date -u +%Y%m%d-%H%M%S)"
  gh release create "$TAG" "$MP3" \
    --repo "$REPO" \
    --title "🎵 ${SONG}" \
    --notes "Generated by ACE-Step 1.5 (female voice reference) from SGSS Bible lyrics (${SONG}). Duration ${DUR}s. Prompt: ${PROMPT}" \
    || gh release upload "$TAG" "$MP3" --repo "$REPO" --clobber 2>&1 || true
  echo "  🚀 published: ${SONG} → ${TAG}"
done

echo ""
echo "🎉 BATCH COMPLETE — ${#SONGS[@]} songs published."
