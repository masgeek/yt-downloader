from dataclasses import replace
from pathlib import Path

import pytest

from yt_downloader import channels, cli, logs
from yt_downloader.downloader import DownloadOptions


@pytest.fixture(autouse=True)
def log_dir(monkeypatch, tmp_path):
    directory = tmp_path / "logs"
    monkeypatch.setattr(logs, "DEFAULT_DIR", directory)
    return directory


@pytest.fixture
def calls(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "download", lambda urls, options: calls.append((urls, options)) or 0)
    return calls


def test_arguments_reach_download(calls):
    argv = ["URL1", "URL2", "-q", "720p", "-o", "out", "--no-playlist", "-j", "5", "--force"]
    assert cli.main(argv) == 0
    expected = DownloadOptions(
        output_dir=Path("out"), max_height=720, playlist=False, workers=5, force=True
    )
    ((urls, options),) = calls
    assert urls == ["URL1", "URL2"]
    assert options.channels is not None
    assert replace(options, channels=None) == expected


def test_defaults_to_1080p(calls):
    cli.main(["URL"])
    assert calls[0][1].max_height == 1080


def test_urls_from_file(calls, tmp_path):
    batch = tmp_path / "urls.txt"
    batch.write_text("\ufeff# comment\nURL2\n\n  URL3 # note\n", encoding="utf-8")
    cli.main(["URL1", "--file", str(batch)])
    assert calls[0][0] == ["URL1", "URL2", "URL3"]


def test_urls_txt_is_used_only_when_no_url_is_given(calls, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("urls.txt").write_text("FROM_FILE\n", encoding="utf-8")
    cli.main([])
    cli.main(["URL"])
    assert [urls for urls, _ in calls] == [["FROM_FILE"], ["URL"]]


@pytest.mark.parametrize("content", [None, "", "# https://youtu.be/aaaaaaaaaaa\n"])
def test_no_links_is_not_an_error(calls, content, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    if content is not None:
        Path("urls.txt").write_text(content, encoding="utf-8")
    assert cli.main([]) == 0
    assert "nothing to download" in capsys.readouterr().err
    assert not calls


def test_partial_files_are_finished_without_any_links(calls, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "partial_jobs", lambda options: ["a job"])
    assert cli.main([]) == 0
    assert [urls for urls, _ in calls] == [[]]


@pytest.mark.parametrize("argv", [["--file", "missing.txt"], ["URL", "-j", "0"]])
def test_invalid_input_is_rejected(calls, argv, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        cli.main(argv)
    assert not calls


def test_unknown_quality_is_rejected():
    with pytest.raises(SystemExit):
        cli.main(["URL", "-q", "999p"])


def test_warns_without_ffmpeg(monkeypatch, capsys):
    monkeypatch.setattr(cli, "has_ffmpeg", lambda: False)
    monkeypatch.setattr(cli, "download", lambda urls, options: 0)
    cli.main(["URL"])
    assert "ffmpeg not found" in capsys.readouterr().err


def test_failure_points_to_the_log(monkeypatch, capsys, log_dir):
    def fail(urls, options):
        logs.logger.error("the reason")
        return 1

    monkeypatch.setattr(cli, "download", fail)
    assert cli.main(["URL"]) == 1
    (log,) = log_dir.iterdir()
    output = capsys.readouterr()
    assert str(log) in output.err
    assert "ERROR   the reason" in output.err
    assert output.out == ""
    assert "the reason" in log.read_text(encoding="utf-8")


def test_old_logs_are_removed(log_dir):
    for _ in range(logs.KEEP + 5):
        logs.start_file(log_dir)
        logs.stop()
    assert len(list(log_dir.iterdir())) == logs.KEEP


@pytest.mark.parametrize(("argv", "shown"), [(["URL"], False), (["URL", "-v"], True)])
def test_debug_output_is_always_in_the_file(monkeypatch, capsys, log_dir, argv, shown):
    monkeypatch.setattr(cli, "download", lambda urls, options: logs.logger.debug("detail") or 0)
    cli.main(argv)
    (log,) = log_dir.iterdir()
    assert "detail" in log.read_text(encoding="utf-8")
    assert ("detail" in capsys.readouterr().err) is shown


def test_crash_is_logged(monkeypatch, capsys, log_dir):
    monkeypatch.setattr(cli, "download", lambda urls, options: 1 / 0)
    assert cli.main(["URL"]) == 1
    assert "ZeroDivisionError" in capsys.readouterr().err


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "channels = []",
        'channels = ["@a"]\nblocked = "@b"',
        'channels = ["@a"]\nblocked_words = ["-"]',
        'channels = ["Ms Rachel"]',
        'channels = ["@a"]\nlanguages = ["English"]',
        "x =",
    ],
)
def test_nothing_downloads_without_a_valid_channel_list(calls, content, tmp_path, monkeypatch):
    path = tmp_path / "channels.toml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(channels, "DEFAULT_PATH", path)
    with pytest.raises(SystemExit):
        cli.main(["URL"])
    assert not calls


def test_latest_uses_the_allowed_channels(calls, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("urls.txt").write_text("FROM_FILE\n", encoding="utf-8")
    assert cli.main(["--latest", "5"]) == 0
    ((urls, options),) = calls
    assert urls == channels.load().urls
    assert options.latest == 5


def test_latest_takes_no_urls(calls):
    with pytest.raises(SystemExit):
        cli.main(["URL", "--latest", "5"])
    assert not calls


def test_runs_without_stderr(calls, monkeypatch):
    monkeypatch.setattr("sys.stderr", None)
    assert cli.main(["URL"]) == 0


@pytest.fixture
def copies(monkeypatch, tmp_path):
    copies = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "History", lambda path: None)  # Never the real one.
    monkeypatch.setattr(cli, "copy_new", lambda *args, **kwargs: copies.append(args[1]) or 0)
    return copies


def test_copy_alone_downloads_nothing(calls, copies):
    Path("urls.txt").write_text("FROM_FILE\n", encoding="utf-8")
    assert cli.main(["--copy-to", "../device"]) == 0
    assert copies == [Path("../device")]
    assert not calls


def test_copy_follows_requested_downloads(calls, copies):
    assert cli.main(["--latest", "2", "--popular", "--copy-to", "../device"]) == 0
    assert calls[0][1].popular
    assert len(copies) == 1


@pytest.mark.parametrize("argv", [["--popular"], ["--copy-to", "downloads/usb"]])
def test_misused_options_are_rejected(calls, copies, argv):
    with pytest.raises(SystemExit):
        cli.main(argv)
    assert not calls and not copies
