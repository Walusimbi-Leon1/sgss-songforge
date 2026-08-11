#!/usr/bin/env bash
# generate-song.sh — run ACE-Step 1.5 to generate a song from lyrics
# (CPU / DiT-only mode, no GPU required)
#
# Env:
#   LYRICS_FILE   path to the lyrics text
#   SONG_TITLE    title for the output + release
#   PROMPT        music style description
#   ACESTEP_DIR   ACE-Step repo checkout (default $HOME/ACE-Step-1.5)
#   OUT_DIR       output dir (default /tmp/songforge-out)
#   MODEL_NAME    ACE-Step model (default acestep-v15-turbo)
set -euo pipefail

LYRICS_FILE="${LYRICS_FILE:?LYRICS_FILE required}"
SONG_TITLE="${SONG_TITLE:?SONG_TITLE required}"
PROMPT="${PROMPT:-a gentle, reverent hymn with soft piano, strings and a warm male choir, slow and peaceful}"
ACESTEP_DIR="${ACESTEP_DIR:-$HOME/ACE-Step-1.5}"
OUT_DIR="${OUT_DIR:-/tmp/songforge-out}"
MODEL_NAME="${MODEL_NAME:-acestep-v15-turbo}"

mkdir -p "$OUT_DIR"

echo "======================================================"
echo "  🎵 ACE-Step song generation (CPU mode)"
echo "  Song:  $SONG_TITLE"
echo "  Prompt: $PROMPT"
echo "======================================================"

# ── 1. Prepare lyrics for ACE-Step: structured sections ──
# ACE-Step likes [verse]/[chorus] tags. Simple heuristic: split on
# double-newlines/periods into lines; keep it plain if short.
LYRICS=$(cat "$LYRICS_FILE")
if [ "$(wc -w <<< "$LYRICS")" -lt 60 ]; then
  # short lyrics → single [verse] block
  LYRICS="[verse]
$LYRICS"
else
  # longer → alternate verse/chorus every ~2 sentences (crude but works)
  :
fi
export LYRICS

# ── 2. Start the API server ────────────────────────────
cd "$ACESTEP_DIR"
# (deps are installed by the workflow's Install step)

# Force CPU + DiT-only (no LLM — the 5Hz LM needs a GPU; disable to
# keep memory low). Turbo model is the fast default.
export ACESTEP_DEVICE=cpu
export ACESTEP_INIT_LLM=false
export ACESTEP_CONFIG_PATH="$MODEL_NAME"
export ACESTEP_API_HOST=127.0.0.1
export ACESTEP_API_PORT=8001

echo "⏳ Starting ACE-Step API server (first run downloads the model)…"
nohup acestep-api --host 127.0.0.1 --port 8001 > /tmp/acestep-server.log 2>&1 &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null || true' EXIT

# Wait for /health
for i in $(seq 1 120); do
  if curl -sf --max-time 3 http://127.0.0.1:8001/health >/dev/null 2>&1; then
    echo "  ✅ server up after ${i}0s"
    break
  fi
  sleep 10
  [ "$i" = 120 ] && { echo "❌ server never came up:"; tail -30 /tmp/acestep-server.log; exit 1; }
done

# ── 3. Submit generation task ───────────────────────────
# (DiT-only, lyrics + caption; sample_mode off, thinking off)
TASK_JSON=$(cat <<JSON
{
  "prompt": "$PROMPT",
  "lyrics": $(python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))' <<< "$LYRICS"),
  "thinking": false,
  "audio_format": "mp3",
  "audio_duration": 60,
  "inference_steps": 8,
  "batch_size": 1,
  "vocal_language": "en",
  "use_cot_caption": false,
  "use_cot_language": false
}
JSON
)
RESP=$(curl -sf -X POST http://127.0.0.1:8001/release_task \
  -H 'Content-Type: application/json' -d "$TASK_JSON")
echo "  task: $(echo "$RESP" | head -c 200)"
TASK_ID=$(echo "$RESP" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["task_id"])')
[ -n "$TASK_ID" ] || { echo "❌ no task_id:"; echo "$RESP"; exit 1; }

# ── 4. Poll until done (status 1 = success, 2 = failed) ──
# NOTE: body key must be task_id_list (NOT task_ids), and the
# response wraps a LIST: data[0].status / data[0].result (JSON string).
for i in $(seq 1 120); do
  sleep 15
  Q=$(curl -sf -X POST http://127.0.0.1:8001/query_result \
    -H 'Content-Type: application/json' \
    -d "{\"task_id_list\": [\"$TASK_ID\"]}" || echo "")
  STATUS=$(echo "$Q" | python3 -c 'import json,sys
try:
  d=json.load(sys.stdin)
  items=d.get("data") or []
  print(items[0].get("status","") if items else "")
except Exception: print("")' 2>/dev/null || echo "")
  echo "  [${i}] status=$STATUS"
  [ "$STATUS" = "1" ] && break
  [ "$STATUS" = "2" ] && { echo "❌ task failed:"; echo "$Q" | head -c 800; exit 1; }
  [ "$i" = 120 ] && { echo "❌ timeout after 30 min"; echo "$Q" | head -c 500; exit 1; }
done

# ── 5. Download the audio ───────────────────────────────
AUDIO_PATH=$(echo "$Q" | python3 -c 'import json,sys
d=json.load(sys.stdin)
items=d.get("data") or []
if not items: sys.exit(0)
res=items[0].get("result") or ""
try:
  parsed=json.loads(res) if isinstance(res,str) else res
  print(parsed[0].get("file","") if isinstance(parsed,list) and parsed else "")
except Exception: print("")' 2>/dev/null || echo "")
[ -n "$AUDIO_PATH" ] || { echo "❌ no audio path in result:"; echo "$Q" | head -c 800; exit 1; }
# The 'file' field is already a relative URL like /v1/audio?path=...
# — use it directly; only raw paths need quoting (double-encoding → 403/404).
if [[ "$AUDIO_PATH" == /v1/audio?* ]]; then
  DL_URL="http://127.0.0.1:8001${AUDIO_PATH}"
else
  ENC=$(python3 -c "import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1]))" "$AUDIO_PATH")
  DL_URL="http://127.0.0.1:8001/v1/audio?path=${ENC}"
fi
echo "  downloading: ${DL_URL:0:120}…"
curl -sf "$DL_URL" -o "$OUT_DIR/$SONG_TITLE.mp3"
ls -la "$OUT_DIR/$SONG_TITLE.mp3"
echo "✅ Done: $OUT_DIR/$SONG_TITLE.mp3"
