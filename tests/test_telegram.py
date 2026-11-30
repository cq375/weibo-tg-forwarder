from datetime import datetime

import pytest
import requests

from weibo_tg.config import TelegramConfig
from weibo_tg.models import DouyinPost, RepostContent, WeiboPost
from weibo_tg.telegram import (
    TelegramClient,
    TelegramDeliveryRetryable,
    TelegramDeliveryUnconfirmed,
    TelegramError,
)


def test_formats_repost_message():
    post = WeiboPost(
        post_id="500000000000001",
        uid="1000000001",
        author="账号名",
        text="转发说明",
        created_at=datetime(2026, 7, 14, 18, 0, 0),
        created_at_raw="",
        url="https://weibo.com/1000000001/abc",
        repost=RepostContent(author="原作者", text="原微博正文"),
    )

    text = TelegramClient._format_post(post)

    assert "微博更新：@账号名" in text
    assert "#账号名" in text.splitlines()
    assert "转发自：@原作者" in text
    assert text.endswith(post.url)


def test_custom_hashtag_is_used_for_weibo_post():
    post = WeiboPost(
        post_id="500000000000002",
        uid="1000000001",
        author="我是狗头萝莉",
        text="正文",
        created_at=None,
        created_at_raw="",
        url="https://weibo.com/1000000001/abc",
        hashtag="狗头萝莉",
    )

    assert "#狗头萝莉" in TelegramClient._format_post(post).splitlines()


def test_hashtag_falls_back_to_sanitized_author_name():
    post = DouyinPost(
        post_id="200",
        uid="account",
        sec_uid="sec",
        author="@狗狗 大罗莉",
        text="正文",
        created_at=None,
        created_at_raw="",
        url="https://www.douyin.com/video/200",
    )

    assert "#狗狗_大罗莉" in TelegramClient.format_post(post).splitlines()


def test_hashtag_sanitizer_handles_unsafe_and_empty_values():
    assert TelegramClient.format_hashtag("@狗头/萝莉 官方") == "狗头_萝莉_官方"
    assert TelegramClient.format_hashtag("", "!!!") == "未知账号"


def test_long_text_is_split_within_telegram_limit():
    chunks = TelegramClient._split_text("内容" * 5000, limit=3900)
    assert len(chunks) > 1
    assert all(len(chunk) <= 3900 for chunk in chunks)


def test_qr_code_can_only_be_sent_to_private_admin_chat(tmp_path, monkeypatch):
    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30, "123")
    )
    path = tmp_path / "qr.png"
    path.write_bytes(b"png")

    def call(method, _data=None, _files=None):
        if method == "getChat":
            return {"id": 123, "type": "private"}
        return {"message_id": 9}

    monkeypatch.setattr(client, "_call", call)

    assert client.send_qr_code(path, "扫码") == [9]

    client.config = TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    with pytest.raises(TelegramError, match="TELEGRAM_ALERT_CHAT_ID"):
        client.send_qr_code(path, "扫码")


def test_channel_mode_sends_qr_and_alert_to_forward_channel(tmp_path, monkeypatch):
    client = TelegramClient(
        TelegramConfig(
            "token",
            "@forward_channel",
            "https://api.telegram.org",
            30,
            "123",
            True,
        )
    )
    path = tmp_path / "qr.png"
    path.write_bytes(b"png")
    calls = []

    def call(method, data=None, files=None):
        calls.append((method, data, files))
        return {"message_id": len(calls)}

    monkeypatch.setattr(client, "_call", call)

    client.send_qr_code(path, "扫码")
    client.send_alert("告警")

    assert calls[0][0] == "sendPhoto"
    assert calls[0][1]["chat_id"] == "@forward_channel"
    assert calls[1][0] == "sendMessage"
    assert calls[1][1]["chat_id"] == "@forward_channel"


def test_lists_private_bot_chats(monkeypatch):
    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    monkeypatch.setattr(
        client,
        "_call",
        lambda *_args, **_kwargs: [
            {"message": {"chat": {"id": 123, "type": "private", "username": "admin"}}},
            {"message": {"chat": {"id": -100, "type": "channel"}}},
        ],
    )

    assert client.list_private_chats() == [
        {"id": 123, "type": "private", "username": "admin"}
    ]


@pytest.mark.parametrize(
    "text",
    ["/refresh", "/refresh_cookie", "/refresh-cookie", "/REFRESH_COOKIE now"],
)
def test_accepts_refresh_command_aliases(text):
    assert TelegramClient.is_refresh_command(text)


def test_accepts_command_for_this_bot_only():
    assert TelegramClient.is_refresh_command("/refresh_cookie@taopli_bot", "taopli_bot")
    assert not TelegramClient.is_refresh_command("/refresh_cookie@other_bot", "taopli_bot")
    assert not TelegramClient.is_refresh_command("/refresh_cookie@taopli_bot", "")


@pytest.mark.parametrize("text", ["refresh_cookie", "/refresh-cookie@", "/refresh-cookie-now"])
def test_rejects_invalid_refresh_commands(text):
    assert not TelegramClient.is_refresh_command(text)


def test_get_updates_passes_offset_and_allowed_updates(monkeypatch):
    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    calls = []

    def call(method, data=None, files=None):
        calls.append((method, data, files))
        return [{"update_id": 8, "message": {}}]

    monkeypatch.setattr(client, "_call", call)

    assert client.get_updates(offset=9, timeout=20, limit=200) == [
        {"update_id": 8, "message": {}}
    ]
    assert calls == [
        (
            "getUpdates",
            {
                "offset": 9,
                "limit": 100,
                "timeout": 20,
                "allowed_updates": '["message"]',
            },
            None,
        )
    ]


def test_network_errors_do_not_expose_bot_token(monkeypatch):
    token = "123456789:abcdefghijklmnopqrstuvwxyzABCDE"
    client = TelegramClient(
        TelegramConfig(token, "@channel", "https://api.telegram.org", 30)
    )
    monkeypatch.setattr("weibo_tg.telegram.time.sleep", lambda _seconds: None)

    def fail(*_args, **_kwargs):
        raise requests.ConnectionError(
            f"connection failed for https://api.telegram.org/bot{token}/sendMessage"
        )

    monkeypatch.setattr(client.session, "post", fail)

    calls = 0

    def counted_fail(*args, **kwargs):
        nonlocal calls
        calls += 1
        return fail(*args, **kwargs)

    monkeypatch.setattr(client.session, "post", counted_fail)

    with pytest.raises(TelegramDeliveryUnconfirmed) as caught:
        client.send_message("123", "test")
    assert calls == 1
    assert token not in str(caught.value)
    assert "[已隐藏]" in str(caught.value)


def test_unconfirmed_photo_delivery_is_not_retried_as_document(tmp_path, monkeypatch):
    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    path = tmp_path / "photo.jpg"
    path.write_bytes(b"image")
    calls = []

    def call(method, _data=None, _files=None):
        calls.append(method)
        raise TelegramDeliveryUnconfirmed("sendPhoto timeout")

    monkeypatch.setattr(client, "_call", call)

    from weibo_tg.models import DownloadedMedia

    with pytest.raises(TelegramDeliveryUnconfirmed):
        client._send_images([DownloadedMedia("image", path, 0, "https://example/image")])
    assert calls == ["sendPhoto"]


def test_rate_limited_photo_is_not_retried_as_document(tmp_path, monkeypatch):
    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    path = tmp_path / "photo.jpg"
    path.write_bytes(b"image")
    calls = []

    def call(method, _data=None, _files=None):
        calls.append(method)
        raise TelegramDeliveryRetryable("sendPhoto rate limited")

    monkeypatch.setattr(client, "_call", call)

    from weibo_tg.models import DownloadedMedia

    with pytest.raises(TelegramDeliveryRetryable):
        client._send_images([DownloadedMedia("image", path, 0, "https://example/image")])
    assert calls == ["sendPhoto"]


def test_non_object_delivery_response_is_unconfirmed(tmp_path, monkeypatch):
    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    path = tmp_path / "photo.jpg"
    path.write_bytes(b"image")

    class Response:
        status_code = 200
        text = "[]"

        @staticmethod
        def json():
            return []

    monkeypatch.setattr(client.session, "post", lambda *_args, **_kwargs: Response())

    with pytest.raises(TelegramDeliveryUnconfirmed):
        client.send_message("123", "test")


def test_media_uploads_use_extended_request_timeout(monkeypatch):
    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    timeouts = []

    class Response:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {"ok": True, "result": {"message_id": 1}}

    def post(_url, **_kwargs):
        timeouts.append(_kwargs["timeout"])
        return Response()

    monkeypatch.setattr(client.session, "post", post)

    client._call("sendMessage", {"chat_id": "@channel", "text": "text"})
    client._call("sendVideo", {"chat_id": "@channel"}, {})

    assert timeouts == [30, 300]


def test_explicit_server_error_is_unconfirmed_without_retry(monkeypatch):
    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    monkeypatch.setattr("weibo_tg.telegram.time.sleep", lambda _seconds: None)
    calls = 0

    class Response:
        status_code = 500
        text = "Internal Server Error"

        @staticmethod
        def json():
            return {"ok": False, "description": "Internal Server Error"}

    def post(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return Response()

    monkeypatch.setattr(client.session, "post", post)

    with pytest.raises(TelegramDeliveryUnconfirmed):
        client._call("sendVideo", {"chat_id": "@channel"})

    assert calls == 1


def test_douyin_live_album_groups_stills_before_motion(tmp_path, monkeypatch):
    from weibo_tg.models import DownloadedMedia, DouyinPost

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    post = DouyinPost(
        post_id="200",
        uid="account",
        sec_uid="sec",
        author="作者",
        text="Live 图集",
        created_at=None,
        created_at_raw="",
        url="https://www.douyin.com/video/200",
    )
    media = [
        DownloadedMedia("image", tmp_path / "01.jpg", 0, "https://example/1"),
        DownloadedMedia(
            "live_photo_video", tmp_path / "01-live.mp4", 1, "https://example/1v"
        ),
        DownloadedMedia("image", tmp_path / "02.jpg", 2, "https://example/2"),
        DownloadedMedia(
            "live_photo_video", tmp_path / "02-live.mp4", 3, "https://example/2v"
        ),
    ]
    for item in media:
        item.path.write_bytes(b"x")
    calls = []

    def call(method, data=None, files=None):
        calls.append((method, data, files))
        return {"message_id": len(calls)}

    monkeypatch.setattr(client, "_call", call)

    import json
    assert client.send_post(post, media) == [1, 2]
    assert calls[0][0] == "sendMediaGroup"
    assert calls[1][0] == "sendMessage"
    media_payload = json.loads(calls[0][1]["media"])
    assert len(media_payload) == 2
    assert media_payload[0]["type"] == "video"
    assert media_payload[1]["type"] == "video"
    assert "thumb0" in calls[0][2] and "vid0" in calls[0][2]
    assert "thumb1" in calls[0][2] and "vid1" in calls[0][2]


def test_weibo_live_media_keeps_original_still_then_motion_order(
    tmp_path, monkeypatch
):
    from weibo_tg.models import DownloadedMedia, WeiboPost

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    post = WeiboPost(
        post_id="500",
        uid="account",
        author="作者",
        text="微博 Live",
        created_at=None,
        created_at_raw="",
        url="https://weibo.com/account/500",
    )
    media = [
        DownloadedMedia("image", tmp_path / "still.jpg", 0, "https://example/s"),
        DownloadedMedia(
            "live_photo_video", tmp_path / "live.mov", 1, "https://example/m"
        ),
        DownloadedMedia("image", tmp_path / "normal.jpg", 2, "https://example/n"),
    ]
    for item in media:
        item.path.write_bytes(b"x")
    calls = []

    def call(method, data=None, files=None):
        calls.append((method, data, files))
        return {"message_id": len(calls)}

    monkeypatch.setattr(client, "_call", call)

    import json
    assert client.send_post(post, media) == [1, 2]
    assert calls[0][0] == "sendMediaGroup"
    assert calls[1][0] == "sendMessage"
    media_payload = json.loads(calls[0][1]["media"])
    assert len(media_payload) == 2
    assert media_payload[0]["type"] == "video"
    assert media_payload[1]["type"] == "photo"
    assert "thumb0" in calls[0][2] and "vid0" in calls[0][2]
    assert "pic1" in calls[0][2]


def test_single_live_photo_uses_send_video(tmp_path, monkeypatch):
    from weibo_tg.models import DownloadedMedia, WeiboPost

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    post = WeiboPost(
        post_id="600",
        uid="account",
        author="作者",
        text="单张 Live",
        created_at=None,
        created_at_raw="",
        url="https://weibo.com/account/600",
    )
    media = [
        DownloadedMedia("image", tmp_path / "still.jpg", 0, "https://example/s"),
        DownloadedMedia(
            "live_photo_video", tmp_path / "live.mov", 1, "https://example/m"
        ),
    ]
    for item in media:
        item.path.write_bytes(b"x")
    calls = []

    monkeypatch.setattr(
        "weibo_tg.telegram.get_video_metadata",
        lambda _path: {"width": 1920, "height": 1440, "duration": 2},
    )
    monkeypatch.setattr(
        "weibo_tg.telegram.get_image_dimensions",
        lambda _path: (1920, 2560),
    )

    def call(method, data=None, files=None):
        calls.append((method, data, files))
        return {"message_id": len(calls)}

    monkeypatch.setattr(client, "_call", call)

    assert client.send_post(post, media) == [1, 2]
    assert calls[0][0] == "sendVideo"
    assert calls[1][0] == "sendMessage"
    assert "video" in calls[0][2] and "thumbnail" in calls[0][2]
    assert calls[0][1]["width"] == "1920"
    assert calls[0][1]["height"] == "2560"


def test_live_album_fallback_when_live_group_rejected(tmp_path, monkeypatch):
    from weibo_tg.models import DownloadedMedia, WeiboPost

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    post = WeiboPost(
        post_id="700",
        uid="account",
        author="作者",
        text="实况降级",
        created_at=None,
        created_at_raw="",
        url="https://weibo.com/account/700",
    )
    media = [
        DownloadedMedia("image", tmp_path / "still.jpg", 0, "https://example/s"),
        DownloadedMedia(
            "live_photo_video", tmp_path / "live.mov", 1, "https://example/m"
        ),
        DownloadedMedia("image", tmp_path / "normal.jpg", 2, "https://example/n"),
    ]
    for item in media:
        item.path.write_bytes(b"x")
    calls = []

    def call(method, data=None, files=None):
        calls.append(method)
        if method == "sendMediaGroup" and len(calls) == 1:
            raise TelegramError("live photo not supported")
        return {"message_id": len(calls)}

    monkeypatch.setattr(client, "_call", call)

    msg_ids = client.send_post(post, media)
    assert calls == ["sendMediaGroup", "sendMediaGroup", "sendVideo", "sendMessage"]
    assert msg_ids == [2, 3, 4]


def test_send_video_includes_dimensions_when_available(tmp_path, monkeypatch):
    from weibo_tg.models import DownloadedMedia
    from weibo_tg.telegram import TelegramClient

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    video_path = tmp_path / "vid.mp4"
    video_path.write_bytes(b"dummy")

    # mock get_video_metadata
    monkeypatch.setattr(
        "weibo_tg.telegram.get_video_metadata",
        lambda _path: {"width": 1080, "height": 1920, "duration": 15},
    )

    calls = []
    def call(method, data=None, files=None):
        calls.append((method, data, files))
        return {"message_id": 1}

    monkeypatch.setattr(client, "_call", call)

    res = client._send_video(DownloadedMedia("video", video_path, 0, "url"))
    assert res == [1]
    assert calls[0][0] == "sendVideo"
    assert calls[0][1]["width"] == "1080"
    assert calls[0][1]["height"] == "1920"
    assert calls[0][1]["duration"] == "15"


def test_douyin_video_prefers_remote_source_url(tmp_path, monkeypatch):
    from weibo_tg.models import DownloadedMedia

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    video_path = tmp_path / "video.mp4"
    video_path.write_bytes(b"dummy")
    calls = []

    monkeypatch.setattr(
        "weibo_tg.telegram.get_video_metadata",
        lambda _path: {"width": 720, "height": 1280, "duration": 9},
    )

    def call(method, data=None, files=None):
        calls.append((method, data, files))
        return {"message_id": 3}

    monkeypatch.setattr(client, "_call", call)

    ids = client._send_video(
        DownloadedMedia(
            "video",
            video_path,
            0,
            "https://v3-web.douyinvod.com/video.mp4",
        )
    )

    assert ids == [3]
    assert len(calls) == 1
    assert calls[0][0] == "sendVideo"
    assert calls[0][1]["video"] == "https://v3-web.douyinvod.com/video.mp4"
    assert calls[0][1]["width"] == "720"
    assert calls[0][1]["height"] == "1280"
    assert calls[0][2] is None


def test_douyin_remote_rejection_falls_back_to_one_local_upload(
    tmp_path, monkeypatch
):
    from weibo_tg.models import DownloadedMedia

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    video_path = tmp_path / "video.mp4"
    video_path.write_bytes(b"dummy")
    calls = []

    def call(method, data=None, files=None):
        calls.append((method, data, files))
        if files is None:
            raise TelegramError("sendVideo HTTP 400: URL rejected")
        return {"message_id": 4}

    monkeypatch.setattr(client, "_call", call)

    ids = client._send_video(
        DownloadedMedia(
            "video",
            video_path,
            0,
            "https://v3-web.douyinvod.com/video.mp4",
        )
    )

    assert ids == [4]
    assert len(calls) == 2
    assert calls[0][2] is None
    assert calls[1][2] is not None


def test_unconfirmed_video_delivery_is_not_retried_by_url(tmp_path, monkeypatch):
    from weibo_tg.models import DownloadedMedia

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    video_path = tmp_path / "video.mp4"
    video_path.write_bytes(b"dummy")
    calls = []

    def call(method, data=None, files=None):
        calls.append((method, data, files))
        raise TelegramDeliveryUnconfirmed("sendVideo timeout")

    monkeypatch.setattr(client, "_call", call)

    with pytest.raises(TelegramDeliveryUnconfirmed):
        client._send_video(
            DownloadedMedia("video", video_path, 0, "https://example/video.mp4")
        )

    assert len(calls) == 1


def test_send_visual_group_uses_still_dimensions_for_live_video(
    tmp_path, monkeypatch
):
    from weibo_tg.models import DownloadedMedia
    from weibo_tg.telegram import TelegramClient, PairedMedia
    import json

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    photo_path = tmp_path / "photo.jpg"
    photo_path.write_bytes(b"dummy")
    video_path = tmp_path / "vid.mov"
    video_path.write_bytes(b"dummy")

    monkeypatch.setattr(
        "weibo_tg.telegram.get_video_metadata",
        lambda _path: {"width": 1920, "height": 1440, "duration": 2},
    )
    monkeypatch.setattr(
        "weibo_tg.telegram.get_image_dimensions",
        lambda _path: (1920, 2560),
    )

    calls = []
    def call(method, data=None, files=None):
        calls.append((method, data, files))
        return [{"message_id": 1}, {"message_id": 2}]

    monkeypatch.setattr(client, "_call", call)

    group = [
        PairedMedia("live_photo", photo=DownloadedMedia("image", photo_path, 0, "u1"), video=DownloadedMedia("live_photo_video", video_path, 1, "u2")),
        PairedMedia("image", photo=DownloadedMedia("image", photo_path, 2, "u3")),
    ]
    res = client._send_visual_group(group)
    assert res == [1, 2]
    payload = json.loads(calls[0][1]["media"])
    assert payload[0]["type"] == "video"
    assert payload[0]["width"] == 1920
    assert payload[0]["height"] == 2560
    assert payload[0]["duration"] == 2


def test_unconfirmed_live_album_is_not_retried_or_switched_to_urls(
    tmp_path, monkeypatch
):
    from weibo_tg.models import DownloadedMedia
    from weibo_tg.telegram import TelegramClient, PairedMedia
    import json

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    photo_path = tmp_path / "photo.jpg"
    video_path = tmp_path / "video.mov"
    photo_path.write_bytes(b"photo")
    video_path.write_bytes(b"video")

    monkeypatch.setattr(
        "weibo_tg.telegram.get_video_metadata",
        lambda _path: {"width": 1920, "height": 1440, "duration": 2},
    )
    monkeypatch.setattr(
        "weibo_tg.telegram.get_image_dimensions",
        lambda _path: (1920, 2560),
    )

    calls = []

    def call(method, data=None, files=None):
        calls.append((method, data, files))
        raise TelegramDeliveryUnconfirmed("sendMediaGroup HTTP 500")

    monkeypatch.setattr(client, "_call", call)

    group = [
        PairedMedia(
            "live_photo",
            photo=DownloadedMedia(
                "image", photo_path, 0, "https://example/photo.jpg"
            ),
            video=DownloadedMedia(
                "live_photo_video", video_path, 1, "https://example/live.mov"
            ),
        ),
        PairedMedia(
            "image",
            photo=DownloadedMedia(
                "image", photo_path, 2, "https://example/photo-2.jpg"
            ),
        ),
    ]

    with pytest.raises(TelegramDeliveryUnconfirmed):
        client._send_visual_group(group)

    assert len(calls) == 1
    assert calls[0][0] == "sendMediaGroup"
    assert calls[0][2] is not None


def test_media_is_sent_before_text_when_text_times_out(tmp_path, monkeypatch):
    from weibo_tg.models import DownloadedMedia, DouyinPost

    client = TelegramClient(
        TelegramConfig("token", "@channel", "https://api.telegram.org", 30)
    )
    post = DouyinPost(
        post_id="7710261642327954426",
        uid="account",
        sec_uid="sec",
        author="作者",
        text="视频测试",
        created_at=None,
        created_at_raw="",
        url="https://www.douyin.com/video/7710261642327954426",
    )
    video_path = tmp_path / "video.mp4"
    video_path.write_bytes(b"dummy")
    media = [DownloadedMedia("video", video_path, 0, "https://example/video")]
    calls = []

    def call(method, data=None, files=None):
        calls.append(method)
        if method == "sendMessage":
            raise TelegramDeliveryUnconfirmed("sendMessage timeout")
        return {"message_id": 1}

    monkeypatch.setattr(client, "_call", call)

    with pytest.raises(TelegramDeliveryUnconfirmed):
        client.send_post(post, media)

    assert calls == ["sendVideo", "sendMessage"]
