"""End-to-end downloads from a local HTTP server."""

import shutil
import sqlite3
import subprocess
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError, PostProcessingError, locked_file

from yt_downloader import downloader, jobs, logs
from yt_downloader.channels import Channels, NotAllowed
from yt_downloader.display import Display
from yt_downloader.downloader import (
    LEGACY_ARCHIVE_NAME,
    LOCK_NAME,
    Downloader,
    DownloadOptions,
    download,
)
from yt_downloader.history import History
from yt_downloader.jobs import Job

BODY = bytes(range(256)) * 4096


FFMPEG = shutil.which("ffmpeg")


@pytest.fixture(autouse=True)
def no_ffmpeg(monkeypatch):
    """The served bytes are not real video, so ffmpeg could not process them."""
    monkeypatch.setattr(downloader, "has_ffmpeg", lambda: False)


@pytest.fixture(autouse=True)
def stderr_log():
    logs.start_stderr()
    yield
    logs.stop()


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            requested = self.headers.get("Range")
            httpd.requests.append((self.command, self.path, requested))
            if "blocked" in self.path:
                self.send_error(429)
                return
            if "missing" in self.path:
                self.send_error(404)
                return
            start = int(requested.split("=")[1].split("-")[0]) if requested else 0
            self.send_response(206 if requested else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(BODY) - start))
            if requested:
                self.send_header("Content-Range", f"bytes {start}-{len(BODY) - 1}/{len(BODY)}")
            self.end_headers()
            if self.command == "GET":
                try:
                    self.wfile.write(BODY[start:])
                except OSError:
                    pass  # The client stopped reading.

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.requests = []
    httpd.base = f"http://127.0.0.1:{httpd.server_port}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def make_options(path, **kwargs):
    # Never the default history: tests must not touch the real one.
    return DownloadOptions(
        **{"output_dir": path, "history_path": path / "history.db", "pause": 0, **kwargs}
    )


def videos(path):
    return sorted(path.rglob("*.mp4"))


def test_failure_does_not_stop_other_downloads(server, tmp_path, capsys):
    urls = [f"{server.base}/{name}.mp4" for name in ("a", "missing", "b")]
    assert download(urls, make_options(tmp_path)) == 1
    assert [v.read_bytes() for v in videos(tmp_path)] == [BODY, BODY]
    assert "2 downloaded, 0 skipped, 0 not allowed, 1 failed" in capsys.readouterr().err


def test_moved_videos_are_not_downloaded_again(server, tmp_path, capsys):
    url = f"{server.base}/a.mp4"
    assert download([url, url], make_options(tmp_path)) == 0
    (video,) = videos(tmp_path)
    with sqlite3.connect(tmp_path / "history.db") as connection:
        rows = connection.execute("SELECT title, url, path FROM downloads").fetchall()
    connection.close()
    assert rows == [("a", url, str(video))]
    video.unlink()  # Moved out of reach.

    # Even into another folder, since the history covers all of them.
    assert download([url], make_options(tmp_path, output_dir=tmp_path / "other")) == 0
    assert videos(tmp_path) == []
    assert "0 downloaded, 1 skipped" in capsys.readouterr().err

    assert download([url], make_options(tmp_path, force=True)) == 0
    assert videos(tmp_path) == [video]


def test_legacy_archive_is_imported(server, tmp_path):
    url = f"{server.base}/a.mp4"
    assert download([url], make_options(tmp_path)) == 0
    (video_id,) = History(tmp_path / "history.db").video_ids()
    (tmp_path / "history.db").unlink()
    videos(tmp_path)[0].unlink()
    (tmp_path / LEGACY_ARCHIVE_NAME).write_text(video_id + "\n", encoding="utf-8")

    assert download([url], make_options(tmp_path)) == 0
    assert videos(tmp_path) == []


def test_interrupted_download_resumes(server, tmp_path, monkeypatch):
    options = make_options(tmp_path)
    url = f"{server.base}/a.mp4"
    interrupted = Downloader(options, Display())
    calls = []

    # Cancel from inside the transfer, once some data has been written.
    def cancel_later():
        calls.append(1)
        return len(calls) > 1

    monkeypatch.setattr(interrupted._cancelled, "is_set", cancel_later)
    assert interrupted.run([url]) == 1
    (part,) = tmp_path.rglob("*.part")
    size = part.stat().st_size
    assert 0 < size < len(BODY)
    assert History(options.history_path).video_ids() == set()

    server.requests.clear()
    assert download([url], options) == 0
    assert any(r and r.startswith(f"bytes={size}-") for _, _, r in server.requests)
    assert videos(tmp_path)[0].read_bytes() == BODY


def test_ctrl_c_cancels_running_downloads(tmp_path, monkeypatch):
    instance = Downloader(make_options(tmp_path), Display())
    monkeypatch.setattr(instance, "_collect_jobs", lambda urls: [Job("x")])
    monkeypatch.setattr(instance, "_download", lambda job: instance._cancelled.wait(10))

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(downloader, "wait", interrupt)
    with pytest.raises(KeyboardInterrupt):
        instance.run(["x"])
    assert instance._cancelled.is_set()


def test_downloads_run_in_parallel(tmp_path, monkeypatch):
    instance = Downloader(make_options(tmp_path, workers=3), Display())
    barrier = threading.Barrier(3, timeout=10)  # Breaks unless three jobs overlap.
    monkeypatch.setattr(instance, "_collect_jobs", lambda urls: [Job(u) for u in urls])
    monkeypatch.setattr(instance, "_download", lambda job: {"title": str(barrier.wait())})
    assert instance.run(["x", "y", "z"]) == 0


def test_playlist_job_uses_playlist_folder(server, tmp_path):
    instance = Downloader(make_options(tmp_path), Display())
    extra = {"playlist": "Mix", "playlist_title": "Mix", "playlist_index": 2}
    instance._download(Job(f"{server.base}/a.mp4", extra))
    (video,) = videos(tmp_path)
    assert video.parent == tmp_path / "Mix"
    assert video.name.startswith("002 - ")


def test_untracked_existing_file_is_recorded_not_downloaded(server, tmp_path):
    options = make_options(tmp_path)
    url = f"{server.base}/a.mp4"
    assert download([url], options) == 0
    options.history_path.unlink()
    (video,) = videos(tmp_path)
    video.write_bytes(b"existing")

    assert download([url], options) == 0
    assert video.read_bytes() == b"existing"
    assert len(History(options.history_path).video_ids()) == 1


def test_second_run_in_the_same_folder_is_refused(server, tmp_path, capsys):
    url = f"{server.base}/a.mp4"
    with locked_file(tmp_path / LOCK_NAME, "w"):
        assert download([url], make_options(tmp_path)) == 1
    assert "Another run" in capsys.readouterr().err
    assert not server.requests
    assert download([url], make_options(tmp_path)) == 0


@pytest.mark.parametrize("failures", [1, 2])
def test_failed_merge_discards_parts_and_retries_once(tmp_path, monkeypatch, failures):
    part = tmp_path / "video.f399.mp4"
    seen = []

    def extract_info(ydl, url, **kwargs):
        seen.append(part.exists())
        part.write_bytes(b"data")
        for hook in ydl.params["progress_hooks"]:
            hook({"status": "finished", "filename": str(part)})
        for hook in ydl.params["postprocessor_hooks"]:
            hook({"status": "started", "postprocessor": "Merger"})
        if len(seen) <= failures:
            error = PostProcessingError("Conversion failed!")
            raise DownloadError("failed", (type(error), error, None))
        ydl.archive.add("test id")
        return {"title": "video"}

    monkeypatch.setattr(YoutubeDL, "extract_info", extract_info)
    instance = Downloader(make_options(tmp_path), Display())
    monkeypatch.setattr(instance, "_collect_jobs", lambda urls: [Job("x")])
    assert instance.run(["x"]) == failures - 1
    assert seen == [False, False]


@pytest.mark.skipif(not FFMPEG, reason="needs ffmpeg")
@pytest.mark.parametrize("separate_audio", [True, False])
def test_final_file_is_mkv(tmp_path, monkeypatch, separate_audio):
    monkeypatch.setattr(downloader, "has_ffmpeg", lambda: True)
    source, output = tmp_path / "source", tmp_path / "output"
    source.mkdir()
    for name, generator in [("v.webm", "testsrc=d=1"), ("a.webm", "sine=d=1")]:
        command = [FFMPEG, "-v", "error", "-f", "lavfi", "-i", generator, str(source / name)]
        subprocess.run(command, check=True)
    handler = partial(SimpleHTTPRequestHandler, directory=str(source))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    video = {"format_id": "v", "url": f"{base}/v.webm", "ext": "webm", "height": 240}
    audio = {"format_id": "a", "url": f"{base}/a.webm", "ext": "webm", "vcodec": "none"}
    if separate_audio:
        formats = [{**video, "vcodec": "vp9", "acodec": "none"}, {**audio, "acodec": "opus"}]
    else:
        formats = [{**video, "vcodec": "vp9", "acodec": "opus"}]

    def extract_info(ydl, url, **kwargs):
        info = {"id": "x", "title": "T", "extractor": "t", "extractor_key": "T"}
        return ydl.process_ie_result({**info, "webpage_url": base, "formats": formats})

    monkeypatch.setattr(YoutubeDL, "extract_info", extract_info)
    options = make_options(output, history_path=tmp_path / "history.db")
    instance = Downloader(options, Display())
    monkeypatch.setattr(instance, "_collect_jobs", lambda urls: [Job("x")])
    assert instance.run(["x"]) == 0
    httpd.shutdown()
    httpd.server_close()
    assert [p.name for p in output.iterdir() if p.name != LOCK_NAME] == ["T [x].mkv"]
    assert (output / "T [x].mkv").read_bytes()[:4] == b"\x1a\x45\xdf\xa3"


def test_long_names_fit_the_windows_path_limit(server, tmp_path):
    title = "Mix \N{PIG FACE} | " * 30
    playlist = {"playlist": title, "playlist_title": title, "playlist_index": 1, "title": title}
    options = make_options(tmp_path)
    Downloader(options, Display())._download(Job(f"{server.base}/{'x' * 11}.mp4", playlist))
    (video,) = videos(tmp_path)
    assert video.stat().st_size == len(BODY)
    assert len(str(video).encode("utf-16-le")) // 2 < 260


def test_pauses_between_videos_but_not_before_the_first(server, tmp_path, monkeypatch):
    waits = []
    downloader_ = Downloader(make_options(tmp_path, workers=1, pause=7), Display())
    monkeypatch.setattr(downloader_._cancelled, "wait", lambda seconds: waits.append(seconds))
    assert downloader_.run([f"{server.base}/{name}.mp4" for name in "abc"]) == 0
    assert waits == [7, 7]


def test_stops_when_the_site_blocks_requests(server, tmp_path):
    urls = [f"{server.base}/{name}.mp4" for name in ("a", "blocked", "b", "c")]
    assert Downloader(make_options(tmp_path, workers=1), Display()).run(urls) == 1
    # "b" may have started before the block was noticed, but nothing after it.
    assert not any("/c.mp4" in path for _, path, _ in server.requests)


def test_disconnects_before_pausing(server, tmp_path, monkeypatch):
    handler = server.RequestHandlerClass
    handler.protocol_version = "HTTP/1.1"  # Keeps connections open until the client closes.
    connections = {"opened": 0, "open": 0}
    setup, finish = handler.setup, handler.finish

    def on_setup(self):
        connections["opened"] += 1
        connections["open"] += 1
        setup(self)

    def on_finish(self):
        finish(self)
        connections["open"] -= 1

    monkeypatch.setattr(handler, "setup", on_setup)
    monkeypatch.setattr(handler, "finish", on_finish)
    downloader_ = Downloader(make_options(tmp_path, workers=1, pause=0.01), Display())
    during_pause = []

    def on_pause(seconds):
        deadline = time.monotonic() + 5  # The server notices a disconnect slightly later.
        while connections["open"] and time.monotonic() < deadline:
            time.sleep(0.01)
        during_pause.append(connections["open"])

    monkeypatch.setattr(downloader_._cancelled, "wait", on_pause)
    assert downloader_.run([f"{server.base}/{name}.mp4" for name in "ab"]) == 0
    assert during_pause == [0]
    assert connections["opened"] >= 2


@pytest.mark.parametrize(("handle", "allowed"), [("@msrachel", True), ("@other", False)])
def test_channel_is_checked_before_downloading(server, tmp_path, handle, allowed):
    options = make_options(tmp_path, channels=Channels(["@MsRachel"]))
    job = Job(f"{server.base}/a.mp4", {"uploader_id": handle})
    if allowed:
        Downloader(options, Display())._download(job)
    else:
        with pytest.raises(NotAllowed):
            Downloader(options, Display())._download(job)
    assert bool(videos(tmp_path)) is allowed
    assert bool(History(options.history_path).video_ids()) is allowed


def test_other_channels_are_left_out_of_playlists(server, tmp_path, monkeypatch, capsys):
    jobs = [
        Job(f"{server.base}/listed.mp4", {}, {"uploader_id": "@other"}),
        Job(f"{server.base}/unlisted.mp4"),  # Only found out by looking at the video.
    ]
    monkeypatch.setattr(downloader, "expand", lambda ydl, url: jobs)
    options = make_options(tmp_path, channels=Channels(["@msrachel"]))
    assert Downloader(options, Display()).run(["PLAYLIST"]) == 0
    assert not videos(tmp_path)
    assert not any("/listed.mp4" in path for _, path, _ in server.requests)
    assert "0 downloaded, 0 skipped, 2 not allowed, 0 failed" in capsys.readouterr().err


def test_latest_limits_each_channel_and_skips_known_videos(server, tmp_path, monkeypatch):
    def tab(self, url, **kwargs):
        entries = [{"_type": "url", "url": f"{server.base}/{n}.mp4"} for n in "abc"]
        return {"_type": "playlist", "channel": "Chan", "entries": entries}

    options = make_options(tmp_path, latest=2)
    with monkeypatch.context() as patch:
        patch.setattr(YoutubeDL, "extract_info", tab)
        jobs = Downloader(options, Display())._collect_jobs(["TAB"])
    assert [job.url[-5:] for job in jobs] == ["a.mp4", "b.mp4"]
    first = Downloader(options, Display())
    monkeypatch.setattr(first, "_collect_jobs", lambda urls: jobs)
    assert first.run(["TAB"]) == 0
    assert {video.parent.name for video in videos(tmp_path)} == {"Chan"}
    second = Downloader(options, Display())
    assert [second._download(job) for job in jobs] == [None, None]


def test_latest_looks_past_videos_in_the_history(tmp_path, monkeypatch):
    ids = [letter * 11 for letter in "abcd"]

    def tab(self, url, **kwargs):
        entries = [{"_type": "url", "url": f"https://youtu.be/{id_}"} for id_ in ids]
        return {"_type": "playlist", "channel": "Chan", "entries": entries}

    monkeypatch.setattr(YoutubeDL, "extract_info", tab)
    options = make_options(tmp_path, latest=2)
    History(options.history_path).import_ids([f"youtube {ids[0]}", f"youtube {ids[2]}"])
    found = Downloader(options, Display())._collect_jobs(["TAB"])
    assert [job.key for job in found] == [ids[1], ids[3]]


def test_refused_videos_are_looked_up_only_once(server, tmp_path, monkeypatch):
    job = Job(f"{server.base}/a.mp4", {"uploader_id": "@other"})
    monkeypatch.setattr(downloader, "expand", lambda ydl, url: [job])

    def run(*allowed):
        server.requests.clear()
        options = make_options(tmp_path, channels=Channels(list(allowed)))
        assert Downloader(options, Display()).run(["PLAYLIST"]) == 0
        return len(server.requests)

    assert run("@msrachel") > 0
    assert run("@msrachel") == 0
    assert run("@msrachel", "@other") > 0  # Allowed since then.
    assert len(videos(tmp_path)) == 1


def test_blocked_word_stops_a_video_from_an_allowed_channel(server, tmp_path, monkeypatch, capsys):
    # The local server's videos are titled after their file name.
    job = Job(f"{server.base}/Peppa-Pig.mp4", {"uploader_id": "@msrachel"})
    monkeypatch.setattr(downloader, "expand", lambda ydl, url: [job])
    options = make_options(tmp_path, channels=Channels(["@msrachel"], [], ["Peppa Pig"]))
    assert Downloader(options, Display()).run(["URL"]) == 0
    assert not videos(tmp_path)
    assert "not allowed (blocked word: Peppa Pig)" in capsys.readouterr().err


@pytest.fixture
def partial_file(server, tmp_path, monkeypatch):
    """An unfinished video whose name no longer matches its title."""
    monkeypatch.setattr(jobs, "WATCH_URL", server.base + "/{}.mp4")
    path = tmp_path / "Mix" / f"007 - 100% $HOME _ Old [{'p' * 11}].mp4.part"
    path.parent.mkdir()
    path.write_bytes(BODY[:1000])
    return path


def test_partial_files_are_finished_first(server, tmp_path, partial_file, capsys):
    urls = [f"{server.base}/a.mp4", f"{server.base}/{'p' * 11}.mp4"]
    assert download(urls, make_options(tmp_path, workers=1)) == 0
    assert partial_file.with_suffix("").read_bytes() == BODY
    assert not partial_file.exists()
    paths = [path for _, path, _ in server.requests]
    # Listing a URL also requests it, so only what came before the first one counts.
    before = server.requests[: paths.index("/a.mp4")]
    assert any(r and r.startswith("bytes=1000-") for _, _, r in before)
    assert len(videos(tmp_path)) == 2
    assert "2 downloaded, 0 skipped" in capsys.readouterr().err


def test_partial_files_need_no_urls_but_obey_the_rules(server, tmp_path, partial_file):
    options = make_options(tmp_path, channels=Channels(["@a"], [], ["old"]))
    assert download([], options) == 0
    assert not server.requests
    assert partial_file.exists()
    assert download([], make_options(tmp_path)) == 0
    assert partial_file.with_suffix("").read_bytes() == BODY


def test_block_while_finishing_partial_files_stops_the_run(
    server, tmp_path, partial_file, monkeypatch
):
    monkeypatch.setattr(jobs, "WATCH_URL", server.base + "/blocked-{}.mp4")
    assert download([f"{server.base}/a.mp4"], make_options(tmp_path)) == 1
    assert not any("/a.mp4" in path for _, path, _ in server.requests)
    assert partial_file.stat().st_size == 1000


def test_other_languages_are_refused_and_remembered(server, tmp_path, monkeypatch, capsys):
    job = Job(f"{server.base}/a.mp4", {"uploader_id": "@a", "language": "es"})
    monkeypatch.setattr(downloader, "expand", lambda ydl, url: [job])

    def run(*languages):
        server.requests.clear()
        options = make_options(tmp_path, channels=Channels(["@a"], languages=languages))
        assert Downloader(options, Display()).run(["URL"]) == 0
        return len(server.requests)

    assert run("en") > 0
    assert "not allowed (language: es)" in capsys.readouterr().err
    assert not videos(tmp_path)
    assert run("en") == 0
    run("en", "es")
    assert len(videos(tmp_path)) == 1
