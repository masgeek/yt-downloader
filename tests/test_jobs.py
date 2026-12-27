from yt_downloader.jobs import Job, expand, latest

VIDEO_A = "https://www.youtube.com/watch?v=aaaaaaaaaaa"
VIDEO_B = "https://www.youtube.com/watch?v=bbbbbbbbbbb"


class FakeYDL:
    def __init__(self, results):
        self.results = results

    def extract_info(self, url, **kwargs):
        return self.results[url]


def entry(url, ie_key="Youtube"):
    return {"_type": "url", "url": url, "ie_key": ie_key}


def test_video_url_needs_no_extraction():
    assert list(expand(FakeYDL({}), VIDEO_A)) == [Job(VIDEO_A)]


def test_key_ignores_url_form():
    assert Job("https://youtu.be/aaaaaaaaaaa?t=5").key == Job(VIDEO_A).key


def test_playlist_items_carry_playlist_details():
    playlist = {
        "_type": "playlist",
        "id": "PL1",
        "title": "Mix",
        "entries": [entry(VIDEO_A), None, entry(VIDEO_B)],
    }
    jobs = list(expand(FakeYDL({"list": playlist}), "list"))
    assert [(j.url, j.extra_info["playlist_index"]) for j in jobs] == [(VIDEO_A, 1), (VIDEO_B, 3)]
    assert jobs[0].extra_info["playlist_title"] == "Mix"


def test_playlist_items_carry_their_channel():
    video = {**entry(VIDEO_A), "uploader_id": "@msrachel", "channel_id": None}
    playlist = {"_type": "playlist", "title": "Mix", "entries": [video]}
    (job,) = expand(FakeYDL({"list": playlist}), "list")
    assert job.channel == {"uploader_id": "@msrachel"}
    assert job.extra_info["playlist_title"] == "Mix"


def test_nested_playlists_are_followed():
    channel = {"_type": "playlist", "title": "Chan", "entries": [entry("tab", "YoutubeTab")]}
    tab = {"_type": "playlist", "title": "Chan - Videos", "entries": [entry(VIDEO_A)]}
    (job,) = expand(FakeYDL({"channel": channel, "tab": tab}), "channel")
    assert job.url == VIDEO_A
    assert job.extra_info["playlist_title"] == "Chan - Videos"


def test_latest_takes_the_first_videos_and_stops():
    def entries():
        yield entry(VIDEO_A)
        yield None
        yield entry(VIDEO_B)
        raise AssertionError("loaded more than needed")

    tab = {"_type": "playlist", "title": "Chan - Videos", "channel": "Chan", "entries": entries()}
    jobs = list(latest(FakeYDL({"tab": tab}), "tab", 2))
    assert [job.url for job in jobs] == [VIDEO_A, VIDEO_B]
    assert jobs[0].extra_info["playlist_title"] == "Chan"
    assert "playlist_index" not in jobs[0].extra_info
