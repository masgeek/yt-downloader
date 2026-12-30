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
.venv\Scripts\activate.ps1     # PowerShell, once per terminal
```

Poetry installs `ytd` in the project's virtual environment, so it works once that is activated. Without
activating, use `poetry run ytd`.

Links that contain `&` need double quotes inside single quotes, or everything after the `&` is lost:
`ytd '"https://www.youtube.com/watch?v=ID&list=ID"'`. In `urls.txt` they need no quotes.

```
ytd                          # everything in urls.txt, up to 1080p, into downloads/
ytd URL                      # one video
ytd PLAYLIST_URL             # every item, in a folder named after the playlist
ytd URL --no-playlist        # only the video when the URL has both v= and list=
ytd URL -q best              # highest quality available
ytd --file talks.txt -j 5    # another file, 5 videos at a time
ytd URL -o D:\Videos         # choose the output folder
```

`urls.txt` and `downloads/` are looked up in the folder you run the command from. With no links,
`ytd` only finishes partial files, if there are any. A URL file
holds one video or playlist URL per line. Blank lines and `#` comments are ignored:

```
# Talks
https://www.youtube.com/watch?v=aqz-KE-bpKQ
https://www.youtube.com/playlist?list=PLAYLIST_ID
```

Three videos download at once by default, including items of the same playlist. YouTube may
throttle or block you if `-j` is set high. To go easier on it, each parallel download waits 5
seconds between videos; change that with `--pause 15`, or `--pause 0` for none.
Connections are closed after each video, and page requests are spaced a second apart. If YouTube
starts blocking requests, the run stops instead of trying the rest. For very long playlists, use
`ytd -j 1 --pause 30`.

Long playlist and video names are shortened when needed to fit Windows' 260-character path limit.

While downloading, each active video shows its own progress bar, speed and time left, with the
overall count above. Video and audio are fetched separately, so each has its own percentage.

**Allowed channels:** only videos from the channels in
[`src/yt_downloader/channels.toml`](src/yt_downloader/channels.toml) are downloaded, whatever the
link. Add or remove channels there by `@handle` or channel ID. Videos from other channels, including
those inside playlists, are left out and counted as "not allowed". The `blocked` list in the same file
always wins over the allowed one, and videos with any of the `blocked_words` in the title are left
out whatever the channel. `languages` limits downloads to videos in English; YouTube states
no language for some songs, so words such as "canciones" are blocked in titles too.

**Newest videos:** `ytd --latest 5` checks every allowed channel and downloads its five newest
videos that you have not downloaded yet, into a folder named after the channel. Once you have the
newest ones, it moves on to older ones. It covers each channel's Videos tab, not Shorts or live
streams. Add `--popular` to choose, from the 30 newest you do not have, those with the most views and
longest runtimes.

To do that every day, register a Windows scheduled task (run it again to change the time):

```
pwsh scripts/schedule-daily.ps1 -At 19:00
Start-ScheduledTask ytd-latest                          # run it now
Unregister-ScheduledTask ytd-latest -Confirm:$false     # stop doing it
```

The task runs in the background while you are signed in, one video at a time with two-minute pauses.
If the computer was off or asleep, it runs when it is next available. Results are in the logs.

**Format:** finished videos are `.mkv`. The original streams are copied, not re-encoded, so there is
no quality loss. Without ffmpeg, files keep the format YouTube provides.

**Resuming:** press Ctrl+C to stop, then run the same command again. Partial files continue
where they left off.

Every run first finishes the partial YouTube videos in the output folder, even if they are no longer in your
links, and only then looks at the links or channels. The channel and word rules still apply to them.
`--force` skips this step.

**No duplicates:** finished videos are recorded in a SQLite database,
`.yt-downloader/history.db` in your home folder, with their title, link, original location and
date. Recorded videos are skipped from then on, wherever you run the command and even if the
file is moved, renamed or deleted. Use `--force` to download them again.

**Copying to another device:** `ytd --copy-to E:\Videos` copies the finished videos in the output
folder to a USB stick, card or drive, without downloading anything. Each device gets a video only once,
even if you delete it there later or the drive letter changes. Reformatting the device makes it count as
a new one. Add a link, `--file` or `--latest 5` to download first and then copy. `--force` copies
everything again. Videos with a blocked word in the title are not copied. The device needs a drive
letter, so phones connected by cable usually do not work.

**Logs:** messages go to stderr, and each run also writes a detailed log to `.yt-downloader/logs`
in your home folder. The log's path is shown if anything fails, and the latest 20 are kept. Add
`-v` to see the detailed output on stderr as well.

Only one run at a time can download into a folder.

If YouTube downloads start failing, update yt-dlp first: `poetry update yt-dlp`.
