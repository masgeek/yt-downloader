import shutil

import pytest

from yt_downloader import copying
from yt_downloader.channels import Channels
from yt_downloader.copying import copy_new
from yt_downloader.history import History

RULES = Channels(["@a"], [], ["Peppa"])
VIDEO = f"Chan/A [{'a' * 11}].mkv"


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / "downloads"
    (folder / "Chan").mkdir(parents=True)
    for name in (
        VIDEO,
        f"B [{'b' * 11}].mp4",
        f"C [{'c' * 11}].f399.mp4",
        f"D [{'d' * 11}].temp.mkv",
        f"E [{'e' * 11}].mp4.part",
        f"Peppa's Song [{'f' * 11}].mkv",
        ".ytd.lock",
    ):
        (folder / name).write_bytes(name.encode())
    return folder


@pytest.fixture
def history(tmp_path):
    return History(tmp_path / "history.db")


def files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_copies_finished_videos_once_even_after_they_are_deleted(source, history, tmp_path):
    device = tmp_path / "device"
    assert copy_new(source, device, history, RULES) == 0
    assert files(device) == [f"B [{'b' * 11}].mp4", VIDEO]
    assert (device / VIDEO).read_bytes() == VIDEO.encode()

    shutil.rmtree(device)
    (source / f"New [{'n' * 11}].mkv").write_bytes(b"new")
    assert copy_new(source, device, history, RULES) == 0
    assert files(device) == [f"New [{'n' * 11}].mkv"]
    assert copy_new(source, device, history, RULES, force=True) == 0
    assert len(files(device)) == 3


def test_each_device_is_tracked_separately(source, history, tmp_path):
    history.add_copied("another device", f"youtube {'a' * 11}", "x")
    assert copy_new(source, tmp_path / "device", history, RULES) == 0
    assert (tmp_path / "device" / VIDEO).exists()


def test_failed_copy_leaves_nothing_and_is_retried(source, history, tmp_path, monkeypatch):
    device = tmp_path / "device"

    def fail(reader, writer, *args):
        writer.write(b"half")
        raise OSError("unplugged")

    with monkeypatch.context() as patch:
        patch.setattr(copying.shutil, "copyfileobj", fail)
        assert copy_new(source, device, history, RULES) == 1
    assert files(device) == []
    assert copy_new(source, device, history, RULES) == 0
    assert len(files(device)) == 2


def test_full_device_is_reported(source, history, tmp_path, monkeypatch, caplog):
    usage = shutil.disk_usage(tmp_path)._replace(free=1)
    monkeypatch.setattr(copying.shutil, "disk_usage", lambda path: usage)
    assert copy_new(source, tmp_path / "device", history, RULES) == 1
    assert files(tmp_path / "device") == []


def test_missing_device_is_an_error(source, history, tmp_path):
    (tmp_path / "file").touch()
    assert copy_new(source, tmp_path / "file" / "folder", history, RULES) == 1
