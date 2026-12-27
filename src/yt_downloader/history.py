"""SQLite record of finished downloads, independent of where the files are now."""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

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


class History:
    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(_SCHEMA)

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
