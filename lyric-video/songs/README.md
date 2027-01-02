# Song folders

Put each song in its own subfolder here, for example `lyric-video/songs/my-song/`:

```text
lyric-video/songs/my-song/
  song.mp3          # Any single audio file (.mp3, .wav, .m4a, .flac, .ogg, .aac)
  lyrics.lrc        # Timed lyrics (recommended), OR lyrics.txt (plain lines)
  settings.json     # Optional plain-English settings
```

- Only commit audio and lyrics that you own or have permission to use.
- Do **not** commit rendered `.mp4` videos into the repository — the GitHub Actions workflow publishes finished videos as GitHub Releases.
