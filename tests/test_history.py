from concurrent.futures import ThreadPoolExecutor

from yt_downloader.history import History


def test_parallel_writes_are_all_kept(tmp_path):
    history = History(tmp_path / "new" / "history.db")
    ids = {f"youtube {n}" for n in range(40)}
    with ThreadPoolExecutor(8) as executor:
        list(executor.map(lambda i: history.add(i, title="t", url="u", path="p"), ids))
    assert History(tmp_path / "new" / "history.db").video_ids() == ids
