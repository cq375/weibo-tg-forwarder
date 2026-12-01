<div align="center">

<img src="docs/assets/social-preview.png" alt="Weibo and Douyin to Telegram Forwarder" width="100%">

# Weibo & Douyin to Telegram Forwarder

监控微博和抖音指定账号，将文字、原图、Live Photo 与视频自动转发到 Telegram 频道。

[![CI](https://github.com/cq375/weibo-tg-forwarder/actions/workflows/ci.yml/badge.svg)](https://github.com/cq375/weibo-tg-forwarder/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](https://www.python.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED.svg)](https://docs.docker.com/compose/)
[![Release](https://img.shields.io/github/v/release/cq375/weibo-tg-forwarder)](https://github.com/cq375/weibo-tg-forwarder/releases)

[快速开始](#三分钟-docker-部署) · [功能边界](#功能与边界) · [配置](docs/CONFIGURATION.md) · [运维](docs/OPERATIONS.md) · [架构](docs/ARCHITECTURE.md)

</div>

## 这个项目解决什么问题

把博主主页反复刷新、手动保存图片、下载 Live Photo、再把内容发进 Telegram 的工作交给一个常驻服务。

- 微博和抖音分别运行独立容器，任何一侧异常不会拖停另一侧。
- 使用 SQLite 持久化去重，重启后不会把已经发送的内容全部重发。
- 默认先记录现有作品，只转发服务启动后发布的新内容。
- 支持按博主添加 `#标签`，方便在 Telegram 中搜索历史消息。
- 微博优先匿名抓取，失败后使用 Cookie；抖音优先登录态，失败后尝试匿名兜底。
- 微博支持通过 Telegram 或命令行扫码续期 Cookie，不需要把账号密码交给程序。
- 发送结果不确定时停止自动重试，优先避免同一条内容重复进入频道。

## 功能与边界

| 能力 | 微博 | 抖音 |
| :--- | :--- | :--- |
| 文字、图片、视频 | 支持 | 支持 |
| Live Photo / 动图 | 以图片加动态视频的媒体组发送 | 支持图集中的动态内容 |
| 多图顺序 | 支持 | 支持 |
| 作者一致性校验 | 支持 | 支持 |
| 点赞和推广过滤 | 支持常见微博信息流卡片 | 只处理目标作者作品 |
| 去重与失败状态 | 支持 | 支持 |
| Cookie 扫码续期 | 支持 | 手动更新登录态 |
| 登录态策略 | 匿名优先，Cookie 兜底 | 登录态优先，匿名兜底 |

需要提前了解：

- 本项目不是微博或抖音官方产品，平台接口、登录态和风控规则随时可能变化。
- 只能抓取当前网络、账号权限和平台接口可见的内容，不能绕过私密、粉丝可见或地区限制。
- 微博长文无法通过当前接口展开时，会使用时间线里的摘要。
- Telegram Bot API 本身的文件和媒体大小限制无法被本项目绕过；文件过大时可能收到 Telegram `HTTP 413`。
- 默认只监控配置中明确列出的账号，不抓取首页推荐内容。

## 三分钟 Docker 部署

### 1. 准备环境

服务器需要安装：

- Docker 与 Docker Compose
- Python 3.11 或更高版本，仅本地开发时需要
- 可以访问微博、抖音和 Telegram 的网络
- 一个 Telegram Bot Token
- 一个 Bot 有发布权限的目标频道

### 2. 下载并创建配置

```bash
git clone https://github.com/cq375/weibo-tg-forwarder.git
cd weibo-tg-forwarder

cp .env.example .env
cp config.example.yml config.yml
```

编辑 `.env`：

```dotenv
TELEGRAM_BOT_TOKEN=这里填写_BotFather_给你的_Token
TELEGRAM_CHANNEL_ID=@your_channel
TELEGRAM_ALERT_CHAT_ID=

# 可选。留空时微博先匿名抓取，抖音尝试匿名兜底。
WEIBO_COOKIE=
DOUYIN_COOKIE=
```

说明：

- 公开频道可以填 `@频道用户名`。
- 私有频道通常填 `-100` 开头的数字 ID，并先把 Bot 添加为频道管理员。
- `TELEGRAM_ALERT_CHAT_ID` 是管理员与 Bot 私聊的数字 ID。需要远程发送 `/refresh_cookie` 时必须配置。

编辑 `config.yml`，至少配置一个监控账号：

```yaml
weibo:
  targets:
    - uid: "1234567890"
      hashtag: "微博标签"
  poll_interval_seconds: 120
  poll_jitter_seconds: 60

douyin:
  targets:
    - uid: "douyin_account"
      sec_uid: "MS4wLjABAAAA..."
      hashtag: "抖音标签"
  poll_interval_seconds: 120
  poll_jitter_seconds: 60

telegram:
  notifications_use_channel: true

service:
  bootstrap_mode: "seed"
```

如果暂时只用微博，可以删除 `douyin.targets` 中的条目。只用抖音时也可以删除全部微博目标，但至少必须配置一个平台账号。

### 3. 先做健康检查

```bash
docker compose build

docker compose run --rm weibo-tg \
  weibo-tg --config /app/config.yml doctor

docker compose run --rm douyin-tg \
  douyin-tg --config /app/config.yml doctor
```

如果还没有拿到私聊 ID，先给 Bot 发送一条私聊消息，再运行：

```bash
docker compose run --rm weibo-tg \
  weibo-tg --config /app/config.yml telegram-chats
```

把输出中的数字 ID 填进 `.env` 的 `TELEGRAM_ALERT_CHAT_ID`。

### 4. 后台启动

```bash
docker compose up -d
docker compose ps
docker compose logs -f --tail=100
```

正常日志应包含：

```text
开始监控 ...
本轮结束：成功转发 0 条，失败 0 项
```

首次启动使用 `seed` 模式时，程序只会登记当前已有作品，不会把历史内容一次性发进频道。

## 常用命令

| 目的 | 命令 |
| :--- | :--- |
| 微博体检 | `docker compose run --rm weibo-tg weibo-tg --config /app/config.yml doctor` |
| 抖音体检 | `docker compose run --rm douyin-tg douyin-tg --config /app/config.yml doctor` |
| 只预览、不下载 | `docker compose run --rm weibo-tg weibo-tg --config /app/config.yml preview --no-download --limit 1` |
| 查看实时日志 | `docker compose logs -f --tail=100` |
| 重启全部服务 | `docker compose up -d --force-recreate` |
| 命令行微博扫码 | `docker compose run --rm weibo-tg weibo-tg --config /app/config.yml refresh-cookie` |
| 查看 Telegram 私聊 ID | `docker compose run --rm weibo-tg weibo-tg --config /app/config.yml telegram-chats` |

`test-send` 会真的向频道发送消息，不要把它当成离线预览。

## Cookie 怎么工作

### 微博

程序先尝试匿名接口。匿名接口被冷却或返回受保护内容时，才使用 `WEIBO_COOKIE` 或扫码写入的持久化 Cookie。

在 Telegram 管理员私聊向 Bot 发送：

```text
/refresh_cookie
```

Bot 会发送微博登录二维码。手机微博扫码并确认后，程序会验证新登录态、保存 Cookie 并立即热更新。账号密码不会保存。

### 抖音

抖音登录与未登录时看到的作品范围可能不同，因此程序优先使用 `DOUYIN_COOKIE`，失败后再尝试匿名访问。当前没有抖音扫码续期命令，Cookie 失效后需要更新 `.env` 并重启：

```bash
docker compose up -d --force-recreate douyin-tg
```

详细步骤见 [运维手册](docs/OPERATIONS.md)。

## 数据处理与可靠性

- 微博和抖音使用独立 SQLite 数据库。
- 每轮只比较配置账号的近期页面，按发布时间从旧到新处理。
- 媒体先发送，正文消息后发送，避免正文成功但媒体被跳过。
- Telegram 明确拒绝的消息可以重试；连接中断、超时或服务端结果不明时标记为 `delivery_unconfirmed`，不会自动重试。
- 下载的临时媒体默认在发送成功后删除。
- 微博扫码 Cookie 文件设置了仅当前用户可读写的权限。

完整状态机与信任边界见 [架构文档](docs/ARCHITECTURE.md)。

## CLI 一览

```text
weibo-tg doctor
weibo-tg preview [--uid UID] [--limit N] [--no-download]
weibo-tg test-send --uid UID
weibo-tg refresh-cookie
weibo-tg telegram-chats
weibo-tg run

douyin-tg doctor
douyin-tg resolve UID_OR_URL
douyin-tg preview [--uid UID] [--limit N] [--no-download]
douyin-tg test-send --uid UID
douyin-tg run
```

## 项目结构

```text
.
├── src/weibo_tg/          # 抓取、清洗、下载、发送、状态与 CLI
├── tests/                 # 单元测试和关键可靠性回归测试
├── docs/                  # 架构、配置与运维文档
├── config.example.yml     # 配置模板
├── docker-compose.yml     # 微博与抖音双容器编排
└── Dockerfile             # Playwright、Chrome 与 Python 运行环境
```

## 文档

- [完整配置说明](docs/CONFIGURATION.md)
- [安装、升级与故障处理](docs/OPERATIONS.md)
- [架构、状态机与可靠性设计](docs/ARCHITECTURE.md)
- [安全策略](SECURITY.md)
- [贡献指南](CONTRIBUTING.md)
- [版本记录](CHANGELOG.md)

## 本地开发

```bash
python3 -m venv .venv
source .venv/bin/activate

pip install -e '.[dev,douyin]'
playwright install chromium

pytest -q
weibo-tg --config config.yml doctor
```

上面的完整依赖适用于 Linux 和 Apple Silicon macOS。Intel Mac 如果安装抖音依赖时提示无法构建 `cryptography`，可以本地只开发微博部分：

```bash
pip install -e '.[dev]'
```

抖音部分请使用 Docker 或支持的 Linux 服务器运行。

提交代码前请确认没有把 `.env`、`config.yml`、Cookie、Bot Token、频道日志或用户媒体加入 Git。

## 许可证与声明

本项目使用 [MIT License](LICENSE)。

项目与微博、抖音、Telegram 无隶属关系。请遵守平台服务条款、内容版权和当地法律。不要使用本项目进行骚扰、绕过访问控制、批量滥用或未经授权的商业采集。

如果这个项目正好解决了你的问题，可以点一个 Star，让更多需要同类工具的人更容易找到它。
