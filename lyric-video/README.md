# Animated Lyric Video Maker (`lyric-video/`)

A free, offline, code-only lyric video maker. No AI image or video models, no paid API keys, and no external tokens. Python draws every frame (shifting color gradients, soft twinkling stars, an optional flat-style cartoon cat that bobs to the beat, and wrapped fading lyrics) and streams the frames directly to **ffmpeg** — without writing thousands of temporary image files to disk.

## Download

Get the standalone release package from **[Lyric Video Maker v1.0.0](https://github.com/Walusimbi-Leon1/sgss-songforge/releases/tag/lyric-video-v1.0.0)**, or run it directly from this repository.

## Song folder layout

Each song lives in its own folder under `lyric-video/songs/<song-name>/`:

```text
lyric-video/songs/my-song/
  song.mp3          # Audio file (.mp3, .wav, .m4a, .flac, .ogg, .aac, .opus)
  lyrics.lrc        # Timed LRC lyrics — OR lyrics.txt for plain untimed lines
  settings.json     # Optional plain-English settings
```

- Only use audio and lyrics that you own or have permission to use.
- Do **not** commit rendered `.mp4` videos into the repository.

## Settings (`settings.json`)

Every setting is optional:

| Setting | Default | What it does |
| :--- | :--- | :--- |
| `song_title` | Folder name | Song title (also seeds the default color palette so the same song always looks the same). |
| `artist` | `""` | Optional subtitle shown on the intro title card. |
| `audio_file` | Auto-detected | Audio filename inside the song folder (only needed if there is more than one). |
| `lyrics_file` | Auto-detected | Lyrics filename (only needed if you want to pick between multiple files). |
| `timing_mode` | `"auto"` | `"auto"` (use LRC if present, else plain + quiet moments), `"lrc"` (exact timestamps required), or `"even_quiet"` (spread evenly and snap breaks to quiet moments). |
| `video_size` | `"1920x1080"` | `"1920x1080"` (Full HD), `"1280x720"` (faster 720p), or `"1080x1920"` (vertical Shorts). |
| `fps` | `30` | Frames per second (`10`–`60`). |
| `character` | `"cat"` | `"cat"` (bobbing, blinking, tail-swishing cartoon cat) or `"none"` (off). |
| `color_palette` | `"auto"` | `"auto"` (seeded from `song_title`), a preset (`midnight`, `sunset`, `forest`, `ocean`, `golden`, `lavender`, `rose`), or any custom seed text. |
| `background_style` | `"gradient_stars"` | `"gradient_stars"` (gradient + twinkling particles) or `"gradient"` (smooth gradient only). |
| `font_path` | `""` | Optional path to a custom `.ttf`/`.otf` font. |
| `font_size` | `0` | `0` picks a readable size automatically based on video size. |
| `bpm` | `0` | `0` auto-detects tempo offline from the audio (falls back to a gentle `72` BPM bounce if detection fails). |

## Adding your own cartoon characters

Characters live in [`characters.py`](characters.py). To add one:

1. Write a function `draw_<name>(frame, cx, cy, scale, beat_phase, time_s, palette)` that draws onto the RGBA Pillow image.
2. Add it to the `CHARACTERS` dictionary in `characters.py`.
3. Set `"character": "<name>"` in your song's `settings.json` (or pass `--character <name>`).

## Run locally

### Requirements

- **Python 3.9 or newer**
- **Pillow** and **numpy** (`python3 -m pip install -r lyric-video/requirements.txt`)
- **ffmpeg** and **ffprobe** on your `PATH`:
  - **Windows:** `winget install Gyan.FFmpeg`
  - **macOS:** `brew install ffmpeg`
  - **Ubuntu / Debian:** `sudo apt-get update && sudo apt-get install -y ffmpeg`

### Command

```bash
python3 lyric-video/make_lyric_video.py lyric-video/songs/my-song
```

Optional overrides:

```bash
python3 lyric-video/make_lyric_video.py lyric-video/songs/my-song \
  --size 1080x1920 \
  --character cat \
  --palette sunset \
  --output out/my-song-short.mp4
```

## Run in GitHub Actions (no local setup needed)

1. Add your song folder (`audio`, `lyrics.lrc` or `lyrics.txt`, and optional `settings.json`) to the repo.
2. Go to **Actions → Make Animated Lyric Video → Run workflow** (manual trigger only — never runs automatically on push).
3. Fill in:
   - **Song folder path** (for example `lyric-video/songs/my-song`)
   - **Video size** (`1920x1080`, `1280x720`, or `1080x1920`)
   - **Character** (`cat` or `none`)
   - **Color palette or seed** (`auto`, preset name, or custom text)
4. When finished, download the MP4 from **Releases** (tagged `lyric-video-<song>-<timestamp>`, published using only the built-in `github.token` with `contents: write`).

## Notes & known limitations

- Plain untimed lyrics spread evenly across the song and snap breaks toward nearby quiet moments using audio volume. That works best for calm songs with clear pauses between lines; for exact word-for-word timing, use a timed `.lrc` file.
- Automatic tempo detection uses simple offline energy autocorrelation. Songs without a strong pulse fall back gracefully to a gentle `72` BPM bounce.
- Rendering a full 3-minute 1080p@30fps video on CPU takes a couple of minutes depending on processor speed (use `1280x720` or `24` fps for faster renders).

## Known issues

None listed yet.
