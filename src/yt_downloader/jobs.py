"""Expand URLs into single-video jobs, so playlist items can download in parallel."""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from itertools import islice
from pathlib import Path
from typing import Any

from yt_dlp import YoutubeDL
from yt_dlp.extractor.youtube import YoutubeIE

WATCH_URL = "https://www.youtube.com/watch?v={}"

# What yt-dlp leaves behind, such as "Title [id].f399.mp4.part". A stream that finished but was
# never merged has no ".part".
_PARTIAL = re.compile(
    r"(?P<name>(?P<title>.*) \[(?P<id>[\w-]{11})\])\.(?:.+\.part(?:-Frag\d+.*)?|f[^.]+\.\w+)"
)


@dataclass(frozen=True)
class Job:
    url: str
    # Playlist fields for the output template; yt-dlp only sets them when it walks a playlist.
    extra_info: dict[str, Any] = field(default_factory=dict)
    # The title and channel fields YouTube listed with a playlist entry, if any.
    listed: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        """Identify the video, whichever form of YouTube URL was used."""
        return YoutubeIE.get_temp_id(self.url) if YoutubeIE.suitable(self.url) else self.url


def expand(ydl: YoutubeDL, url: str, ie_key: str | None = None) -> Iterator[Job]:
    """Yield a job per video. Plain YouTube video URLs need no network request."""
    if YoutubeIE.suitable(url):
        yield Job(url)
        return
    # process=False lists playlist items without extracting each one.
    result = ydl.extract_info(url, download=False, process=False, ie_key=ie_key)
    if result:
        yield from _from_result(ydl, result, url)


def latest(ydl: YoutubeDL, url: str, count: int) -> Iterator[Job]:
    """Yield the first videos of a channel tab, which lists the newest first."""
    result = ydl.extract_info(url, download=False, process=False)
    name = result.get("channel") or result.get("title")
    # No index: positions change with every new video. The folder is named after the channel.
    extra_info = {"playlist": name, "playlist_id": result.get("id"), "playlist_title": name}
    # Entries load page by page, so stopping early saves requests.
    for entry in islice(filter(None, result["entries"]), count):
        for job in _from_result(ydl, entry, url):
            yield replace(job, extra_info=extra_info)


def partial(output_dir: Path) -> list[Job]:
    """Return a job per unfinished YouTube video in the folder, most recent first."""
    found = []
    for path in output_dir.rglob("*"):
        match = _PARTIAL.fullmatch(path.name)
        if match and path.is_file():
            found.append((path.stat().st_mtime, path, match))
    jobs: dict[str, Job] = {}
    for _, path, match in sorted(found, key=lambda item: item[0], reverse=True):
        folder = path.parent.relative_to(output_dir)
        # The exact name, because the title or the place in the playlist may have changed.
        extra_info = {
            "partial_folder": "" if folder == Path() else folder.as_posix(),
            "partial_name": match["name"],
        }
        job = Job(WATCH_URL.format(match["id"]), extra_info, {"title": match["title"]})
        jobs.setdefault(job.key, job)
    return list(jobs.values())


def _from_result(ydl: YoutubeDL, result: dict[str, Any], url: str) -> Iterator[Job]:
    kind = result.get("_type", "video")
    if kind in ("playlist", "multi_video"):
        for index, entry in enumerate(result["entries"], start=1):
            if not entry:
                continue
            extra_info = {
                # yt-dlp clears playlist_index unless "playlist" is present.
                "playlist": result.get("title") or result.get("id"),
                "playlist_id": result.get("id"),
                "playlist_title": result.get("title"),
                "playlist_index": index,
            }
            for job in _from_result(ydl, entry, url):
                # Nested playlists (channel tabs) keep the innermost playlist's details.
                yield job if job.extra_info else replace(job, extra_info=extra_info)
    elif kind in ("url", "url_transparent"):
        if _may_be_playlist(result):
            yield from expand(ydl, result["url"], result.get("ie_key"))
        else:
            keys = ("title", "channel_id", "uploader_id")
            listed = {key: result[key] for key in keys if result.get(key)}
            yield Job(result["url"], listed=listed)
    else:
        yield Job(result.get("webpage_url") or url)


def _may_be_playlist(result: dict[str, Any]) -> bool:
    ie_key = result.get("ie_key") or ""
    return ie_key.startswith("Youtube") and ie_key != YoutubeIE.ie_key()
