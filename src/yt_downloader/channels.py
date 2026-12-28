"""The rules for which videos may be downloaded: channels, languages and words in titles."""

import re
import tomllib
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).with_name("channels.toml")

_ENTRY = re.compile(r"@\S+|UC[\w-]{22}")


class NotAllowed(Exception):
    pass


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    # Whole words only, so that "pig" does not block "pigeon".
    words = r"[\W_]*".join(re.escape(word) for word in re.findall(r"[^\W_]+", phrase))
    return re.compile(rf"(?<![^\W_]){words}(?![^\W_])", re.IGNORECASE)


class _Matcher:
    def __init__(self, entries: Iterable[str]) -> None:
        # Handles ignore case; channel IDs do not.
        self.handles = {entry.casefold() for entry in entries if entry.startswith("@")}
        self.ids = {entry for entry in entries if not entry.startswith("@")}

    def matches(self, info: dict[str, Any]) -> bool:
        handle = info.get("uploader_id") or ""
        return handle.casefold() in self.handles or info.get("channel_id") in self.ids


class Channels:
    def __init__(
        self,
        allowed: list[str],
        blocked: Sequence[str] = (),
        blocked_words: Sequence[str] = (),
        languages: Sequence[str] = (),
    ) -> None:
        self._languages = set(languages)
        self._blocked_words = {phrase: _phrase_pattern(phrase) for phrase in blocked_words}
        self._allowed = _Matcher(allowed)
        self._blocked = _Matcher(blocked)
        # The Videos tab lists the newest first, without Shorts and live streams.
        self.urls = [
            f"https://www.youtube.com/{'' if entry.startswith('@') else 'channel/'}{entry}/videos"
            for entry in allowed
            if entry.casefold() not in self._blocked.handles and entry not in self._blocked.ids
        ]

    def allow(self, info: dict[str, Any]) -> bool:
        """Check yt-dlp's details of a video. False if they do not name its channel."""
        return self._allowed.matches(info) and not self._is_blocked(info)

    def blocked_word(self, info: dict[str, Any]) -> str | None:
        """Return the blocked word or phrase in the video's title, if any."""
        title = info.get("title") or ""
        return next(
            (p for p, pattern in self._blocked_words.items() if pattern.search(title)), None
        )

    def wrong_language(self, info: dict[str, Any]) -> str | None:
        """Return the video's language if it is known and not an allowed one."""
        if not self._languages:
            return None
        # Such as "en-US", or "en+es" when yt-dlp merges several streams.
        codes = filter(None, (info.get("language") or "").split("+"))
        return next((c for c in codes if c.split("-")[0].lower() not in self._languages), None)

    def _is_blocked(self, info: dict[str, Any]) -> bool:
        return (
            self._blocked.matches(info)
            or self.blocked_word(info) is not None
            or self.wrong_language(info) is not None
        )

    def rule_out(self, info: dict[str, Any]) -> bool:
        """Check a playlist entry, which may lack the details needed to decide."""
        if self._is_blocked(info):
            return True
        undecided = (self._allowed.handles and not info.get("uploader_id")) or (
            self._allowed.ids and not info.get("channel_id")
        )
        return not undecided and not self.allow(info)


def load(path: Path = DEFAULT_PATH) -> Channels:
    """Read the config file. Raises ValueError if its lists are not valid."""
    config = tomllib.loads(path.read_text(encoding="utf-8"))
    allowed, blocked = config.get("channels"), config.get("blocked", [])
    if not isinstance(allowed, list) or not allowed:
        raise ValueError('it needs a list such as channels = ["@msrachel"]')
    if not isinstance(blocked, list):
        raise ValueError("blocked must be a list")
    for entry in allowed + blocked:
        if not isinstance(entry, str) or not _ENTRY.fullmatch(entry):
            raise ValueError(f"{entry!r} is not a channel @handle or ID")
    words = config.get("blocked_words", [])
    if not isinstance(words, list):
        raise ValueError("blocked_words must be a list")
    for word in words:
        # Without a letter or digit, it would match every title.
        if not isinstance(word, str) or not re.search(r"[^\W_]", word):
            raise ValueError(f"{word!r} is not a word or phrase")
    languages = config.get("languages", [])
    if not isinstance(languages, list):
        raise ValueError("languages must be a list")
    for code in languages:
        if not isinstance(code, str) or not re.fullmatch(r"[a-z]{2,3}", code):
            raise ValueError(f'{code!r} is not a language code such as "en"')
    return Channels(allowed, blocked, words, languages)
