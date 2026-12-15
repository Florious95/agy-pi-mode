---
name: pi-compact
description: 手动执行 Pi 压缩前的语义摘要和近期原文留存。
disable-model-invocation: true
---

收到 `/pi-compact` 就执行。**第一个工具动作**是在项目根直接运行随附脚本，把下方 `<当前会话>` 换成最新宿主上下文的 `Current conversationId`，不用父会话或历史中的 ID：

```sh
python3 -I -B "$HOME/.gemini/antigravity-cli/skills/pi-compact/scripts/checkpoint.py" prepare --branch '<当前会话>'
```

若宿主只给了本会话 `transcriptPath`，用其替代 `--branch` 和参数。无身份线索就执行无参数 `prepare`。无需压缩或执行失败，只报结果并停。

压前只运行 `prepare` 和 `save`。不要另读、搜索、打印或核验任何历史、旧档、源码或生成文件；不写替代脚本，不询问用户。脚本只返回 `key` 和记录数，不返回正文。

**只用当前已在上下文中的信息**写简短增量摘要。最近 `keep` 条由脚本保留，不复述；概括其前 `summarize` 条的目标、限制、进展、决定和下一步。数字只作边界提示，不复算。旧摘要由脚本自动保留，不重写。不再可见的事实不要猜，必要时在摘要中注明缺口。

仅把摘要通过标准输入交给同一脚本的 `save`，替换本次 `key=` 值，用带引号的 here-doc：

```sh
python3 -I -B "$HOME/.gemini/antigravity-cli/skills/pi-compact/scripts/checkpoint.py" save '<key>' <<'PI_END'
<语义摘要>
PI_END
```

只转达保存回执；不代调 `/compact`，不继续业务。
