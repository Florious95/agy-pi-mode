---
name: pi-compact
description: 手动保存 Pi 语义摘要和近期原文。
disable-model-invocation: true
---

收到 `/pi-compact`，只用当前上下文，把已恢复的旧摘要与新证据整合为**一份可独立续接的最新摘要**，替代旧摘要。保留仍有效的目标、约束、决策及理由、关键事实和相关文件；已完成的移入 Done，更新在办、阻塞和下一步，删除作废的待办。大型工具结果可能落在留尾之前，摘要要保留影响后续决策的任务背景、工具结论、关键数值和未决事项。本地日志可能只有转换后的续聊。脚本会自动核验同会话步骤库，不询问转换工具或路径。若当前上下文已经明确说明是导入会话，在同一次命令的 `compact` 后加 `--imported`，这样即使库和日志都没有导入线索也会报停；不根据 token 数猜测导入。照常把关键事实写进摘要，摘要不能替代原文。不追加旧文，不抄近期原文。若知道有前情但当前看不到，直接在 Critical Context 写明缺口，不猜补或回读。脚本运行后才会算出约 8K 的留尾边界，不猜数字或逐条划分。

**唯一工具动作**：在项目根运行下方命令一次，把 `<当前会话>` 换成最新宿主上下文的 `Current conversationId`，把正文换成刚写的摘要。用带引号且与正文不冲突的 here-doc。

```sh
python3 -I -B "$HOME/.gemini/antigravity-cli/skills/pi-compact/scripts/checkpoint.py" compact --branch '<当前会话>' <<'PI_END'
## Goal
## Constraints & Preferences
## Progress
### Done
### In Progress
### Blocked
## Key Decisions
## Next Steps
## Critical Context
## Relevant Files
PI_END
```

若宿主只提供当前 `transcriptPath`，以该路径替代 `--branch` 和参数。缺少身份线索时去掉这两项，不猜历史或父会话 ID。不要另读、搜索、打印、复核历史或文件，不写替代脚本，不询问用户。只有本次收到 `[pi:…] 已保存` 才转达成功回执；否则说明原因并提醒用户不要执行 `/compact`。若回执为 `summary only`，明确说明仅抢救了摘要，原文尚未核实、不能正常恢复。不代调 `/compact`，不继续业务。
