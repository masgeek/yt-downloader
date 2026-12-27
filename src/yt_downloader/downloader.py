"""Translate our options into yt-dlp options and run the download."""

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yt_dlp import YoutubeDL

# The playlist parts expand to nothing for single videos, so one template serves both cases.
OUTPUT_TEMPLATE = (
    "./%(playlist_title,playlist_id|)s/%(playlist_index&{:03d} - |)s%(title)s [%(id)s].%(ext)s"
)


@dataclass(frozen=True)
class DownloadOptions:
    output_dir: Path = field(default_factory=lambda: Path("downloads"))
    max_height: int | None = None
    playlist: bool = False


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def build_ydl_options(options: DownloadOptions, *, ffmpeg: bool) -> dict[str, Any]:
    """Build the yt-dlp options. Pure, so it can be tested without the network."""
    ydl_options: dict[str, Any] = {
        "paths": {"home": str(options.output_dir)},
        "outtmpl": {"default": OUTPUT_TEMPLATE},
        # Separate video and audio streams can only be merged by ffmpeg.
        "format": "bv*+ba/b" if ffmpeg else "b",
        # Only affects URLs that name both a video and a playlist.
        "noplaylist": not options.playlist,
        # Skip unavailable playlist items; yt-dlp still returns a non-zero code.
        "ignoreerrors": "only_download",
        # YouTube extraction needs a JavaScript runtime; yt-dlp enables only deno by default.
        "js_runtimes": {"deno": {}, "node": {}},
    }
    if options.max_height is not None:
        # A sort rather than a filter: falls back to the closest resolution available.
        ydl_options["format_sort"] = [f"res:{options.max_height}"]
    return ydl_options


def download(urls: list[str], options: DownloadOptions) -> int:
    """Download the URLs and return yt-dlp's exit code (0 on success)."""
    with YoutubeDL(build_ydl_options(options, ffmpeg=has_ffmpeg())) as ydl:
        return ydl.download(urls)
