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

1. `/pi-compact`：先调用脚本定位当前会话 JSONL，按 Pi 的估算（可见字符数 ÷ 4）从尾部保留约 8,000 token，不拆开工具调用与结果。模型只写更早内容的语义摘要。**看到 `[pi:…] 已保存` 后再继续**；若提示无需压缩、来源不可用或原文不全，就停在这一步。
2. `/compact`：由 [Antigravity 原生命令](https://antigravity.google/docs/commands/compact/) 压缩上下文。两个 Skill 都不会替你执行它。
3. `/pi-resume`：核对本会话的检查点，按“摘要 → 保留的近期原文 → 截止点后的新消息”恢复上下文。有多个候选时按标题编号选择；找不到可核对的原文时会报告缺口，不猜最近的文件。

Pi 默认保留 20,000，本项目固定为 8,000。它只用于选切点，不是硬上限，也不代表 Gemini 实际 token 或恢复后的总用量：完整消息或工具组跨线时会超出，数字、中文等密集文本的实际 token 可能明显更多。

检查点写在**工作项目**的 `.pi-compact/`。每个会话的 `PI2` 检查点有两份文件：短摘要和元数据（`.md`）、脚本独立保管的近期原文（`.tail`，含完整工具结果）。临时 `.pending` 也含原文。请把这个目录视为私有数据，不要提交或分享。

### 脚本怎样取得原文

[脚本](skills/pi-compact/scripts/checkpoint.py) 只用宿主已提供、授权且能唯一对应**当前会话**的 `transcriptPath`，或按 `conversationId` 定向读取 `~/.gemini/antigravity-cli/brain/<conversationId>/.system_generated/logs/transcript.jsonl`。不扫描其他会话，不取最新修改的文件，不用父会话 ID。识别 CLI 的 `<USER_REQUEST>` 包装，排除本次命令及展开的 Skill 内容。命令尚未写入时，使用已完成的上轮末尾。增量时排除先前包装的压缩、恢复命令及其工具回显，避免把原文重复送回摘要。

[官方钩子文档](https://antigravity.google/docs/hooks/) 说明了这两个字段和路径，未承诺普通 [Skill](https://antigravity.google/docs/skills/) 会得到这些字段，也未规定逐行存储格式。**没有可信身份、文件缺失或格式不支持就停止**，不再让模型凭记忆重建对话。只安装 Skill 或使用其他代理时，若宿主没有提供身份线索，无法保证自动定位。

- 脚本只读一个指定来源。按 `step_index` 稳定排序，不要求从 0 起、连续或唯一。同号事件保留文件中的先后顺序，即使同文也分别保留。按命令所在行切断，而非排除这个编号的所有记录。支持的文本记录包括：`USER_INPUT`、`PLANNER_RESPONSE` / `AGENT_RESPONSE`、带 ID 的 `tool_calls` 及配对的 `TOOL_RESPONSE` / `TOOL_RESULT` 或同名工具步骤。正文为 `content` / `text` 字符串或纯文本块；参数为 `args` / `arguments`，结果由 `tool_call_id` 关联。系统消息、思考、宿主重试错误和原生压缩标记不作正文。未识别的格式、图片、缺少配对 ID 的业务工具、未完成调用或被源标记为截断的正文（`truncated_fields`）会使操作停止。即使界面能看到全文，脚本也不能从截断的 JSONL 补回缺字。[流式增量事件](https://antigravity.google/docs/cli/headless/) 不等同于完整对话。
- `prepare` 由脚本选切点、区分跨轮前缀，向模型返回旧摘要和本次待摘要部分；`save` 只接收短摘要。两步都不输出留尾正文。脚本先保存独立原文，再原子替换摘要及指向该代原文的校验信息。`restore` 校验后依次输出摘要、角色标注的近期原文各一次。旧 `PI1` 合并档和更早的 Markdown 档仍可按原边界恢复。
- 增量压缩不要求保留从 0 开始的旧历史。脚本在本地接回旧留尾，校验重叠并合并后续记录；新窗口可从留尾中途或截止点之后开始。跳号本身不能证明丢失了消息，也无法据此补回来源未提供的内容。已知留尾的重叠部分缺失或冲突、工具未配对或输出截断则停止。此处说明的是文件和工具行为，未测实际模型 token 降幅。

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

在 Antigravity CLI 1.5.22 上，用绑定本项目钩子的独立测试代理、分批输入的合成文本，实际运行过三条命令：核对了独立留尾、原生压缩回执、恢复后的首中末记录和最后一轮裁决。另有单条超长输入在宿主记录中被截断的反例。这不是对任意业务工具、超长单条输入或其他版本的保证。原生 `CHECKPOINT` 记录格式如有变化，压缩后自动补入规则可能失效。

两个 Skill 是给模型的操作说明，不能改写宿主的系统消息或原生历史。它们参考 [Pi 1.10 的压缩机制](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/compaction.md)，不保证切点、消息角色、模型输入或回复与 Pi 逐字一致。

## 许可

[MIT](LICENSE)。Pi 衍生部分的版权和许可见 [第三方声明](THIRD_PARTY_NOTICES.md)。
