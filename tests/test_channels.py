import pytest

from yt_downloader.channels import Channels, load

ID = "UC" + "a" * 22
CHANNELS = Channels(["@MsRachel", ID])


@pytest.mark.parametrize(
    ("info", "allowed"),
    [
        ({"uploader_id": "@msrachel"}, True),
        ({"channel_id": ID, "uploader_id": "@renamed"}, True),
        ({"uploader_id": "@other", "channel": "Ms Rachel"}, False),  # Names can be copied.
        ({}, False),
    ],
)
def test_allow(info, allowed):
    assert CHANNELS.allow(info) is allowed


def test_rule_out_needs_enough_details():
    handles_only = Channels(["@msrachel"])
    assert handles_only.rule_out({"uploader_id": "@other"})
    assert not handles_only.rule_out({"uploader_id": "@msrachel"})
    assert not handles_only.rule_out({"channel_id": ID})
    assert not CHANNELS.rule_out({"uploader_id": "@other"})  # Its ID might be on the list.


def test_shipped_list_is_valid():
    channels = load()
    for handle in ("@msrachel", "@SuperSimpleSongs", "@BumbleNums", "@CarlsCarWash"):
        assert channels.allow({"uploader_id": handle})


def test_urls_open_the_videos_tab():
    assert CHANNELS.urls == [
        "https://www.youtube.com/@MsRachel/videos",
        f"https://www.youtube.com/channel/{ID}/videos",
    ]
