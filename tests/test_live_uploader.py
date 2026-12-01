import os
from pathlib import Path

from weibo_tg.live_uploader import (
    find_ffprobe,
    human_size,
    load_project_env,
    read_env_file,
    resolve_media_path,
    upload_candidates,
    write_private_env,
)


def test_human_size():
    assert human_size(1024) == "1.0 KiB"
    assert human_size(1024**3) == "1.0 GiB"


def test_find_ffprobe_accepts_configured_path(tmp_path, monkeypatch):
    path = tmp_path / "ffprobe"
    path.write_text("", encoding="utf-8")
    monkeypatch.setenv("FFPROBE_PATH", str(path))

    assert find_ffprobe() == str(path)


def test_load_project_env_uses_file_next_to_data_dir(tmp_path, monkeypatch):
    project = tmp_path / "project"
    data_dir = project / "data" / "live-replays"
    data_dir.mkdir(parents=True)
    (project / ".env").write_text(
        "TELEGRAM_PROXY=http://127.0.0.1:10808\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TELEGRAM_PROXY", raising=False)

    load_project_env(data_dir)

    assert os.environ["TELEGRAM_PROXY"] == "http://127.0.0.1:10808"


def test_private_env_round_trip_and_mode(tmp_path):
    path = tmp_path / "telegram_api.env"

    write_private_env(
        path,
        {
            "TELEGRAM_API_ID": "12345",
            "TELEGRAM_API_HASH": "a" * 32,
        },
    )

    assert read_env_file(path)["TELEGRAM_API_ID"] == "12345"
    assert path.stat().st_mode & 0o777 == 0o600


def test_upload_candidates_sorts_pending_newest_first(tmp_path):
    data_dir = tmp_path / "data" / "live-replays"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)
    older = raw_dir / "older.mp4"
    newer = raw_dir / "newer.mp4"
    completed = raw_dir / "completed.mp4"
    for path, size in ((older, 10), (newer, 20), (completed, 30)):
        path.write_bytes(b"x" * size)
    ledger = {
        "items": {
            "older": {
                "date": "2022-01-01",
                "start": "2022-01-01 10:00:00",
                "raw_path": "data/live-replays/raw/older.mp4",
                "status": "downloaded",
            },
            "newer": {
                "date": "2023-01-01",
                "start": "2023-01-01 10:00:00",
                "raw_path": "data/live-replays/raw/newer.mp4",
                "status": "downloaded",
            },
            "completed": {
                "date": "2024-01-01",
                "start": "2024-01-01 10:00:00",
                "raw_path": "data/live-replays/raw/completed.mp4",
                "status": "completed",
            },
        }
    }

    candidates = upload_candidates(data_dir, ledger)

    assert [item.key for item in candidates] == ["newer", "older"]
    assert candidates[0].size == 20


def test_resolve_media_path_falls_back_to_project_root(tmp_path, monkeypatch):
    project = tmp_path / "project"
    data_dir = project / "data" / "live-replays"
    data_dir.mkdir(parents=True)
    expected = project / "data" / "live-replays" / "raw" / "video.mp4"
    expected.parent.mkdir()
    expected.write_bytes(b"video")
    monkeypatch.chdir(tmp_path)

    actual = resolve_media_path(
        "data/live-replays/raw/video.mp4",
        data_dir,
    )

    assert actual == expected
