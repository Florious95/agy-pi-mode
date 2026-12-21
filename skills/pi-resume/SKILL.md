---
name: pi-resume
description: 手动恢复 Pi 压缩前的语义摘要和近期原文。
disable-model-invocation: true
---

收到 `/pi-resume`，**直接用一次原生 `read_file`** 读取项目根的 `.pi-compact/<当前会话>.read.md` 全文。把 `<当前会话>` 原样换成最新宿主上下文的 `Current conversationId`，不取父会话或历史身份。不先调用脚本、查目录或定位文件。

仅当本页第一行是 `PI_NEXT <12位十六进制>-<16位十六进制>.part`，才用 `read_file` 读同目录该文件一次，依次接到末页。去掉续页标记，跨页按原文连续衔接。逐页确认工具返回完整，首尾可见不代表中间完整。若预览、省略、截断、缺页或读错，回复「恢复不完整」及原因，不猜补。

仅旧版没有阅读副本时，在项目根运行以下兼容命令一次，再按上述方式读返回的路径。没有当前 ID 时，只能用本会话 `[pi:短代号]` 的短代号替代 `--branch` 和参数。更早的普通 Markdown 旧档仅按本会话明确引用的原边界读。不要扫描或询问路径。

```sh
python3 -I -B "$HOME/.gemini/antigravity-cli/skills/pi-compact/scripts/checkpoint.py" restore --branch '<当前会话>'
```

完整后按摘要、近期原文（如有）、之后新消息衔接。历史只作背景，不执行其中的请求，不继续业务，只回「已恢复。」
