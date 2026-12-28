"""Copy finished videos to another device, each only once."""

import os
import re
import shutil
from pathlib import Path

from yt_downloader.channels import Channels
from yt_downloader.history import History
from yt_downloader.logs import logger

# A finished video. Partial and temporary files have more after the ID than an extension.
_FINISHED = re.compile(r".* \[(?P<id>[\w-]{11})\]\.(?:mkv|mp4|webm)")
_CHUNK = 8 * 1024 * 1024


def copy_new(
    source: Path, destination: Path, history: History, rules: Channels, *, force: bool = False
) -> int:
    """Copy the videos this device never received. Return 0, or 1 if anything failed."""
    try:
        destination.mkdir(parents=True, exist_ok=True)
        # The volume's serial number on Windows, so a changed drive letter does not matter.
        device = str(destination.stat().st_dev)
    except OSError as error:
        logger.error("cannot copy to %s; is the device connected? %s", destination, error)
        return 1
    copied = set() if force else history.copied(device)
    videos = {}
    for path in sorted(source.rglob("*")):
        match = _FINISHED.fullmatch(path.name)
        if not match or not path.is_file():
            continue
        # Downloaded before the word was blocked.
        if word := rules.blocked_word({"title": path.stem}):
            logger.info("not copied (blocked word: %s): %s", word, path.stem)
        else:
            videos.setdefault(f"youtube {match['id']}", path)
    new = {video_id: path for video_id, path in videos.items() if video_id not in copied}
    failed = 0
    for number, (video_id, path) in enumerate(new.items(), start=1):
        logger.info("copying %d of %d: %s", number, len(new), path.stem)
        target = destination / path.relative_to(source)
        try:
            _copy(path, target)
        except OSError as error:
            failed += 1
            logger.error("not copied: %s: %s", path.name, error)
        else:
            history.add_copied(device, video_id, str(target))
    logger.info(
        "%d copied to %s, %d copied before, %d failed",
        len(new) - failed,
        destination,
        len(videos) - len(new),
        failed,
    )
    return 1 if failed else 0


def _copy(path: Path, target: Path) -> None:
    size = path.stat().st_size
    if target.is_file() and target.stat().st_size == size:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(target.parent).free
    if free < size:
        raise OSError(f"needs {size / 1e6:.0f} MB but only {free / 1e6:.0f} MB is free")
    temporary = target.with_name(target.name + ".part")
    try:
        with path.open("rb") as reader, temporary.open("wb") as writer:
            shutil.copyfileobj(reader, writer, _CHUNK)
            # Once recorded it is never copied again, so it must really be on the device.
            writer.flush()
            os.fsync(writer.fileno())
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
