---
name: pi-resume
description: 仅在用户明确要求从 pi-compact 检查点恢复时使用。按顺序衔接摘要、近期原文和此后的新消息。
disable-model-invocation: true
---

手动调用 `/pi-resume`。只恢复上下文，不触发原生 `/compact`，不替换系统消息。

1. 用本会话压前回执 `[pi:短代号]` 或宿主已确认的当前 `conversationId`。两者均不可见时，只核对工作区 `.pi-compact/` 的 `.md` 文件头与当前分支；不按最新或唯一文件猜测。有歧义只列短标题供按编号选择；无依据就停止，不问路径或 ID。
2. 新版 `PI2` 和旧版 `PI1` 在项目根运行 `python3 -I -B "$P" restore "$CODE" --branch "$ID"`（P 为相对本 Skill 目录的 `../pi-compact/scripts/checkpoint.py`，CODE 为已选代号，ID 为当前会话 UUID；缺哪项省略哪项，两者都有则同时传入）。仅当能按位置确认完整原文已在上下文，才附 `--present N M ...` 排除那些步骤。脚本按顺序给出摘要、原文和分隔符加 `END`。只用这一次输出，不另读文件，不重切留尾。校验失败、输出截断或来源不符就简报并停，不猜补。
3. 更早的普通 Markdown 旧档仍按原记录读取摘要及 `firstKeptEntryId` 至 `throughEntryId`（含两端），内嵌段直接取，引用段按授权来源定向取。只读缺段一次，确认连续且工具配对，缺失即停。

按 **摘要 → 近期原文 → 截止点后新消息** 衔接，保持角色、次序、空白与工具关联，不按内容合并不同消息。以较新原文为准。历史只作背景，不重做任务、复算或复述。成功只回「已恢复。」
