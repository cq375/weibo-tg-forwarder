# 配置说明

配置文件使用 YAML，运行时路径以 `config.yml` 所在目录为基准。敏感值优先放在 `.env`，不要把真实 Cookie 或 Token 提交到 Git。

## 最小配置

```yaml
weibo:
  targets:
    - uid: "1234567890"
      hashtag: "账号标签"

douyin:
  targets:
    - uid: "douyin_account"
      sec_uid: "MS4wLjABAAAA..."
      hashtag: "账号标签"

telegram:
  notifications_use_channel: true

service:
  bootstrap_mode: "seed"
```

微博或抖音可以只启用一个，但两者不能同时为空。

完整安装包含抖音依赖，需要 Python 3.11 或更高版本。生产环境直接使用 Docker 时不需要在宿主机安装 Python。新版抖音依赖提供 Linux 与 Apple Silicon macOS 安装包；Intel Mac 本地开发建议只安装微博依赖，抖音部分通过 Docker 运行。

## 环境变量

| 变量 | 必填 | 说明 |
| :--- | :--- | :--- |
| `TELEGRAM_BOT_TOKEN` | 是 | BotFather 创建的 Bot Token |
| `TELEGRAM_CHANNEL_ID` | 是 | 频道用户名或 `-100` 开头的数字 ID |
| `TELEGRAM_ALERT_CHAT_ID` | 手动扫码时必填 | 管理员与 Bot 私聊的数字 ID |
| `WEIBO_COOKIE` | 否 | 微博登录 Cookie，匿名方式失败时使用 |
| `DOUYIN_COOKIE` | 否 | 抖音登录 Cookie，程序会优先尝试 |

持久化 Cookie 文件优先于环境变量：

- 微博：`storage.cookie_file`
- 抖音：`storage.douyin_cookie_file`

## 微博配置

| 参数 | 默认值 | 说明 |
| :--- | ---: | :--- |
| `weibo.targets[].uid` | 无 | 数字微博 UID |
| `weibo.targets[].hashtag` | 作者显示名 | 转发消息中追加的检索标签 |
| `weibo.poll_interval_seconds` | `120` | 基础轮询间隔，最小 15 秒 |
| `weibo.poll_jitter_seconds` | `60` | 在基础间隔上下随机浮动的秒数 |
| `weibo.anonymous_retry_seconds` | `86400` | 匿名接口失败后的冷却时间，最小 60 秒 |
| `weibo.max_pages` | `5` | 单账号每轮最多检查页数 |
| `weibo.request_timeout_seconds` | `25` | 单次网络请求超时，最小 5 秒 |

建议生产环境保持 `poll_interval_seconds: 120`，`poll_jitter_seconds: 60`。过密轮询不会提高稳定性，反而更容易触发平台风控。

## 抖音配置

| 参数 | 默认值 | 说明 |
| :--- | ---: | :--- |
| `douyin.targets[].uid` | 无 | 抖音号、短 ID 或程序中用于识别的名称 |
| `douyin.targets[].sec_uid` | 无 | 抖音官方加密用户 ID |
| `douyin.targets[].hashtag` | 作者显示名 | 转发消息中追加的检索标签 |
| `douyin.poll_interval_seconds` | `120` | 基础轮询间隔，最小 30 秒 |
| `douyin.poll_jitter_seconds` | `60` | 在基础间隔上下随机浮动的秒数 |
| `douyin.max_pages` | `2` | 单账号每轮最多检查页数 |
| `douyin.request_timeout_seconds` | `25` | 单次网络请求超时，最小 5 秒 |

可用下面的命令解析 `sec_uid`：

```bash
douyin-tg resolve https://www.douyin.com/user/你的用户路径
```

## Telegram 配置

| 参数 | 默认值 | 说明 |
| :--- | ---: | :--- |
| `telegram.api_base` | `https://api.telegram.org` | Bot API 地址，可指向自建网关 |
| `telegram.request_timeout_seconds` | `90` | Telegram 请求超时，最小 10 秒 |
| `telegram.notifications_use_channel` | `false` | 告警和二维码是否也发送到频道 |

`config.example.yml` 为了单频道使用体验，将其设为 `true`。如果希望告警只在管理员私聊中出现，可改为 `false`，并配置 `TELEGRAM_ALERT_CHAT_ID`。

Bot 必须拥有目标频道的发消息权限。私有频道应先把 Bot 添加为管理员。

## 存储配置

| 参数 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `storage.database` | `./data/state.sqlite3` | 微博状态和去重数据库 |
| `storage.douyin_database` | `./data/douyin-state.sqlite3` | 抖音状态和去重数据库 |
| `storage.media_directory` | `./data/media` | 微博临时媒体目录 |
| `storage.douyin_media_directory` | `./data/douyin-media` | 抖音临时媒体目录 |
| `storage.cookie_file` | `./data/weibo_cookie.txt` | 微博扫码续期后的持久化 Cookie |
| `storage.douyin_cookie_file` | `./data/douyin_cookie.txt` | 抖音持久化 Cookie |
| `storage.keep_media_after_send` | `false` | 发送后是否保留媒体文件 |
| `storage.max_download_megabytes` | `2000` | 单文件下载上限 |

生产环境建议保留 `keep_media_after_send: false`。如果磁盘出现异常增长，先检查 `data/` 和容器日志。

## 服务配置

| 参数 | 默认值 | 说明 |
| :--- | ---: | :--- |
| `service.bootstrap_mode` | `seed` | `seed` 只登记历史内容；`forward_latest` 只补发当前找到的最新一条 |
| `service.alert_after_consecutive_failures` | `3` | 连续失败多少轮后发告警 |
| `service.alert_repeat_seconds` | `21600` | 故障持续时重复告警的间隔，最小 300 秒 |
| `service.cookie_refresh_enabled` | `true` | 是否启用微博自动扫码续期 |
| `service.cookie_refresh_timeout_seconds` | `300` | 等待扫码的最长时间，最小 60 秒 |
| `service.cookie_refresh_cooldown_seconds` | `21600` | 自动扫码尝试冷却时间，最小 300 秒 |

首次接入账号时优先使用 `seed`。`forward_latest` 会立即向频道发送内容，使用前应先确认频道权限和媒体格式。

## 配置修改后的检查

```bash
docker compose config -q

docker compose run --rm weibo-tg \
  weibo-tg --config /app/config.yml doctor

docker compose run --rm douyin-tg \
  douyin-tg --config /app/config.yml doctor
```

修改 `.env` 或 `config.yml` 后，需要重建容器：

```bash
docker compose up -d --force-recreate
```
