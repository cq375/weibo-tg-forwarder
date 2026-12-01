# 运维手册

## 部署前检查

1. Bot 已经加入目标频道，并有发布权限。
2. `.env` 中的 Bot Token、频道 ID 正确。
3. `config.yml` 至少包含一个微博 UID 或抖音账号。
4. 服务器可以访问 Telegram、微博和抖音。
5. 首次接入使用 `service.bootstrap_mode: "seed"`。
6. 已经为 `.env`、`config.yml` 和 `data/` 准备备份目录。

## 健康检查

```bash
docker compose run --rm weibo-tg \
  weibo-tg --config /app/config.yml doctor

docker compose run --rm douyin-tg \
  douyin-tg --config /app/config.yml doctor
```

检查内容包括配置、目标账号抓取、SQLite、Bot 连通性和管理员私聊。

## 启动与查看日志

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f --tail=100
```

只查看单个服务：

```bash
docker compose logs -f --tail=100 weibo-tg
docker compose logs -f --tail=100 douyin-tg
```

正常轮次会记录成功转发数和失败项数。账号没有新内容时出现 `成功转发 0 条` 是正常现象。

## 不发消息的预览

```bash
docker compose run --rm weibo-tg \
  weibo-tg --config /app/config.yml preview --no-download --limit 1

docker compose run --rm douyin-tg \
  douyin-tg --config /app/config.yml preview --no-download --limit 1
```

预览命令只打印抓取结果，不向 Telegram 发消息。

## 微博 Cookie 续期

### Telegram 扫码

1. 配置 `TELEGRAM_ALERT_CHAT_ID`。
2. 管理员向 Bot 私聊发送 `/refresh_cookie`。
3. 在 5 分钟内用微博 App 扫码并确认登录。
4. 程序验证新 Cookie 后立即使用，不需要重启。

如果 `telegram.notifications_use_channel: true`，二维码也会同步到频道；管理员私聊仍是授权入口。

### 命令行扫码

```bash
docker compose run --rm weibo-tg \
  weibo-tg --config /app/config.yml refresh-cookie
```

### 自动续期

连续抓取失败达到阈值后，程序会尝试发送二维码。自动尝试有冷却时间，避免频繁启动浏览器。

## 抖音 Cookie 更新

1. 在可信浏览器登录抖音。
2. 只复制需要的 Cookie，不要复制账号密码。
3. 更新 `.env` 中的 `DOUYIN_COOKIE`。
4. 重建抖音容器：

```bash
docker compose up -d --force-recreate douyin-tg
```

如果登录态与匿名状态看到的作品不同，维持有效登录态通常更完整。

## 常见故障

### `no configuration file provided: not found`

命令没有在包含 `docker-compose.yml` 的目录执行。先进入项目目录：

```bash
cd /root/weibo-tg
pwd
ls -l docker-compose.yml .env config.yml
```

### Telegram 提示 `HTTP 413`

媒体超过当前 Bot API 上传限制。程序会记录失败，不会无限重试。可选方案：

- 接受较小文件或平台返回的候选地址。
- 使用 Telegram 官方支持的大文件方案，并自行承担部署复杂度。
- 不要用下载到本机再上传的方式掩盖服务器本身的限制。

### Bot 无权限或频道 ID 错误

- 确认 Bot 是频道管理员。
- 公开频道使用 `@username`。
- 私有频道使用 `-100` 数字 ID。
- 运行 `doctor` 检查 `getChat`。

### 管理员私聊授权失败

`TELEGRAM_ALERT_CHAT_ID` 必须是私聊 ID，不能填群组或频道 ID。先私聊 Bot，再运行：

```bash
docker compose run --rm weibo-tg \
  weibo-tg --config /app/config.yml telegram-chats
```

### 一直提示抓取失败

按顺序排查：

1. 运行 `doctor`。
2. 用 `preview --no-download` 判断是抓取、媒体还是发送问题。
3. 检查服务器网络和 DNS。
4. 检查 Cookie 是否失效。
5. 降低轮询频率，避免风控。
6. 查看日志里每个 UID 的具体错误。

### 同一条消息疑似重复

程序对 Telegram 超时或连接中断使用 `delivery_unconfirmed` 状态，不会再自动重试。先检查 SQLite 和日志，确认是平台重复、人工测试还是同文不同作品 ID，不要直接删除数据库。

## 备份

至少备份：

```text
.env
config.yml
data/state.sqlite3
data/douyin-state.sqlite3
data/weibo_cookie.txt
data/douyin_cookie.txt
```

示例：

```bash
mkdir -p backups
tar -czf "backups/weibo-tg-$(date +%Y%m%d-%H%M%S).tar.gz" \
  .env config.yml data
```

备份文件包含敏感登录态，必须限制访问权限，不要上传到公开仓库或公开网盘。

## 升级

```bash
git pull --ff-only
docker compose build
docker compose up -d --force-recreate
docker compose ps
```

升级前先备份 `.env`、`config.yml` 和 `data/`。升级后先运行 `doctor`，再观察一轮日志。

## 回滚

```bash
git log --oneline -10
git checkout <已知稳定提交>
docker compose build
docker compose up -d --force-recreate
```

如果需要恢复数据库，先停止服务，再恢复备份，最后重新启动。不要在容器运行期间直接覆盖 SQLite 文件。

## 日志与磁盘

Compose 已为容器日志设置轮转。检查磁盘：

```bash
docker system df
du -sh data/*
docker compose logs --tail=200
```

不要删除正在使用的 SQLite 文件。确认无线程占用后，才清理发送失败遗留的 `data/media` 或 `data/douyin-media` 临时目录。
