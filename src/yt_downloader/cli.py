"""Command-line interface."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from yt_dlp.utils import YoutubeDLError

from yt_downloader.downloader import DownloadOptions, download, has_ffmpeg

QUALITIES = {
    "best": None,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yt-downloader", description="Download YouTube videos and playlists."
    )
    parser.add_argument("urls", nargs="+", metavar="URL", help="video or playlist URL")
    parser.add_argument(
        "-q",
        "--quality",
        choices=QUALITIES,
        default="best",
        help="preferred maximum resolution (default: %(default)s)",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=Path("downloads"),
        help="where to save files (default: %(default)s)",
    )
    parser.add_argument(
        "-p",
        "--playlist",
        action="store_true",
        help="download the whole playlist when a video URL also names one",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not has_ffmpeg():
        print(
            "warning: ffmpeg not found; limited to pre-merged formats, often 360p on YouTube",
            file=sys.stderr,
        )
    options = DownloadOptions(
        output_dir=args.output_dir,
        max_height=QUALITIES[args.quality],
        playlist=args.playlist,
    )
    try:
        return download(args.urls, options)
    except YoutubeDLError:
        # yt-dlp has already printed the error.
        return 1
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130
