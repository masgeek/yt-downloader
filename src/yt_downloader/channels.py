"""The list of channels that videos may be downloaded from."""

import re
import tomllib
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).with_name("channels.toml")

_ENTRY = re.compile(r"@\S+|UC[\w-]{22}")


class ChannelNotAllowed(Exception):
    pass


class Channels:
    def __init__(self, entries: list[str]) -> None:
        # The Videos tab lists the newest first, without Shorts and live streams.
        self.urls = [
            f"https://www.youtube.com/{'' if entry.startswith('@') else 'channel/'}{entry}/videos"
            for entry in entries
        ]
        # Handles ignore case; channel IDs do not.
        self._handles = {entry.casefold() for entry in entries if entry.startswith("@")}
        self._ids = {entry for entry in entries if not entry.startswith("@")}

    def allow(self, info: dict[str, Any]) -> bool:
        """Check yt-dlp's details of a video. False if they do not name its channel."""
        handle = info.get("uploader_id") or ""
        return handle.casefold() in self._handles or info.get("channel_id") in self._ids

    def rule_out(self, info: dict[str, Any]) -> bool:
        """Check a playlist entry, which may lack the details needed to decide."""
        undecided = (self._handles and not info.get("uploader_id")) or (
            self._ids and not info.get("channel_id")
        )
        return not undecided and not self.allow(info)


def load(path: Path = DEFAULT_PATH) -> Channels:
    """Read the config file. Raises ValueError if it is not a list of channels."""
    entries = tomllib.loads(path.read_text(encoding="utf-8")).get("channels")
    if not isinstance(entries, list) or not entries:
        raise ValueError('it needs a list such as channels = ["@msrachel"]')
    for entry in entries:
        if not isinstance(entry, str) or not _ENTRY.fullmatch(entry):
            raise ValueError(f"{entry!r} is not a channel @handle or ID")
    return Channels(entries)
