"""SQLite record of finished downloads, independent of where the files are now."""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path.home() / ".yt-downloader" / "history.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS downloads (
    video_id TEXT PRIMARY KEY,  -- yt-dlp archive ID, such as "youtube aqz-KE-bpKQ"
    title TEXT,
    url TEXT,
    path TEXT,  -- where the file was saved; it may have moved since
    downloaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

# Channels of videos that were looked up and refused, so that they need no second look.
_REFUSED_SCHEMA = """
CREATE TABLE IF NOT EXISTS refused (
    video_key TEXT PRIMARY KEY,  -- Job.key
    channel_id TEXT,
    uploader_id TEXT  -- the @handle
)
"""


class History:
    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(_SCHEMA)
            connection.execute(_REFUSED_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # One connection per operation, since connections cannot be shared between threads.
        connection = sqlite3.connect(self._path, timeout=30)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def video_ids(self) -> set[str]:
        with self._connect() as connection:
            return {row[0] for row in connection.execute("SELECT video_id FROM downloads")}

    def add(self, video_id: str, *, title: str | None, url: str, path: str | None) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO downloads (video_id, title, url, path) VALUES (?, ?, ?, ?)",
                (video_id, title, url, path),
            )

    def import_ids(self, video_ids: Iterable[str]) -> None:
        """Add bare IDs, keeping the details of any already recorded."""
        with self._connect() as connection:
            connection.executemany(
                "INSERT OR IGNORE INTO downloads (video_id) VALUES (?)",
                [(video_id,) for video_id in video_ids],
            )

    def refused_channels(self) -> dict[str, dict[str, Any]]:
        """Return the channel fields of refused videos, by Job.key."""
        with self._connect() as connection:
            rows = connection.execute("SELECT video_key, channel_id, uploader_id FROM refused")
            return {key: {"channel_id": id_, "uploader_id": handle} for key, id_, handle in rows}

    def add_refused(self, video_key: str, info: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO refused VALUES (?, ?, ?)",
                (video_key, info.get("channel_id"), info.get("uploader_id")),
            )
