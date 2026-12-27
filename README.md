# yt-downloader

IITA Internal Use

Command-line YouTube downloader built on [yt-dlp](https://github.com/yt-dlp/yt-dlp).
Only download content you have the right to download.

## Requirements

- Python 3.11+ and [Poetry](https://python-poetry.org/) 2.x
- [ffmpeg](https://ffmpeg.org/) on `PATH`. Without it only pre-merged formats work, often 360p.
- Deno or Node.js on `PATH`, which yt-dlp uses for YouTube extraction

## Usage

```
poetry install
poetry run yt-downloader URL                  # best quality, into downloads/
poetry run yt-downloader URL -q 1080p         # prefer at most 1080p
poetry run yt-downloader PLAYLIST_URL         # every item, in a folder named after the playlist
poetry run yt-downloader VIDEO_URL --playlist # whole playlist when the URL has both v= and list=
poetry run yt-downloader URL -o D:\Videos     # choose the output folder
```

If YouTube downloads start failing, update yt-dlp first: `poetry update yt-dlp`.
