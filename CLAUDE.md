# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

IITA Internal Use

## Commands

Poetry 2.x manages the project; the virtualenv lives in `.venv` (set in `poetry.toml`).

```
poetry install
poetry run yt-downloader URL -q 1080p
poetry run pytest
poetry run pytest tests/test_downloader.py::test_output_path   # single test
poetry run ruff check .
poetry run ruff format .
```

If YouTube extraction breaks, try `poetry update yt-dlp` before changing code: YouTube changes often and yt-dlp releases follow.

## Architecture

A thin CLI over the yt-dlp Python API (not its command line):

- `cli.py` parses arguments into a `DownloadOptions`, warns when ffmpeg is missing, and maps failures to exit codes.
- `downloader.py` turns `DownloadOptions` into a yt-dlp options dict in `build_ydl_options`, then runs it in `download`. A new feature normally means a CLI flag, a `DownloadOptions` field and a change to `build_ydl_options`.

`build_ydl_options` is pure: ffmpeg availability is passed in as an argument, so tests don't depend on the machine.

Behaviour that isn't obvious from the code:

- **ffmpeg decides the available quality.** YouTube serves higher resolutions as separate video and audio streams. Without ffmpeg to merge them, the format falls back to pre-merged files, often 360p, whatever `--quality` says.
- **`--quality` is a preference, not a hard cap.** It uses `format_sort`, so a video with nothing at or below the limit still downloads at the closest resolution.
- **Playlist URLs always download in full.** `--playlist` only matters for URLs containing both `v=` and `list=`.
- **One output template covers videos and playlists.** The playlist folder and index expand to nothing for single videos. yt-dlp's automatic index padding doesn't apply inside `&{}` replacements, hence the explicit `{:03d}`.
- **A JavaScript runtime is required for YouTube.** yt-dlp enables only Deno by default; this project also enables Node.

## Tests

Tests never touch the network. Format selection and output paths run through a real `YoutubeDL` with a made-up info dict, so they check yt-dlp's actual behaviour rather than the option strings. CLI tests replace `cli.download`.
