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


def test_blocked_channels_win_and_need_only_one_detail():
    channels = Channels(["@msrachel", "@Both"], ["@both", ID])
    assert not channels.allow({"uploader_id": "@Both"})
    assert not channels.allow({"uploader_id": "@msrachel", "channel_id": ID})
    assert channels.allow({"uploader_id": "@msrachel"})
    assert channels.rule_out({"channel_id": ID})
    assert channels.urls == ["https://www.youtube.com/@msrachel/videos"]


def test_shipped_block_list():
    assert load().rule_out({"uploader_id": "@tolitöne"})
    assert load().rule_out({"channel_id": "UCUlRiJpaVrIxjyV8t2JWyMg"})


@pytest.mark.parametrize(
    ("title", "blocked"),
    [
        ("Peppa Pig Full Episodes", True),
        ("Fun with PEPPA-PIG!", True),
        ("Songs #peppapig_songs", True),
        ("Five Little Piggies", False),
        ("Pepper Pigeon", False),
        (None, False),
    ],
)
def test_blocked_words_in_titles(title, blocked):
    info = {"uploader_id": "@msrachel", "title": title}
    assert load().allow(info) is not blocked
    assert load().rule_out(info) is blocked


@pytest.mark.parametrize(
    ("title", "blocked"),
    [
        ("Surprise Eggs Song", True),
        ("Spider-Man vs Hulk", True),
        ("Bath Song | CoComelon Nursery Rhymes", True),
        ("Twinkle Twinkle Peppa's Lullaby | @PeppaPigOfficial", True),
        ("Feliz Navidad Deseamos (Noodle & Amigos) | Canciones Infantiles", True),
        ("Itsy Bitsy Spider", False),
        ("Baby Shark | featuring Finny The Shark | Super Simple Songs", False),
        ("Go Away, Scary Monster!", False),
        ("Learn Colors with Crayon Surprises", False),
        ("Trick Or Treat? | Halloween Kids Song", False),
    ],
)
def test_shipped_blocked_words(title, blocked):
    assert bool(load().blocked_word({"title": title})) is blocked


@pytest.mark.parametrize(
    ("language", "wrong"),
    [("en", None), ("en-US", None), (None, None), ("es", "es"), ("es-419", "es-419")],
)
def test_only_the_shipped_language_is_allowed(language, wrong):
    assert load().wrong_language({"language": language}) == wrong
    assert load().allow({"uploader_id": "@msrachel", "language": language}) is (wrong is None)
