"""Translate our options into yt-dlp options and run the downloads in parallel."""

import shutil
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yt_dlp import YoutubeDL
from yt_dlp.utils import (
    DownloadCancelled,
    DownloadError,
    PostProcessingError,
    YoutubeDLError,
    locked_file,
)

from yt_downloader import history
from yt_downloader.channels import Channels, NotAllowed
from yt_downloader.display import Display
from yt_downloader.history import History
from yt_downloader.jobs import Job, expand, latest, partial
from yt_downloader.logs import logger

# Windows rejects longer paths unless long path support is switched on.
MAX_PATH = 259
# Room for "001 - ", " [video id]" and yt-dlp's longest temporary suffix, such as
# ".f399.mp4.part-Frag1234.part".
RESERVED = 50
MIN_TITLE = 40
# Text record written by earlier versions, imported into the history database.
LEGACY_ARCHIVE_NAME = ".downloaded.txt"
LOCK_NAME = ".ytd.lock"
DEFAULT_MAX_HEIGHT = 1080
DEFAULT_WORKERS = 3
DEFAULT_PAUSE = 5.0
REQUEST_PAUSE = 1.0
# Continues a partial file under the name it already has.
PARTIAL_TEMPLATE = "./%(partial_folder)s/%(partial_name)s.%(ext)s"
# Errors that mean YouTube is refusing this connection, not just one video.
BLOCK_SIGNS = ("http error 429", "not a bot", "rate-limited")


@dataclass(frozen=True)
class DownloadOptions:
    output_dir: Path = field(default_factory=lambda: Path("downloads"))
    max_height: int | None = DEFAULT_MAX_HEIGHT
    playlist: bool = True
    workers: int = DEFAULT_WORKERS
    force: bool = False
    pause: float = DEFAULT_PAUSE
    latest: int | None = None  # Take only this many videos from each URL, a channel tab.
    popular: bool = False  # Of the newest, prefer the most viewed and longest.
    history_path: Path = history.DEFAULT_PATH
    channels: Channels | None = None  # None allows any; the command line always sets it.


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def output_template(output_dir: Path, playlist: str = "") -> str:
    """Build the file name template, shortening names so that paths fit Windows' limit."""

    def length(text: str) -> int:
        return len(text.encode("utf-16-le", "replace")) // 2  # The unit Windows counts in.

    room = MAX_PATH - RESERVED - length(str(output_dir.absolute())) - len("//")
    folder_limit = max(room - MIN_TITLE, MIN_TITLE)
    title_limit = max(room - min(length(playlist), folder_limit), MIN_TITLE)
    # "B" limits UTF-8 bytes, which are never fewer than the units Windows counts.
    # The playlist parts expand to nothing for single videos, so one template serves both cases.
    return (
        f"./%(playlist_title,playlist_id|).{folder_limit}B/"
        f"%(playlist_index&{{:03d}} - |)s%(title).{title_limit}B [%(id)s].%(ext)s"
    )


def build_ydl_options(options: DownloadOptions, *, ffmpeg: bool) -> dict[str, Any]:
    """Build the yt-dlp options. Pure, so it can be tested without the network."""
    ydl_options: dict[str, Any] = {
        "paths": {"home": str(options.output_dir)},
        "outtmpl": {"default": output_template(options.output_dir)},
        # Separate video and audio streams can only be merged by ffmpeg.
        "format": "bv*+ba/b" if ffmpeg else "b",
        # Only affects URLs that name both a video and a playlist.
        "noplaylist": not options.playlist,
        # YouTube extraction needs a JavaScript runtime; yt-dlp enables only deno by default.
        "js_runtimes": {"deno": {}, "node": {}},
        # Resume partial files, unless starting over.
        "continuedl": not options.force,
        "overwrites": True if options.force else None,
        # The command-line defaults; the Python API does not retry on its own.
        "retries": 10,
        "fragment_retries": 10,
        # Fail rather than record a video with gaps as complete.
        "skip_unavailable_fragments": False,
        # Between page and API requests; "pause" covers the time between videos.
        "sleep_interval_requests": min(REQUEST_PAUSE, options.pause),
        "quiet": True,
        "noprogress": True,
        # Goes to the log file only, and is what makes yt-dlp pass on ffmpeg's errors.
        "verbose": True,
    }
    if ffmpeg:
        # MKV holds any codec, so streams are copied, never re-encoded.
        ydl_options["merge_output_format"] = "mkv"
        # Covers videos that come as a single file and need no merging.
        ydl_options["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": "mkv"}]
        # Lets yt-dlp recognise finished files by their final name.
        ydl_options["final_ext"] = "mkv"
    if options.max_height is not None:
        # A sort rather than a filter: falls back to the closest resolution available.
        ydl_options["format_sort"] = [f"res:{options.max_height}"]
    return ydl_options


def partial_jobs(options: DownloadOptions) -> list[Job]:
    """Return the unfinished videos to complete. None with --force, which starts over."""
    jobs = [] if options.force else partial(options.output_dir)
    if not jobs:
        return []
    # A leftover file of a video that was finished another way needs nothing.
    finished = History(options.history_path).video_ids()
    return [job for job in jobs if f"youtube {job.key}" not in finished]


class Downloader:
    def __init__(self, options: DownloadOptions, display: Display) -> None:
        self._options = options
        self._display = display
        self._ydl_options = {
            **build_ydl_options(options, ffmpeg=has_ffmpeg()),
            "logger": display,
        }
        self._history = History(options.history_path)
        legacy_archive = options.output_dir / LEGACY_ARCHIVE_NAME
        if legacy_archive.is_file():
            self._history.import_ids(legacy_archive.read_text(encoding="utf-8").splitlines())
        self._known_ids = set() if options.force else self._history.video_ids()
        self._cancelled = threading.Event()
        self._worker = threading.local()
        self._blocked = False
        self._tried: set[str] = set()  # Partial downloads this run already dealt with.
        self._counts = {"downloaded": 0, "skipped": 0, "not allowed": 0, "failed": 0}

    def run(self, urls: list[str]) -> int:
        """Download everything and return 0, or 1 if anything failed."""
        self._options.output_dir.mkdir(parents=True, exist_ok=True)
        try:
            # yt-dlp does not lock files on Windows, so two runs would corrupt each other's.
            lock = locked_file(self._options.output_dir / LOCK_NAME, "w", block=False).__enter__()
        except BlockingIOError:
            logger.error(
                f"Another run is already downloading into {self._options.output_dir}. "
                "Wait for it, stop it or choose another folder with -o."
            )
            return 1
        try:
            with self._display:
                self._run(urls)
        finally:
            lock.__exit__()
        logger.info(", ".join(f"{count} {outcome}" for outcome, count in self._counts.items()))
        return 1 if self._counts["failed"] else 0

    def _run(self, urls: list[str]) -> None:
        # Not a "with" block: that would wait for running downloads before cancelling them.
        executor = ThreadPoolExecutor(self._options.workers, thread_name_prefix="download")
        try:
            # Finished before the URLs are even listed, which may itself get this run blocked.
            unfinished = self._allowed_partial_jobs()
            if unfinished:
                logger.info("finishing %d partial downloads first", len(unfinished))
                self._run_jobs(executor, unfinished)
            if not self._blocked:
                self._tried = {job.key for job in unfinished}
                jobs = [job for job in self._collect_jobs(urls) if job.key not in self._tried]
                self._run_jobs(executor, jobs)
        except KeyboardInterrupt:
            self._cancelled.set()
            logger.warning("Stopping; run the same command again to resume.")
            raise
        finally:
            if self._blocked:
                self._cancelled.set()
                logger.error(
                    "YouTube is blocking requests, so the rest was not tried. "
                    "Wait a few hours, then run the same command again to resume."
                )
            executor.shutdown(cancel_futures=True)

    def _run_jobs(self, executor: ThreadPoolExecutor, jobs: list[Job]) -> None:
        total = len(jobs) + sum(self._counts.values())
        pending = {} if self._blocked else {executor.submit(self._download, j): j for j in jobs}
        while pending and not self._blocked:
            self._display.overall(sum(self._counts.values()), total)
            # The timeout keeps Ctrl+C responsive on Windows.
            done, _ = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
            for future in done:
                self._report(pending.pop(future), future)

    def _allowed_partial_jobs(self) -> list[Job]:
        jobs = partial_jobs(self._options)
        channels = self._options.channels
        if not channels:
            return jobs
        refused = self._history.refused()
        allowed = []
        for job in jobs:
            if channels.rule_out({**refused.get(job.key, {}), **job.listed}):
                logger.info("partial file left as it is, not allowed: %s", job.listed["title"])
            else:
                allowed.append(job)
        return allowed

    def _collect_jobs(self, urls: list[str]) -> list[Job]:
        # Keyed by video: two threads must never write the same file.
        jobs: dict[str, Job] = {}
        ruled_out: set[str] = set()
        channels = self._options.channels
        refused = self._history.refused()

        def is_allowed(job: Job) -> bool:
            # Checked again rather than trusted, since the lists may have changed.
            listed = {**refused.get(job.key, {}), **job.listed}
            if channels and channels.rule_out(listed):
                ruled_out.add(job.key)
                logger.debug("not allowed: %s %s", job.url, listed)
                return False
            return True

        def is_new(job: Job) -> bool:
            return not self._is_known(job) and job.key not in self._tried and is_allowed(job)

        with YoutubeDL(self._ydl_options) as ydl:
            for url in urls:
                try:
                    if count := self._options.latest:
                        # Known videos must not count, or a run would find nothing to do.
                        found = latest(ydl, url, count, is_new, popular=self._options.popular)
                    else:
                        found = filter(is_allowed, expand(ydl, url))
                    for job in found:
                        jobs.setdefault(job.key, job)
                except YoutubeDLError as error:
                    self._fail(url, error)
                    if self._blocked:
                        break
        if ruled_out:
            self._counts["not allowed"] += len(ruled_out)
            logger.info("left out %d videos that are not allowed", len(ruled_out))
        return list(jobs.values())

    def _download(self, job: Job) -> dict[str, Any] | None:
        """Runs in a worker thread. Returns None if the video was already downloaded."""
        if not self._is_known(job):
            self._pause()
        logger.debug("starting %s %s %s", job.url, job.extra_info, job.listed)
        parts: set[Path] = set()
        merging = False
        refusal: str | None = None

        def match_rules(info: dict[str, Any], *, incomplete: bool) -> str | None:
            nonlocal refusal
            channels = self._options.channels
            if channels is None or channels.allow(info):
                return None
            self._history.add_refused(job.key, info)
            if word := channels.blocked_word(info):
                refusal = f"blocked word: {word}"
            elif language := channels.wrong_language(info):
                refusal = f"language: {language}"
            else:
                refusal = info.get("channel") or info.get("uploader_id") or "unknown channel"
            return f"not allowed: {refusal}"

        def on_progress(progress: dict[str, Any]) -> None:
            if self._cancelled.is_set():
                raise DownloadCancelled
            if progress["status"] == "downloading":
                self._display.downloading(job.key, progress)
            elif progress["status"] == "finished":
                parts.add(Path(progress["filename"]))

        def on_postprocess(progress: dict[str, Any]) -> None:
            nonlocal merging
            if progress["status"] == "started" and progress["postprocessor"] == "Merger":
                merging = True
                self._display.processing(job.key)

        playlist = job.extra_info.get("playlist_title") or job.extra_info.get("playlist_id") or ""
        if "partial_name" in job.extra_info:
            template = PARTIAL_TEMPLATE
        else:
            template = output_template(self._options.output_dir, playlist)
        ydl_options = {
            **self._ydl_options,
            "outtmpl": {"default": template},
            "match_filter": match_rules,
            "progress_hooks": [on_progress],
            "postprocessor_hooks": [on_postprocess],
            # yt-dlp skips videos in this set, and adds each one it completes.
            "download_archive": set(self._known_ids),
        }
        # YoutubeDL is not thread-safe, so every job gets its own.
        self._display.start(job.key, job.url)
        try:
            with YoutubeDL(ydl_options) as ydl:
                try:
                    info = ydl.extract_info(job.url, extra_info=dict(job.extra_info))
                except DownloadError as error:
                    if not (merging and isinstance(error.exc_info[1], PostProcessingError)):
                        raise
                    # The parts are damaged. Kept, they would fail again on every run.
                    logger.warning("merge failed, downloading again: %s", job.url)
                    for part in parts:
                        part.unlink(missing_ok=True)
                    info = ydl.extract_info(job.url, extra_info=dict(job.extra_info))
                completed = ydl.archive - self._known_ids
        finally:
            self._display.finish(job.key)
        if refusal:
            raise NotAllowed(refusal)
        # Outside YouTube, yt-dlp returns info even for videos it skipped.
        if not info or not completed:
            return None
        files = info.get("requested_downloads") or [{}]
        for video_id in completed:
            self._history.add(
                video_id,
                title=info.get("title"),
                url=info.get("webpage_url") or job.url,
                path=files[0].get("filepath"),
            )
        return info

    def _is_known(self, job: Job) -> bool:
        return f"youtube {job.key}" in self._known_ids

    def _pause(self) -> None:
        """Wait before each of a worker's videos except its first, to go easy on YouTube."""
        if getattr(self._worker, "started", False) and self._cancelled.wait(self._options.pause):
            raise DownloadCancelled
        self._worker.started = True

    def _report(self, job: Job, future: Future) -> None:
        try:
            info = future.result()
        except NotAllowed as error:
            self._counts["not allowed"] += 1
            logger.info("not allowed (%s): %s", error, job.url)
            return
        except Exception as error:  # One bad video must not stop the others.
            self._fail(job.url, error)
            return
        if info is None:
            self._counts["skipped"] += 1
            logger.info("skipped (already downloaded): %s", job.url)
        else:
            self._counts["downloaded"] += 1
            logger.info("done: %s", info.get("title") or job.url)

    def _fail(self, url: str, error: Exception) -> None:
        self._counts["failed"] += 1
        if any(sign in str(error).lower() for sign in BLOCK_SIGNS):
            self._blocked = True
        logger.error("failed: %s: %s", url, error)
        logger.debug("traceback for %s", url, exc_info=error)


def download(urls: list[str], options: DownloadOptions) -> int:
    return Downloader(options, Display()).run(urls)
