"""Logging to stderr, and in full detail to one file per run."""

import logging
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_DIR = Path.home() / ".yt-downloader" / "logs"
KEEP = 20

logger = logging.getLogger("yt_downloader")
logger.setLevel(logging.DEBUG)
logger.propagate = False


class _StderrHandler(logging.Handler):
    """Looks up sys.stderr on every write.

    While the progress bars are shown, rich replaces sys.stderr to print lines above them. A
    StreamHandler would keep writing to the original stream, through the bars.
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            sys.stderr.write(self.format(record) + "\n")
            sys.stderr.flush()
        except Exception:
            self.handleError(record)


def start_stderr(level: int = logging.INFO) -> None:
    handler = _StderrHandler(level)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
    logger.addHandler(handler)


def start_file(directory: Path) -> Path:
    """Log everything to a new file in the directory, keeping only the most recent ones."""
    directory.mkdir(parents=True, exist_ok=True)
    for old in sorted(directory.glob("ytd-*.log"))[: -(KEEP - 1)]:
        try:
            old.unlink()
        except OSError:
            pass  # Still open in another run.
    path = directory / f"ytd-{datetime.now():%Y%m%d-%H%M%S-%f}.log"
    handler = logging.FileHandler(path, encoding="utf-8")
    # The thread name tells parallel downloads apart.
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s [%(threadName)s] %(message)s")
    )
    logger.addHandler(handler)
    return path


def stop() -> None:
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()
