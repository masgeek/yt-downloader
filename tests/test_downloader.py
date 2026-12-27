from pathlib import Path

import pytest
from yt_dlp import YoutubeDL

from yt_downloader.downloader import DownloadOptions, build_ydl_options, output_template

VIDEO = {"id": "abc", "title": "Clip", "ext": "mp4"}


def fmt(format_id, height=None, audio=False):
    return {
        "format_id": format_id,
        "url": f"https://example.com/{format_id}",
        "ext": "mp4" if height else "m4a",
        "height": height,
        "width": height * 16 // 9 if height else None,
        "vcodec": "avc1" if height else "none",
        "acodec": "mp4a" if audio else "none",
    }


def select(options, *, ffmpeg=True):
    """Let the real yt-dlp format selector choose, without the network."""
    info = {
        "id": "abc",
        "title": "Clip",
        "extractor": "test",
        "extractor_key": "Test",
        "webpage_url": "https://example.com",
        "formats": [
            fmt("audio", audio=True),
            fmt("merged360", 360, audio=True),
            fmt("v720", 720),
            fmt("v1080", 1080),
            fmt("v2160", 2160),
        ],
    }
    with YoutubeDL({**build_ydl_options(options, ffmpeg=ffmpeg), "quiet": True}) as ydl:
        return ydl.process_ie_result(info, download=False)["format_id"]


@pytest.mark.parametrize(
    ("max_height", "expected"),
    [(None, "v2160+audio"), (1080, "v1080+audio"), (1440, "v1080+audio"), (720, "v720+audio")],
)
def test_quality_selects_highest_within_limit(max_height, expected):
    assert select(DownloadOptions(max_height=max_height)) == expected


def test_without_ffmpeg_only_merged_formats_are_used():
    assert select(DownloadOptions(max_height=1080), ffmpeg=False) == "merged360"


def test_playlist_flag_controls_noplaylist():
    assert build_ydl_options(DownloadOptions(), ffmpeg=True)["noplaylist"] is False
    assert build_ydl_options(DownloadOptions(playlist=False), ffmpeg=True)["noplaylist"] is True


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({}, "Clip [abc].mp4"),
        (
            {"playlist_title": "Mix", "playlist_index": 2, "n_entries": 10},
            "Mix/002 - Clip [abc].mp4",
        ),
        ({"playlist": "Chan", "playlist_title": "Chan"}, "Chan/Clip [abc].mp4"),
    ],
)
def test_output_path(tmp_path, extra, expected):
    options = build_ydl_options(DownloadOptions(output_dir=tmp_path), ffmpeg=True)
    with YoutubeDL({**options, "quiet": True}) as ydl:
        assert Path(ydl.prepare_filename({**VIDEO, **extra})) == tmp_path / expected


@pytest.mark.parametrize("playlist", ["", "Short", "L" * 95, "\N{PIG FACE}" * 200])
def test_longest_temporary_path_fits_windows(playlist):
    output_dir = Path("C:/Users/someone/Videos/downloads")
    info = {"id": "x" * 11, "title": "\N{PIG FACE}t" * 200, "ext": "f399.mp4.part-Frag1234.part"}
    if playlist:
        info |= {"playlist_title": playlist, "playlist_index": 1, "n_entries": 9}
    options = {"outtmpl": output_template(output_dir, playlist), "paths": {"home": str(output_dir)}}
    with YoutubeDL({**options, "quiet": True}) as ydl:
        path = ydl.prepare_filename(info)
    assert len(path.encode("utf-16-le")) // 2 < 260
