# 🎵 SGSS SongForge

Generate songs from **SGSS Bible lyrics** using **ACE-Step 1.5** (the open-source
AI music model) — all inside GitHub Actions, no GPU needed. Each generated song
is published directly as a **GitHub Release** that you can download and listen to.

## Features

- **Batch mode**: run 20 songs (or any list) sequentially in one job — each song
  is published as its own Release as soon as it's generated.
- **Female voice**: a Kokoro-synthesized female vocal reference
  (`refs/female-voice.wav`) is used as `reference_audio_path` so generated
  vocals have a clear female timbre.
- **Lyrics-accurate**: lyrics are structured into `[verse]` blocks and the
  duration is sized from word count so the whole psalm is sung.

## How it works

1. A GitHub Action fetches the lyrics from
   [walusimbi-leon1.github.io/sgss-bible/songs.html](https://walusimbi-leon1.github.io/sgss-bible/songs.html)
   (the `sgss-bible-songs.txt` file — **1,603 songs**, full Bible).
2. It installs **ACE-Step 1.5** (the open-source Suno alternative) in CPU mode.
3. ACE-Step generates each song from the lyrics + style prompt + female voice reference.
4. Each MP3 is published as its own **GitHub Release** → download & play.

## Usage

Go to **Actions → Generate Songs (Batch) → Run workflow** and set:

| Input | Default | Description |
|---|---|---|
| `songs` | Psalms 1–20 | Pipe-separated `Description` values from `sgss-bible-songs.txt` (e.g. `Psalms 23\|Psalms 100`) |
| `prompt` | gentle female-vocal hymn | Music style/genre description |

The release for each song appears under **Releases** (tag `psalm-<n>-<timestamp>`) as soon as it's done — watch them land one by one.

## Notes

- **CPU mode**: runs on standard GitHub runners (no GPU). ~60s of audio ≈ 5 min
  generation; a full psalm (2-4 min) takes ~15-25 min. A batch of 20 can take
  several hours (the model is loaded once, then each song is sequential).
- **Model**: `acestep-v15-turbo` by default (fast). DiT-only (LLM/thinking disabled)
  to keep memory/CPU reasonable.
- **License**: lyrics are public domain (CC0) from the SGSS site; generated audio
  is yours. ACE-Step is open source (MIT/Apache).

## Animated Lyric Video Maker (`lyric-video/`)

A free, offline, code-only lyric video maker (Python + Pillow + numpy + ffmpeg — no AI video models, no paid APIs, no tokens). It draws shifting color gradients, soft twinkling stars, an optional flat-style cartoon cat that bobs to the beat, and wrapped fading lyrics straight into `ffmpeg`.

- **Guide & settings:** [`lyric-video/README.md`](lyric-video/README.md)
- **Download release:** [Lyric Video Maker v1.0.0](https://github.com/Walusimbi-Leon1/sgss-songforge/releases/tag/lyric-video-v1.0.0)
- **GitHub Actions:** run **Actions → Make Animated Lyric Video → Run workflow** (manual trigger only; publishes the MP4 as a GitHub Release without committing video files).
