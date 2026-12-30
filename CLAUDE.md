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

`ytd` is the same command as `yt-downloader`, both defined in `[project.scripts]` and available in the activated virtualenv. Poetry's `.cmd` launchers cut URLs at `&` unless they are double-quoted inside single quotes; `python -m yt_downloader` avoids that. The install is editable, so it always runs the working copy.

If YouTube extraction breaks, try `poetry update yt-dlp` before changing code: YouTube changes often and yt-dlp releases follow.

## Architecture

A thin CLI over the yt-dlp Python API (not its command line):

- `cli.py` parses arguments and the optional URL file into a URL list and a `DownloadOptions`.
- `jobs.py` expands URLs into one `Job` per video, following playlists and channel tabs without extracting each item. This is what lets items of one playlist download in parallel.
- `downloader.py` runs the jobs in a thread pool. `build_ydl_options` maps `DownloadOptions` to yt-dlp options; a new feature normally means a CLI flag, a `DownloadOptions` field and a change there.
- `history.py` stores finished downloads in SQLite, opening a connection per operation because threads cannot share one.
- `logs.py` sets up the `yt_downloader` logger with two handlers: stderr (INFO, or DEBUG with `-v`) and one file per run in `~/.yt-downloader/logs`, which always has yt-dlp's debug output and ffmpeg's errors. Look there first when a download fails.
- `display.py` shows live progress bars with `rich` on stderr and acts as yt-dlp's logger. Report through `logger`, never `print`: rich replaces `sys.stderr` while the bars are shown, so log lines appear above them.

`build_ydl_options` is pure: ffmpeg availability is passed in as an argument, so tests don't depend on the machine.

Threading rules:

- Each job creates its own `YoutubeDL`, which is not thread-safe.
- Jobs are deduplicated by video (`Job.key`) before starting, so two threads never write the same file.
- Each run holds a lock on `<output-dir>/.ytd.lock`. yt-dlp does not lock files on Windows, and two runs writing the same `.part` file silently corrupt it. Never start a test download into a folder the user is downloading into.
- A failed merge means damaged parts: they are deleted and the video is downloaded again, once.
- Ctrl+C sets an event that the progress hook checks, which stops transfers but keeps `.part` files.

Behaviour that isn't obvious from the code:

- **ffmpeg decides the available quality.** YouTube serves higher resolutions as separate video and audio streams. Without ffmpeg to merge them, the format falls back to pre-merged files, often 360p, whatever `--quality` says.
- **Finished files are MKV when ffmpeg is available**, by stream copy: merged directly to MKV, or remuxed if the video came as one file.
- **`--quality` is a preference, not a hard cap.** It uses `format_sort`, so a video with nothing at or below the limit still downloads at the closest resolution.
- **With no URL and no `--file`, `urls.txt` in the current folder is used.** It is gitignored, as are downloads.
- **Playlist URLs always download in full.** So do URLs containing both `v=` and `list=`, unless `--no-playlist` is given.
- **Finished videos are tracked in SQLite, in `~/.yt-downloader/history.db`**, shared by all output folders. A recorded video is skipped even if its file is gone or another quality is requested; `--force` overrides this. yt-dlp gets the known IDs as a `download_archive` set and adds each video it completes, which is how `_download` knows what to record.
- **`<output-dir>/.downloaded.txt` is the old tracking file.** It is imported at startup and never written.
- **The Python API lacks some command-line defaults**, such as retries, so `build_ydl_options` sets them.
- **Jobs carry the playlist fields themselves** (`Job.extra_info`), because yt-dlp only sees single videos. It clears `playlist_index` unless `playlist` is also set.
- **One output template covers videos and playlists.** The playlist folder and index expand to nothing for single videos. yt-dlp's automatic index padding doesn't apply inside `&{}` replacements, hence the explicit `{:03d}`.
- **Names are shortened to fit Windows' 260-character path limit.** `output_template` works out the room left by the output folder and playlist name, so names that fit stay unchanged and partial files still resume.
- **`--pause` waits in each worker between videos**, not before its first and not before YouTube videos already in the history.
- **Only channels in `src/yt_downloader/channels.toml` are allowed.** Matching uses the @handle or channel ID, never the display name, which anyone can copy. Playlist entries that name another channel are dropped without a request; the rest are checked by yt-dlp's `match_filter` after extraction, where an unknown channel is refused. The `blocked` list wins over the allowed one, and `blocked_words` refuses titles from any channel, matching whole words and ignoring case and punctuation. Refused videos are kept in the `refused` table with their channel, so later runs drop them without a request unless the lists change. The CLI always loads the list; `DownloadOptions.channels=None` (any channel) is for tests.
- **`--latest N` takes its URLs from the channel list**, not `urls.txt`. Files get no index, because positions change with every new video. `scripts/schedule-daily.ps1` runs it daily as the Windows task `ytd-latest`, with `pythonw.exe`, where `sys.stderr` is `None`: only the log file shows what happened.
- **`languages` is checked after extraction**, against the language yt-dlp reports for the chosen audio, and unknown is allowed. Refusals are remembered in `refused_languages`. The language tag inside a finished MKV means nothing: it reads as `eng` when unset.
- **`--latest` looks past videos in the history**, so N means N new ones per channel, taken lazily page by page. `--popular` ranks the first `POPULAR_POOL` new ones by their place in views plus their place in runtime. Members-only and upcoming videos are left out, or they would fail every day and use up the N.
- **`--copy-to` alone only copies** (`copying.py`); with a URL, `--file` or `--latest` it copies after downloading. Copies are recorded per device in the `copies` table, by volume serial number (`st_dev`), and are never repeated without `--force`, so a copy is flushed to the device before it is recorded.
- **Every run finishes partial files first**, before listing any URL and even with no URLs. `jobs.partial` finds them by the video ID in the file name, and they keep that exact name (`PARTIAL_TEMPLATE`), since titles and playlist positions change. Videos in the history are ignored, the channel rules apply, and `--force` skips the step.
- **A block stops the whole run.** Errors matching `BLOCK_SIGNS` (HTTP 429, bot checks) cancel the remaining jobs, because retrying would prolong the block.
- **A JavaScript runtime is required for YouTube.** yt-dlp enables only Deno by default; this project also enables Node.

## Tests

Tests never touch the internet. `test_downloader.py` runs a real `YoutubeDL` on a made-up info dict, so it checks yt-dlp's actual behaviour rather than the option strings. `test_download.py` downloads from a local HTTP server to cover resuming, tracking and failures. CLI tests replace `cli.download`. Tests that build a `Downloader` must set `history_path`, or they write to the real history.
