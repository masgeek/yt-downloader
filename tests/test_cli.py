from pathlib import Path

import pytest
from yt_dlp.utils import DownloadError

from yt_downloader import cli
from yt_downloader.downloader import DownloadOptions


def test_arguments_reach_download(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "download", lambda urls, options: calls.append((urls, options)) or 0)

    assert cli.main(["URL1", "URL2", "-q", "720p", "-o", "out", "--playlist"]) == 0
    assert calls == [
        (["URL1", "URL2"], DownloadOptions(output_dir=Path("out"), max_height=720, playlist=True))
    ]


def test_download_error_returns_1(monkeypatch):
    def fail(urls, options):
        raise DownloadError("boom")

    monkeypatch.setattr(cli, "download", fail)
    assert cli.main(["URL"]) == 1


def test_unknown_quality_is_rejected():
    with pytest.raises(SystemExit):
        cli.main(["URL", "-q", "999p"])


def test_warns_without_ffmpeg(monkeypatch, capsys):
    monkeypatch.setattr(cli, "has_ffmpeg", lambda: False)
    monkeypatch.setattr(cli, "download", lambda urls, options: 0)
    cli.main(["URL"])
    assert "ffmpeg not found" in capsys.readouterr().err
