"""Command-line interface."""

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from yt_dlp.utils import read_batch_urls

from yt_downloader import channels, logs
from yt_downloader.downloader import (
    DEFAULT_MAX_HEIGHT,
    DEFAULT_PAUSE,
    DEFAULT_WORKERS,
    DownloadOptions,
    download,
    has_ffmpeg,
)
from yt_downloader.logs import logger

DEFAULT_URL_FILE = Path("urls.txt")

QUALITIES = {
    "best": None,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
}


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def seconds(value: str) -> float:
    number = float(value)
    if not 0 <= number <= 3600:
        raise argparse.ArgumentTypeError("must be between 0 and 3600")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yt-downloader", description="Download YouTube videos and playlists."
    )
    parser.add_argument("urls", nargs="*", metavar="URL", help="video or playlist URL")
    parser.add_argument(
        "-f",
        "--file",
        type=Path,
        help="text file with one video or playlist URL per line; # starts a comment "
        f"(default: {DEFAULT_URL_FILE} in the current folder, if no URL is given)",
    )
    parser.add_argument(
        "--latest",
        type=positive_int,
        metavar="N",
        help="instead of URLs, check every allowed channel and download its N newest videos",
    )
    parser.add_argument(
        "-q",
        "--quality",
        choices=QUALITIES,
        default=f"{DEFAULT_MAX_HEIGHT}p",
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
        action=argparse.BooleanOptionalAction,
        default=True,
        help="when a video URL also names a playlist, download all of it (default) or only "
        "the video",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=positive_int,
        default=DEFAULT_WORKERS,
        help="how many videos to download at once (default: %(default)s)",
    )
    parser.add_argument(
        "--pause",
        type=seconds,
        default=DEFAULT_PAUSE,
        metavar="SECONDS",
        help="wait between videos, for each parallel download (default: %(default)g)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="download again from scratch, even if already downloaded",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="also show yt-dlp's debug output on stderr; the log file always has it",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    urls = list(args.urls)
    url_file = args.file
    if args.latest and (urls or url_file):
        parser.error("--latest checks the allowed channels, so it takes no URL or --file")
    if not urls and not url_file and not args.latest:
        if not DEFAULT_URL_FILE.is_file():
            parser.error(f"no URLs given; pass a URL, use --file or create {DEFAULT_URL_FILE}")
        url_file = DEFAULT_URL_FILE
    if url_file:
        try:
            file_urls = read_batch_urls(url_file.open(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as error:
            parser.error(f"cannot read {url_file}: {error}")
        urls += file_urls
    if not urls and not args.latest:
        parser.error(f"{url_file} contains no URLs")
    try:
        allowed_channels = channels.load(channels.DEFAULT_PATH)
    except (OSError, ValueError) as error:
        parser.error(f"cannot use {channels.DEFAULT_PATH}: {error}")
    if args.latest:
        urls = allowed_channels.urls
    options = DownloadOptions(
        output_dir=args.output_dir,
        max_height=QUALITIES[args.quality],
        playlist=args.playlist,
        workers=args.jobs,
        force=args.force,
        pause=args.pause,
        latest=args.latest,
        channels=allowed_channels,
    )
    if sys.stderr:  # None under pythonw.exe, which the daily task uses.
        logs.start_stderr(logging.DEBUG if args.verbose else logging.INFO)
    log_path = logs.start_file(logs.DEFAULT_DIR)
    try:
        logger.debug("%s, urls=%s", options, urls)
        if url_file:
            logger.info("read %d URLs from %s", len(file_urls), url_file)
        if not has_ffmpeg():
            logger.warning("ffmpeg not found; limited to pre-merged formats, often 360p on YouTube")
        exit_code = download(urls, options)
        if exit_code:
            logger.info("details: %s", log_path)
        return exit_code
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return 130
    except Exception:
        logger.exception("crashed; details: %s", log_path)
        return 1
    finally:
        logs.stop()
