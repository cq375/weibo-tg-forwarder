from __future__ import annotations

import argparse
import asyncio
import getpass
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv

MAX_USER_FILE_BYTES = 4 * 1024**3
STANDARD_USER_FILE_BYTES = 2 * 1024**3
API_HASH_PATTERN = re.compile(r"^[0-9a-fA-F]{32}$")


class LiveUploaderError(RuntimeError):
    pass


@dataclass(frozen=True)
class UploadCandidate:
    key: str
    date: str
    start: str
    path: Path
    size: int
    status: str


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def human_size(value: int) -> str:
    size = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} B"


def default_data_dir() -> Path:
    configured = os.getenv("WEIBO_LIVE_DATA_DIR", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return (Path.cwd() / "data" / "live-replays").resolve()


def resolve_data_dir(value: str | Path | None) -> Path:
    root = Path(value).expanduser().resolve() if value else default_data_dir()
    if not root.exists():
        raise LiveUploaderError(f"直播回放目录不存在：{root}")
    return root


def api_env_path(data_dir: Path) -> Path:
    return data_dir / "telegram_api.env"


def session_path(data_dir: Path) -> Path:
    return data_dir / "telegram_user"


def session_file_exists(data_dir: Path) -> bool:
    base = session_path(data_dir)
    return base.with_suffix(".session").exists() or base.exists()


def load_ledger(data_dir: Path) -> dict[str, Any]:
    path = data_dir / "ledger.json"
    if not path.exists():
        raise LiveUploaderError(f"缺少上传记录：{path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LiveUploaderError(f"无法读取上传记录：{path}") from exc
    if not isinstance(value, dict) or not isinstance(value.get("items"), dict):
        raise LiveUploaderError(f"上传记录格式不正确：{path}")
    return value


def save_ledger(data_dir: Path, ledger: dict[str, Any]) -> None:
    path = data_dir / "ledger.json"
    ledger["updated_at"] = utc_now()
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def write_private_env(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "".join(f"{key}={value}\n" for key, value in values.items())
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(path, 0o600)


def load_api_credentials(data_dir: Path) -> tuple[int, str]:
    path = api_env_path(data_dir)
    values = read_env_file(path)
    api_id_text = values.get("TELEGRAM_API_ID", "").strip()
    api_hash = values.get("TELEGRAM_API_HASH", "").strip()
    if not api_id_text or not api_hash:
        raise LiveUploaderError(
            f"Telegram API 配置不完整。先运行 configure，文件位置：{path}"
        )
    if not api_id_text.isdigit():
        raise LiveUploaderError("TELEGRAM_API_ID 必须是数字")
    if not API_HASH_PATTERN.fullmatch(api_hash):
        raise LiveUploaderError("TELEGRAM_API_HASH 格式不正确")
    return int(api_id_text), api_hash


def target_channel(data_dir: Path) -> str:
    load_project_env(data_dir)
    value = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()
    if not value:
        raise LiveUploaderError("缺少 TELEGRAM_CHANNEL_ID，无法确定上传频道")
    return value


def load_project_env(data_dir: Path) -> None:
    project_root = data_dir.parent.parent
    load_dotenv(project_root / ".env")
    load_dotenv(Path.cwd() / ".env")


def resolve_media_path(raw_value: str, data_dir: Path) -> Path:
    path = Path(raw_value)
    if path.is_absolute():
        return path
    project_root = data_dir.parent.parent
    return (project_root / path).resolve()


def upload_candidates(
    data_dir: Path,
    ledger: dict[str, Any],
    include_completed: bool = False,
) -> list[UploadCandidate]:
    result: list[UploadCandidate] = []
    for key, entry in ledger["items"].items():
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status", ""))
        if not include_completed and status == "completed":
            continue
        raw_value = str(entry.get("raw_path", "")).strip()
        if not raw_value:
            continue
        path = resolve_media_path(raw_value, data_dir)
        size = path.stat().st_size if path.exists() and path.is_file() else 0
        result.append(
            UploadCandidate(
                key=str(key),
                date=str(entry.get("date", "")),
                start=str(entry.get("start", "")),
                path=path,
                size=size,
                status=status,
            )
        )
    return sorted(result, key=lambda item: item.start, reverse=True)


def print_candidates(candidates: list[UploadCandidate], limit: int = 0) -> None:
    shown = candidates[:limit] if limit else candidates
    print(f"{'日期':<20} {'状态':<18} {'大小':>10}  文件", flush=True)
    for item in shown:
        size = human_size(item.size) if item.size else "文件不存在"
        print(
            f"{item.date:<20} {item.status:<18} {size:>10}  {item.path}",
            flush=True,
        )
    if limit and len(candidates) > limit:
        print(f"另有 {len(candidates) - limit} 条未显示。", flush=True)


def dependencies_ready() -> list[str]:
    missing: list[str] = []
    for module, package, extra in (
        ("telethon", "Telethon", "mtproto"),
        ("qrcode", "qrcode", "mtproto"),
        ("dotenv", "python-dotenv", ""),
    ):
        try:
            __import__(module)
        except ImportError:
            suffix = f"[{extra}]" if extra else ""
            missing.append(f"缺少 {package}，运行：pip install -e '.{suffix}'")
    return missing


def find_ffprobe() -> str | None:
    configured = os.getenv("FFPROBE_PATH", "").strip()
    if configured:
        path = Path(configured).expanduser()
        return str(path) if path.is_file() else None
    found = shutil.which("ffprobe")
    if found:
        return found
    for path in (
        Path.home() / "bin" / "ffprobe",
        Path("/opt/homebrew/bin/ffprobe"),
        Path("/usr/local/bin/ffprobe"),
    ):
        if path.is_file():
            return str(path)
    return None


def probe_video(path: Path) -> tuple[int, int, int]:
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise LiveUploaderError("找不到 ffprobe，请先安装 ffmpeg")
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        message = detail[-1] if detail else "ffprobe 读取失败"
        raise LiveUploaderError(f"视频文件无法读取：{path.name}: {message}")
    payload = json.loads(result.stdout or "{}")
    streams = payload.get("streams") or [{}]
    width = int(streams[0].get("width") or 0)
    height = int(streams[0].get("height") or 0)
    duration = int(float((payload.get("format") or {}).get("duration") or 0))
    if not width or not height or not duration:
        raise LiveUploaderError(f"视频缺少尺寸或时长信息：{path.name}")
    return width, height, duration


def proxy_from_environment() -> dict[str, Any] | None:
    value = os.getenv("TELEGRAM_PROXY", "").strip()
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "socks4", "socks5"} or not parsed.hostname:
        raise LiveUploaderError(
            "TELEGRAM_PROXY 格式应为 http://127.0.0.1:10808 或 socks5://..."
        )
    port = parsed.port or (443 if parsed.scheme == "http" else 1080)
    return {
        "proxy_type": parsed.scheme,
        "addr": parsed.hostname,
        "port": port,
        "username": parsed.username,
        "password": parsed.password,
        "rdns": True,
    }


async def create_user_client(data_dir: Path) -> Any:
    missing = dependencies_ready()
    if missing:
        raise LiveUploaderError("\n".join(missing))
    from telethon import TelegramClient

    api_id, api_hash = load_api_credentials(data_dir)
    client = TelegramClient(
        str(session_path(data_dir)),
        api_id,
        api_hash,
        proxy=proxy_from_environment(),
        connection_retries=3,
        request_retries=3,
        timeout=20,
    )
    await client.connect()
    if not await client.is_user_authorized():
        await client.disconnect()
        raise LiveUploaderError("Telegram 用户账号尚未登录，先运行 login")
    return client


async def configure_api(data_dir: Path, force: bool = False) -> None:
    path = api_env_path(data_dir)
    if path.exists() and not force:
        values = read_env_file(path)
        if values.get("TELEGRAM_API_ID") and values.get("TELEGRAM_API_HASH"):
            print(f"Telegram API 配置已存在：{path}")
            return

    print("请先在浏览器打开 https://my.telegram.org")
    print("进入 API development tools，创建应用后会得到 API ID 和 API Hash。")
    print("API Hash 输入时不会显示，也不会保存两步验证密码。")
    api_id_text = input("API ID：").strip()
    if not api_id_text.isdigit():
        raise LiveUploaderError("API ID 必须是纯数字")
    api_hash = getpass.getpass("API Hash（输入时不显示）：").strip()
    if not API_HASH_PATTERN.fullmatch(api_hash):
        raise LiveUploaderError("API Hash 应为 32 位字母和数字")
    write_private_env(
        path,
        {
            "TELEGRAM_API_ID": api_id_text,
            "TELEGRAM_API_HASH": api_hash,
        },
    )
    print(f"Telegram API 配置已保存，权限 600：{path}")


def open_qr_image(path: Path, enabled: bool) -> None:
    if not enabled or sys.platform != "darwin":
        return
    try:
        subprocess.Popen(
            ["open", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


async def login_user(data_dir: Path, open_qr: bool = True) -> None:
    missing = dependencies_ready()
    if missing:
        raise LiveUploaderError("\n".join(missing))
    from telethon import TelegramClient
    from telethon.errors import SessionPasswordNeededError

    api_id, api_hash = load_api_credentials(data_dir)
    client = TelegramClient(
        str(session_path(data_dir)),
        api_id,
        api_hash,
        proxy=proxy_from_environment(),
        connection_retries=3,
        request_retries=3,
        timeout=20,
    )
    await client.connect()
    try:
        if await client.is_user_authorized():
            me = await client.get_me()
            print(f"Telegram 用户账号已登录：id={me.id} username={me.username or ''}")
            return

        qr_path = data_dir / "telegram_login_qr.png"
        for attempt in range(1, 6):
            qr = await client.qr_login()
            qrcode = __import__("qrcode")
            qrcode.make(qr.url).save(qr_path)
            print(
                f"登录二维码已生成（第 {attempt}/5 次）：{qr_path}",
                flush=True,
            )
            open_qr_image(qr_path, open_qr)
            expires_seconds = max(
                5,
                int(
                    (
                        qr.expires - datetime.now(timezone.utc)
                    ).total_seconds()
                ),
            )
            try:
                await qr.wait(timeout=expires_seconds)
                break
            except SessionPasswordNeededError:
                if not sys.stdin.isatty():
                    raise LiveUploaderError(
                        "该账号开启了两步验证，请在 Mac 终端中运行 login 并输入密码"
                    )
                print("该账号开启了两步验证。只尝试一次，输入不会显示。")
                password = getpass.getpass("两步验证密码：")
                if not password:
                    raise LiveUploaderError("未输入两步验证密码")
                await client.sign_in(password=password)
                break
            except (TimeoutError, asyncio.TimeoutError):
                print("二维码已过期，正在生成下一张。", flush=True)
                continue
        else:
            raise LiveUploaderError("二维码连续过期，请重新运行 login")

        me = await client.get_me()
        premium = bool(getattr(me, "premium", False))
        limit = MAX_USER_FILE_BYTES if premium else STANDARD_USER_FILE_BYTES
        print(
            f"登录成功：id={me.id} username={me.username or ''} "
            f"Premium={premium} 单文件上限={human_size(limit)}",
            flush=True,
        )
    finally:
        await client.disconnect()


async def resolve_target(client: Any, target: str) -> Any:
    value: int | str = int(target) if target.lstrip("-").isdigit() else target
    try:
        return await client.get_input_entity(value)
    except Exception:
        await client.get_dialogs()
        return await client.get_input_entity(value)


async def upload_one(
    client: Any,
    target: Any,
    candidate: UploadCandidate,
    ledger: dict[str, Any],
    data_dir: Path,
    max_size: int,
    delete_after_upload: bool,
) -> bool:
    from telethon.tl.types import DocumentAttributeVideo

    entry = ledger["items"][candidate.key]
    if not candidate.path.exists():
        entry["status"] = "failed"
        entry["last_error"] = f"raw file missing: {candidate.path}"
        entry["last_error_at"] = utc_now()
        save_ledger(data_dir, ledger)
        print(f"跳过：文件不存在 {candidate.date} {candidate.path}", flush=True)
        return False
    if candidate.size > max_size:
        entry["status"] = "upload_too_large"
        entry["upload_error"] = (
            f"file size {candidate.size} exceeds account limit {max_size}"
        )
        save_ledger(data_dir, ledger)
        print(
            f"跳过：{candidate.date} 大小为 {human_size(candidate.size)}，"
            f"超过当前账号 {human_size(max_size)} 上限",
            flush=True,
        )
        return False

    width, height, duration = probe_video(candidate.path)
    entry["status"] = "uploading"
    entry["upload_mode"] = "user"
    entry["upload_started_at"] = utc_now()
    entry.pop("upload_error", None)
    save_ledger(data_dir, ledger)

    started = time.monotonic()
    last_percent = -1

    def progress(sent: int, total: int) -> None:
        nonlocal last_percent
        if not total:
            return
        percent = sent * 100 // total
        if percent < last_percent + 5 and sent != total:
            return
        last_percent = percent
        elapsed = max(0.001, time.monotonic() - started)
        speed = sent / 1024**2 / elapsed
        print(
            f"上传进度 {candidate.date} {percent}% "
            f"{human_size(sent)}/{human_size(total)} {speed:.2f} MiB/s",
            flush=True,
        )

    caption = f"狗头萝莉直播回放\n{candidate.start}"
    message = await client.send_file(
        target,
        str(candidate.path),
        caption=caption,
        supports_streaming=True,
        force_document=False,
        attributes=[
            DocumentAttributeVideo(
                duration=max(1, duration),
                w=max(1, width),
                h=max(1, height),
                supports_streaming=True,
            )
        ],
        progress_callback=progress,
    )
    entry["telegram_message_id"] = int(message.id)
    entry["uploaded_at"] = utc_now()
    entry["status"] = "completed"
    entry["upload_seconds"] = round(time.monotonic() - started, 2)
    save_ledger(data_dir, ledger)
    print(f"上传成功：{candidate.date} Telegram 消息 ID={message.id}", flush=True)

    if delete_after_upload:
        candidate.path.unlink(missing_ok=True)
        entry["server_raw_deleted"] = True
        entry["server_raw_deleted_at"] = utc_now()
        save_ledger(data_dir, ledger)
        print(f"已删除本地原片：{candidate.path}", flush=True)
    else:
        print(f"原片已保留：{candidate.path}", flush=True)
    return True


async def upload_pending(
    data_dir: Path,
    limit: int,
    entry_date: str,
    delete_after_upload: bool,
) -> None:
    ledger = load_ledger(data_dir)
    candidates = upload_candidates(data_dir, ledger)
    if entry_date:
        candidates = [
            item
            for item in candidates
            if item.date == entry_date or item.date.startswith(entry_date)
        ]
    candidates = [item for item in candidates if item.size > 0]
    if not candidates:
        print("没有待上传的直播回放。", flush=True)
        return

    client = await create_user_client(data_dir)
    uploaded = 0
    attempted = 0
    try:
        me = await client.get_me()
        premium = bool(getattr(me, "premium", False))
        max_size = MAX_USER_FILE_BYTES if premium else STANDARD_USER_FILE_BYTES
        target = await resolve_target(client, target_channel(data_dir))
        print(
            f"准备上传：用户={me.username or me.id} "
            f"Premium={premium} 单文件上限={human_size(max_size)}",
            flush=True,
        )
        for candidate in candidates:
            if limit and attempted >= limit:
                break
            attempted += 1
            try:
                success = await upload_one(
                    client,
                    target,
                    candidate,
                    ledger,
                    data_dir,
                    max_size,
                    delete_after_upload,
                )
            except Exception as exc:
                entry = ledger["items"][candidate.key]
                entry["status"] = "upload_failed"
                entry["upload_error"] = str(exc)
                entry["upload_failed_at"] = utc_now()
                save_ledger(data_dir, ledger)
                print(f"上传失败：{candidate.date}: {exc}", file=sys.stderr, flush=True)
                continue
            if success:
                uploaded += 1
    finally:
        await client.disconnect()
    print(f"本次完成：{uploaded} 条。", flush=True)


def dependency_versions() -> list[str]:
    lines: list[str] = []
    for package in ("Telethon", "qrcode", "Pillow", "python-dotenv"):
        try:
            lines.append(f"{package} {importlib.metadata.version(package)}")
        except importlib.metadata.PackageNotFoundError:
            lines.append(f"{package} 未安装")
    return lines


async def run_doctor(data_dir: Path) -> None:
    print(f"直播回放目录：{data_dir}")
    print("依赖：" + "；".join(dependency_versions()))
    missing = dependencies_ready()
    if missing:
        for item in missing:
            print(f"依赖异常：{item}")
    else:
        print("依赖检查：正常")

    credentials_ok = False
    try:
        load_api_credentials(data_dir)
        credentials_ok = True
        print(f"Telegram API：已配置（{api_env_path(data_dir)}）")
    except LiveUploaderError as exc:
        print(f"Telegram API：{exc}")

    print(
        "Telegram 用户登录态："
        + ("已保存" if session_file_exists(data_dir) else "未登录")
    )
    try:
        print(f"目标频道配置：{target_channel(data_dir)}")
    except LiveUploaderError as exc:
        print(f"目标频道配置：{exc}")

    ffprobe = find_ffprobe()
    print(f"ffprobe：{ffprobe or '未找到'}")
    usage = shutil.disk_usage(data_dir)
    print(
        f"磁盘：剩余 {human_size(usage.free)}，"
        f"总容量 {human_size(usage.total)}"
    )

    try:
        ledger = load_ledger(data_dir)
        completed = sum(
            1
            for entry in ledger["items"].values()
            if isinstance(entry, dict) and entry.get("status") == "completed"
        )
        pending = upload_candidates(data_dir, ledger)
        pending_bytes = sum(item.size for item in pending if item.size)
        print(
            f"上传记录：共 {len(ledger['items'])} 条，"
            f"已完成 {completed} 条，待上传 {len(pending)} 条"
        )
        print(f"待上传原片：{human_size(pending_bytes)}")
    except LiveUploaderError as exc:
        print(f"上传记录：{exc}")

    if credentials_ok and session_file_exists(data_dir):
        try:
            client = await create_user_client(data_dir)
            try:
                me = await client.get_me()
                premium = bool(getattr(me, "premium", False))
                limit = MAX_USER_FILE_BYTES if premium else STANDARD_USER_FILE_BYTES
                print(
                    f"Telegram 用户：id={me.id} "
                    f"username={me.username or ''} Premium={premium}"
                )
                print(f"账号单文件上限：{human_size(limit)}")
                await resolve_target(client, target_channel(data_dir))
                print("目标频道访问：正常")
            finally:
                await client.disconnect()
        except Exception as exc:
            print(f"Telegram 在线检查：失败：{exc}")


async def async_main(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.data_dir)
    load_project_env(data_dir)
    if args.command == "configure":
        await configure_api(data_dir, force=args.force)
    elif args.command == "login":
        await login_user(data_dir, open_qr=not args.no_open)
    elif args.command == "doctor":
        await run_doctor(data_dir)
    elif args.command == "list":
        ledger = load_ledger(data_dir)
        candidates = upload_candidates(
            data_dir,
            ledger,
            include_completed=args.all,
        )
        print_candidates(candidates, limit=args.limit)
    elif args.command == "upload":
        await upload_pending(
            data_dir,
            limit=args.limit,
            entry_date=args.date or "",
            delete_after_upload=args.delete_after_upload,
        )
    return 0


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(
        prog="telegram-live-upload",
        description="使用本机 Telegram 用户账号上传直播回放",
    )
    value.add_argument(
        "--data-dir",
        default="",
        help="直播回放目录，默认是当前项目下的 data/live-replays",
    )
    sub = value.add_subparsers(dest="command", required=True)

    configure = sub.add_parser("configure", help="配置 Telegram API ID 和 API Hash")
    configure.add_argument("--force", action="store_true", help="覆盖已有配置")

    login = sub.add_parser("login", help="扫码登录 Telegram 用户账号")
    login.add_argument(
        "--no-open",
        action="store_true",
        help="不自动打开二维码图片",
    )

    sub.add_parser("doctor", help="检查依赖、登录态、频道和文件")

    listing = sub.add_parser("list", help="列出待上传的直播回放")
    listing.add_argument("--all", action="store_true", help="同时显示已上传的记录")
    listing.add_argument("--limit", type=int, default=20, help="最多显示多少条")

    upload = sub.add_parser("upload", help="上传待处理的直播回放")
    upload.add_argument(
        "--limit",
        type=int,
        default=1,
        help="本次最多尝试几条；0 表示全部，默认只传 1 条",
    )
    upload.add_argument("--date", help="只上传某个日期，例如 2023-06-30")
    upload.add_argument(
        "--delete-after-upload",
        action="store_true",
        help="成功上传后删除本地原片；默认保留",
    )
    return value


def main() -> int:
    try:
        return asyncio.run(async_main(parser().parse_args()))
    except KeyboardInterrupt:
        print("\n已停止。", file=sys.stderr)
        return 130
    except LiveUploaderError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"未预期错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
