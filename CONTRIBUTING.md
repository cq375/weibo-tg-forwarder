# 贡献指南

## 提交问题前

请先运行：

```bash
python -m pytest -q
docker compose config -q
```

提交 Issue 时请提供：

- 操作系统和 Python/Docker 版本。
- 使用的提交号或 Release 版本。
- 最小复现步骤。
- 已脱敏的错误日志。
- 问题属于抓取、下载、媒体排版还是 Telegram 发送。

不要提交：

- Bot Token
- 微博或抖音 Cookie
- Telegram 私聊 ID
- 私有频道 ID
- 未脱敏的完整配置
- 受版权保护的整段媒体内容

## 开发流程

```bash
git clone https://github.com/cq375/weibo-tg-forwarder.git
cd weibo-tg-forwarder

python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev,douyin]'

pytest -q
```

## 代码要求

- 保持改动范围明确，不要顺手重构无关模块。
- 抓取层负责平台数据规范化，Telegram 层只负责发送与排版。
- 新的失败路径需要定义是否可重试。
- 涉及媒体顺序、去重或发送结果时，必须增加回归测试。
- 不要在测试中访问真实微博、抖音或 Telegram。
- 不要在日志中输出 Token、Cookie 或完整请求头。

## Pull Request

Pull Request 应说明：

1. 解决什么问题。
2. 修改了哪些行为。
3. 如何验证。
4. 是否存在平台兼容性或升级风险。
5. 是否需要新增配置项。

如果改动会影响真实频道发送，请先在独立测试频道验证，并在说明中注明验证范围。
