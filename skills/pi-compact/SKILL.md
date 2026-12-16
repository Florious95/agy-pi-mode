---
name: pi-compact
description: 手动保存 Pi 语义摘要和近期原文。
disable-model-invocation: true
---

收到 `/pi-compact`，只用当前上下文写简短语义摘要：目标、约束、最新进度、已定决策、下一步和关键事实。只写能确认的信息，不抄最近对话，不重写旧摘要。脚本运行后才会算出约 8K 的留尾边界，不猜数字或逐条划分。

**唯一工具动作**：在项目根运行下方命令一次，把 `<当前会话>` 换成最新宿主上下文的 `Current conversationId`，把正文换成刚写的摘要。用带引号且与正文不冲突的 here-doc。

```sh
python3 -I -B "$HOME/.gemini/antigravity-cli/skills/pi-compact/scripts/checkpoint.py" compact --branch '<当前会话>' <<'PI_END'
<语义摘要>
PI_END
```

若宿主只提供当前 `transcriptPath`，以该路径替代 `--branch` 和参数。缺少身份线索时去掉这两项，不猜历史或父会话 ID。不要另读、搜索、打印、复核历史或文件，不写替代脚本，不询问用户。只转达回执或失败原因；不代调 `/compact`，不继续业务。
