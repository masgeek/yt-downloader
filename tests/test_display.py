import io

from rich.console import Console

from yt_downloader import logs
from yt_downloader.display import Display


def render(display):
    console = Console(file=io.StringIO(), width=120)
    console.print(display._progress.get_renderable())
    return console.file.getvalue()


def test_shows_each_active_video_and_the_total():
    display = Display()
    display.overall(1, 12)
    display.start("a", "https://example.com/a")
    display.start("b", "https://example.com/b")
    display.downloading(
        "a",
        {
            "info_dict": {"title": "Trains [HD]", "vcodec": "avc1"},
            "downloaded_bytes": 50 * 1024**2,
            "total_bytes": 200 * 1024**2,
            "speed": 5 * 1024**2,
            "eta": 30,
        },
    )
    output = render(display)
    for expected in ("1/12 videos", "Trains [HD]", "25% of 200.00MiB", "5.00MiB/s", "30s left"):
        assert expected in output
    assert "https://example.com/b" in output

    display.processing("a")
    assert "merging" in render(display)
    display.finish("a")
    assert "Trains" not in render(display)


def test_unknown_size_and_title():
    display = Display()
    display.start("a", "https://example.com/a")
    display.downloading("a", {"downloaded_bytes": 1024})
    output = render(display)
    assert "https://example.com/a" in output
    assert "1.00KiB" in output


def test_log_lines_go_above_the_bars(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr("sys.stderr", stream)
    monkeypatch.setenv("FORCE_COLOR", "1")  # Makes rich treat the stream as a terminal.
    monkeypatch.setenv("TERM", "xterm")
    display = Display()
    logs.start_stderr()
    try:
        with display:
            display.start("a", "video-a")
            display._progress.refresh()
            logs.logger.info("hello")
    finally:
        logs.stop()
    # Written through rich, which clears the bars first, then redraws them below.
    before, after = stream.getvalue().split("hello", 1)
    assert "\x1b[2K" in before
    assert "video-a" in after
