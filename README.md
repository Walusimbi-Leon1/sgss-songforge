# 🎵 SGSS SongForge

Generate songs from **SGSS Bible lyrics** using **ACE-Step 1.5** (the open-source
AI music model) — all inside GitHub Actions, no GPU needed. Each generated song
is published directly as a **GitHub Release** that you can download and listen to.

## How it works

1. A GitHub Action fetches the lyrics from
   [walusimbi-leon1.github.io/sgss-bible/songs.html](https://walusimbi-leon1.github.io/sgss-bible/songs.html)
   (the `sgss-bible-songs.txt` file — **1,603 songs**, full Bible).
2. It installs **ACE-Step 1.5** (the open-source Suno alternative) in CPU mode.
3. ACE-Step generates the song from the lyrics + a style prompt.
4. The workflow publishes the MP3 as a **GitHub Release** → download & play.

## Usage

Go to **Actions → Generate Song → Run workflow** and set:

| Input | Default | Description |
|---|---|---|
| `song` | `Psalms 23` | The song to match in `sgss-bible-songs.txt` (e.g. `Psalms 23`, `Genesis 1:1-16`, `Song 42`) |
| `title` | *(song)* | Release title |
| `prompt` | gentle hymn | Music style/genre description |

The release appears under **Releases** → tag `song-<timestamp>` with the MP3 attached.

## Notes

- **CPU mode**: runs on standard GitHub runners (no GPU). A ~60s song may take
  a few minutes of generation; the model downloads on first run (~several GB).
- **Model**: `acestep-v15-turbo` by default (fast). DiT-only (LLM/thinking disabled)
  to keep memory/CPU reasonable.
- **License**: lyrics are public domain (CC0) from the SGSS site; generated audio
  is yours. ACE-Step is open source (MIT/Apache).
