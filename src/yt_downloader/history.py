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

# Separate from "refused", so that databases from earlier versions need no change.
_REFUSED_LANGUAGES_SCHEMA = """
CREATE TABLE IF NOT EXISTS refused_languages (
    video_key TEXT PRIMARY KEY,
    language TEXT NOT NULL
)
"""

# What each device received, kept even after the files there are deleted.
_COPIES_SCHEMA = """
CREATE TABLE IF NOT EXISTS copies (
    device TEXT,  -- volume serial number
    video_id TEXT,  -- as in downloads
    path TEXT,
    copied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (device, video_id)
)
"""


class History:
    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(_SCHEMA)
            connection.execute(_REFUSED_SCHEMA)
            connection.execute(_COPIES_SCHEMA)
            connection.execute(_REFUSED_LANGUAGES_SCHEMA)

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

    def copied(self, device: str) -> set[str]:
        with self._connect() as connection:
            rows = connection.execute("SELECT video_id FROM copies WHERE device = ?", (device,))
            return {row[0] for row in rows}

    def add_copied(self, device: str, video_id: str, path: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO copies (device, video_id, path) VALUES (?, ?, ?)",
                (device, video_id, path),
            )

    def refused(self) -> dict[str, dict[str, Any]]:
        """Return the channel and language of refused videos, by Job.key."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT video_key, channel_id, uploader_id, language"
                " FROM refused LEFT JOIN refused_languages USING (video_key)"
            )
            return {
                key: {"channel_id": id_, "uploader_id": handle, "language": language}
                for key, id_, handle, language in rows
            }

    def add_refused(self, video_key: str, info: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO refused VALUES (?, ?, ?)",
                (video_key, info.get("channel_id"), info.get("uploader_id")),
            )
            if info.get("language"):
                connection.execute(
                    "INSERT OR REPLACE INTO refused_languages VALUES (?, ?)",
                    (video_key, info["language"]),
                )
