# agy-pi-mode

为 Antigravity CLI 提供 Pi 模式，模拟 [Pi](https://github.com/earendil-works/pi) 的系统指令和长会话压缩、恢复流程。日常用 `agy --agent core` 启动；需要压缩时，在同一会话依次发送 `/pi-compact` → `/compact` → `/pi-resume`。

这是社区维护的 CLI 定制，不需要安装 Pi。模型调用、工具执行、权限和原生压缩仍由 Antigravity 负责。

## 安装

面向 macOS 和 Linux。需要可用的 [Antigravity CLI](https://antigravity.google/docs/cli/reference/)、Git（下载源码）、`sh` 和 Python 3.8+（只用标准库）。在**没有 `agy-pi-mode/` 同名目录**的位置，以普通用户运行：

```sh
git clone https://github.com/Florious95/agy-pi-mode.git && sh agy-pi-mode/install.sh
```

这条命令会下载并执行 `main` 分支的安装脚本，源码保留在 `agy-pi-mode/`。如果要先审阅，只执行 `&&` 前的克隆命令。检查 [安装脚本](install.sh)、[主代理](agents/core.md)、[钩子](hooks/) 和 [两个 Skill](skills/)，确认后再运行 `sh agy-pi-mode/install.sh`。

安装到当前用户，不改全局 `hooks.json`：

| 位置 | 内容 |
| --- | --- |
| `~/.gemini/config/agents/core.md` | 可选主代理 `core` |
| `~/.gemini/config/agy-pi/` | `hooks/`、许可证和文件校验清单 `installed.json` |
| `~/.gemini/antigravity-cli/skills/` | `pi-compact/`（含 `scripts/checkpoint.py`）和 `pi-resume/` |

首次安装不接管已有同名目标文件。安装、更新或卸载遇到路径中的符号链接或被修改的受管文件，会在写入前停止。安装器不自动备份；请先核对、备份并移走冲突项，再重试。钩子使用安装时 Python 的绝对路径，迁移解释器后需重新运行安装脚本。

## 日常使用

进入要工作的项目目录，启动新会话：

```sh
agy --agent core
```

**只有选择 `core` 才启用本项目的钩子。** 它在会话开始时载入规则和普通 Skill 清单，恢复会话或发现新压缩记录时按需补入：

- **规则**：读取 `~/.gemini/GEMINI.md` 以及项目内从仓库根到当前目录的 `AGENTS.md`、`GEMINI.md` 正文。非 Git 项目只查当前目录和用户规则。
- **普通 Skill**：自动列出名称、描述和路径，匹配任务后才读正文。支持常见的 `SKILL.md` 头部格式，不解析插件、发现清单或 `@include`。
- **两个手动 Skill**：`pi-compact` 和 `pi-resume` 均设置 `disable-model-invocation: true`，不进自动清单。斜杠命令由 CLI 注册，不是钩子注册的；可用 `/skills` 检查加载来源。

钩子从 CLI 提供的会话记录识别 `CHECKPOINT`，只在会话产物目录保存识别标记，不另存对话。每次注入时，若宿主提供有效的 `conversationId`，会附上当前会话 UUID，不使用父会话 ID。钩子本身不联网，但注入的规则、Skill 清单和该 UUID 会随会话发给模型。请只在可信项目中启用。更新后用新的 `agy --agent core` 会话取得这行信息；已有会话不保证立即补入。

## 压缩与恢复

在同一项目、同一会话里，每次发送一条，等上一步完成。无需复制路径或会话 ID。

1. `/pi-compact`：直接运行随附脚本，从当前会话末尾保留约 8,000 估算 token（正文字符数 ÷ 4）。模型仅用当前上下文写简短的增量摘要。**看到 `[pi:…] 已保存` 后再继续**；若提示无需压缩或来源不可用，就停在这一步。
2. `/compact`：由 [Antigravity 原生命令](https://antigravity.google/docs/commands/compact/) 压缩上下文。两个 Skill 都不会替你执行它。
3. `/pi-resume`：直接恢复当前会话的摘要和近期原文，再衔接后续消息。不扫描旧档，也不猜最近的文件。

Pi 默认保留 20,000，本项目固定为 8,000。它只用于选切点，不是硬上限，也不代表 Gemini 实际 token 或恢复后的总用量：完整消息或工具组跨线时会超出，数字、中文等密集文本的实际 token 可能明显更多。

检查点写在**工作项目**的 `.pi-compact/`。每个会话的 `PI2` 检查点有两份文件：短摘要和元数据（`.md`）、脚本独立保管的近期原文（`.tail`，含完整工具结果）。临时 `.pending` 也含原文。请把这个目录视为私有数据，不要提交或分享。

### 脚本怎样取得原文

[脚本](skills/pi-compact/scripts/checkpoint.py) 按 `core` 注入的当前 `conversationId` 定向读取 `~/.gemini/antigravity-cli/brain/<conversationId>/.system_generated/logs/transcript.jsonl`，也可用宿主提供的当前 `transcriptPath`。不扫描其他会话，不取最新文件，不用父会话 ID。旧 Markdown 不影响执行，不会被认成本轮历史。

[官方钩子文档](https://antigravity.google/docs/hooks/) 说明了这些字段和路径，不保证单独的 [Skill](https://antigravity.google/docs/skills/) 能得到它们。宿主未提供当前身份或无法读取源文件时，报告原因，不现场写替代脚本或凭记忆重建历史。

- 脚本按源文件行序提取，不按 `step_index` 重排或去重。用户请求、助手答复和工具内容按角色显示；没有 ID 的调用和 `GENERIC` 输出各自保留，不虚构关联。陌生记录和非 JSON 文本按原行保留。系统上下文、思考、原生压缩标记和压缩命令自身的输出不作业务正文。若来源已截断，只保留能读到的部分，不能补回缺字。[流式增量事件](https://antigravity.google/docs/cli/headless/) 不等同于完整对话。
- 压前只有两次脚本调用。`prepare` 仅返回 `key=… summarize=6 keep=20` 这样的短回执，两个数字是待摘要与留尾的记录数，不是 token 数。`save` 以标准输入接收本轮摘要，仅返回 `[pi:…] 已保存。`。不向模型回送历史、旧摘要、工具结果或预览，也不要求模型读文件核对。只有压缩后的 `restore` 才依次输出摘要、近期原文。旧 `PI1` 合并档和更早的 Markdown 档仍可按原边界恢复。
- 再次保存时，脚本在本地保留已有摘要并追加本次增量，新进展以较新记录为准。旧摘要会随压缩次数累积。数字只提示边界，模型只能概括当前仍可见的事实；已经离开上下文、又没写进旧摘要或留尾的内容，无法靠这两个数字找回。

## 更新、回滚与卸载

以下命令在 `agy-pi-mode/` 的上级目录执行。旧版用户无需重装或重命名目录，安装路径不变。如果源码仍在 `agy-pi/`，请将下列命令中的 `agy-pi-mode` 换成 `agy-pi`。

更新前记下当前提交号，便于回滚：

```sh
git -C agy-pi-mode rev-parse HEAD
git -C agy-pi-mode pull --ff-only && sh agy-pi-mode/install.sh
```

卸载只移除本工具管理的文件，不删除工作项目里的检查点：

```sh
sh agy-pi-mode/install.sh --uninstall
```

要回滚，先执行上面的卸载命令，再用 `git -C agy-pi-mode checkout <原提交号>` 切回已审阅的版本，按该版本的说明安装。

## 验证范围

在源码目录运行 `python3 -I -B tests/smoke.py` 和 `python3 -I -B tests/checkpoint.py`。使用临时用户目录与合成会话离线检查安装、更新、卸载、钩子、原文投影、切点、增量恢复与失败保护，不启动 `agy`。

实测 Antigravity CLI 1.5.22：在 `core` 合成业务会话中展开两次压前脚本输出，只有数字边界、保存代号及成功回执。原生压缩并恢复后能回答早期离线计算结果、合成样本数据和最后一轮裁决。这不保证所有历史会话都带有当前 ID，或宿主会保存超长输入的全文。

两个 Skill 是给模型的操作说明，不能改写宿主的系统消息或原生历史。它们参考 [Pi 1.10 的压缩机制](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/compaction.md)，不保证切点、消息角色、模型输入或回复与 Pi 逐字一致。

## 许可

[MIT](LICENSE)。Pi 衍生部分的版权和许可见 [第三方声明](THIRD_PARTY_NOTICES.md)。
