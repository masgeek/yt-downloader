"""Live terminal output shared by the download threads."""

import threading
from typing import Any

from rich.console import Console
from rich.progress import BarColumn, Progress, TaskID, TextColumn
from rich.table import Column
from yt_dlp.utils import format_bytes, formatSeconds

from yt_downloader.logs import logger


class Display:
    """Shows a progress bar per active video and one for the whole run.

    When output is redirected, no bars are shown. Also serves as yt-dlp's logger.
    """

    def __init__(self) -> None:
        self._progress = Progress(
            TextColumn(
                "{task.description}",
                markup=False,
                table_column=Column(ratio=1, no_wrap=True, overflow="ellipsis"),
            ),
            BarColumn(bar_width=20),
            TextColumn("{task.fields[detail]}", markup=False, table_column=Column(no_wrap=True)),
            # Shares stderr with the log messages, leaving stdout unused.
            console=Console(stderr=True),
            expand=True,
            refresh_per_second=4,
        )
        self._overall = self._progress.add_task("Reading links", total=None, detail="")
        self._tasks: dict[str, TaskID] = {}
        self._lock = threading.Lock()
        self._warnings: set[str] = set()

    def __enter__(self) -> "Display":
        if self._progress.console.is_terminal:
            self._progress.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._progress.update(self._overall, visible=False)
        if self._progress.console.is_terminal:
            self._progress.stop()

    def overall(self, finished: int, total: int) -> None:
        self._progress.update(
            self._overall,
            description="Total",
            completed=finished,
            total=total,
            detail=f"{finished}/{total} videos",
        )

    def start(self, key: str, name: str) -> None:
        task = self._progress.add_task(name, total=None, detail="reading details")
        with self._lock:
            self._tasks[key] = task

    def downloading(self, key: str, progress: dict[str, Any]) -> None:
        """Update from a yt-dlp progress hook."""
        info = progress.get("info_dict") or {}
        done = progress.get("downloaded_bytes") or 0
        total = progress.get("total_bytes") or progress.get("total_bytes_estimate")
        # Video and audio are separate downloads, each with its own 0-100%.
        parts = ["audio" if info.get("vcodec") == "none" else "video"]
        if total:
            parts.append(f"{min(done / total, 1):4.0%} of {format_bytes(total)}")
        else:
            parts.append(format_bytes(done))
        if progress.get("speed"):
            parts.append(f"{format_bytes(progress['speed'])}/s")
        if progress.get("eta") is not None:
            eta = int(progress["eta"])
            parts.append(f"{eta}s left" if eta < 60 else f"{formatSeconds(eta)} left")
        self._progress.update(
            self._tasks[key],
            description=info.get("title"),
            completed=done,
            total=total,
            detail="  ".join(parts),
        )

    def processing(self, key: str) -> None:
        self._progress.update(self._tasks[key], detail="merging video and audio")

    def finish(self, key: str) -> None:
        with self._lock:
            task = self._tasks.pop(key)
        self._progress.remove_task(task)

    def debug(self, message: str) -> None:
        logger.debug(message)

    def warning(self, message: str) -> None:
        with self._lock:
            if message in self._warnings:
                return
            self._warnings.add(message)
        logger.warning(message)

    def error(self, message: str) -> None:
        # Raised as well, and reported from there.
        logger.debug(message)
