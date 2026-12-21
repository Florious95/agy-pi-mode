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

1. `/pi-compact`：模型从当前上下文概括目标、约束、进度、决策、下一步及关键事实，把短摘要直接交给随附脚本。脚本一次完成取文、选切点和保存，按 8,000 估算 token 选留尾切点。**只有本次收到 `[pi:…] 已保存` 才能继续**。其他情况（包括旧版的“无需压缩”）都停在这一步，不要执行 `/compact`。
2. `/compact`：由 [Antigravity 原生命令](https://antigravity.google/docs/commands/compact/) 压缩上下文。两个 Skill 都不会替你执行它。
3. `/pi-resume`：直接用原生 `read_file` 恢复当前会话的摘要和可用的近期原文，通常一次，超过宿主单次上限才续读。不扫描或猜测最近的文件。

**8,000 是留尾预算，不是保存门槛。** 普通短会话完整保留可用原文。转换会话的两份日志却可能都只有续聊，摘要不等于恢复了原文。照常发送 `/pi-compact` 即可。脚本会在日志不足以选出留尾时自动核对同会话步骤库，不需要知道转换工具、路径或索引是否重新编号。上下文 token 数本身不能证明原文是否可取。

发现缺失前缀却无法核验原文时，脚本以非零状态停止，不覆盖已有检查点。首次抢救的摘要另存为 `.pi-compact/<短代号>.partial.md`，不会被 `/pi-resume` 当作检查点。**不要继续执行 `/compact`。** 旧版已经压缩的会话只能从仍留存的会话库、原 Pi 会话或备份核实原文；没有原始记录时，摘要无法还原逐条正文。

Pi 默认保留 20,000，本项目固定为 8,000。按每条可见正文（含工具调用名和参数）的 UTF-16 码元数除以 4 向上取整，再从末尾累加。达到预算时按 [Pi 1.10 的切点规则](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/core/compaction/compaction.ts#L815)，从该处或之后首个非工具结果开始保留。如果末尾只剩工具结果，则回到调用处整组保留，不截正文。工具结论由当前摘要承接，不像 Pi 那样额外调用模型总结半轮。已保存的检查点不重切，新规则从下一次成功保存起生效。

8,000 不是硬上限，也不代表 Gemini 实际 token 或恢复后的总用量。完整消息或末尾工具组可能超额；原生上下文、摘要、阅读时的行号和工具包装也不在留尾预算内。

检查点写在**工作项目**的 `.pi-compact/`。`PI2` 分开保存当前摘要和元数据（`.md`）、脚本保管的近期原文（`.tail`）。脚本还生成只供恢复阅读的 `<conversationId>.read.md`，超限才有续页（`.part`）。整个目录含私有会话内容，请勿提交或分享。

### 脚本怎样取得原文

[脚本](skills/pi-compact/scripts/checkpoint.py) 按 `core` 注入的当前 `conversationId` 定向读取 `~/.gemini/antigravity-cli/brain/<conversationId>/.system_generated/logs/`，也可用宿主提供的当前 `transcriptPath`。优先使用同会话可读、非空、非符号链接的 `transcript_full.jsonl`，否则读 `transcript.jsonl`；若只有空的完整日志，也可保存摘要。不扫描其他会话，不取最新文件，不用父会话 ID。旧 Markdown 不影响执行，不会被认成本轮历史。

[官方钩子文档](https://antigravity.google/docs/hooks/) 说明了这些字段和路径，不保证单独的 [Skill](https://antigravity.google/docs/skills/) 能得到它们。宿主未提供当前身份或无法读取源文件时，报告原因，不现场写替代脚本或凭记忆重建历史。

- **转换或分支会话**：仅核验同一应用目录的 `conversations/<conversationId>.db`。以只读事务检查唯一的当前 `trajectory_meta.cascade_id`，按活动 `steps.idx` 取原文，不追父库。日志重新编号或没有索引时，要求可见续聊的角色、顺序、正文和工具内容逐条等于活动轨迹的末段，不能只凭一句相同的回复拼接。回退分支另按索引和原文核验。无库时，只有从 0 连续、边界原文吻合且无已知截断的互补日志才能补入前缀。已知缺失或冲突又无法核实时停下。
- [官方文档](https://antigravity.google/docs/cli/conversations/)确认会话保存在 SQLite，但未公布稳定的消息字段协议。当前仅覆盖公开的 [Atuin 写入格式](https://github.com/atuinsh/atuin/blob/718cfb6fcddef3610fa24981468ac5b78a8f08ac/crates/atuin-common/src/harnesstools/antigravity/rehydrate.rs)、[继承步骤读取方式](https://github.com/atuinsh/atuin/blob/718cfb6fcddef3610fa24981468ac5b78a8f08ac/crates/atuin-common/src/harnesstools/antigravity/session.rs)和 [mngr 合成样例](https://github.com/imbue-ai/mngr/blob/57bcd0f75f84a4b233dddf207164674e922b6aed/libs/mngr_antigravity/imbue/mngr_antigravity/resources/testing.py)所示的部分字段（用户文本、助手正文和调用、通用工具结果）。验证使用离线合成会话及公开读取器测试代码生成的步骤，不保证实际转换工具或宿主版本兼容。若没有可核验的步骤库、其他日志或导入提示，单凭短日志无法判断前情是否存在；稀疏或重复编号本身不算缺失证据。
- 普通日志按源文件行序提取，不按 `step_index` 重排、去重或推断回退。用户请求、助手答复和工具内容按角色显示，保留 `RUNNING` 和无 ID 的工具事件，不虚构关联。陌生文本和非 JSON 行保留原文；助手记录只取可见正文及工具事件，不把空回复中的思考或内部元数据当作回答。系统上下文、原生压缩标记及压缩、恢复命令自身的输出不作业务正文。若来源已截断，不能补回缺字。[流式增量事件](https://antigravity.google/docs/cli/headless/) 不等同于完整对话。
- 压前只有一次工具调用。`checkpoint.py compact` 接收模型写的摘要，只返回保存回执或简短原因，不回送历史或预览，不需要读文件核对。
- 每次只保存一份最新摘要。模型把当前可见的上次摘要与新证据合并，保留有效约束和决策理由，把完成项移入 Done，替换过期待办。模型写摘要时还不知道脚本的精确切点，可能与留尾略有重叠。已不在当前上下文的旧事实可能遗漏，已知缺口应写进摘要；脚本不会另读旧文送回模型或机械追加旧摘要。
- 恢复直接读脚本生成的阅读副本，不从 Bash 回传正文。按[原生 Read 上限](https://antigravity.google/docs/skills/)（800 行或 46,080 字节）计算 UTF-8 正文、行号和续页提示；长行按字符边界拆分。只有续页才需跟随首行 `PI_NEXT`，不能凭预览或末尾可见判断恢复完成。旧 `PI1` / `PI2` 没有阅读副本时，`restore` 兼容命令可生成副本并只返回路径；更早的普通 Markdown 按原引用读取。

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

实测 Antigravity CLI 1.5.22：用临时工作区命令别名隔离已安装旧版，在同一个 `core` 合成会话中连续两轮压缩，每轮压前一次脚本调用、一个回执。原生压缩后，34,682 字节留尾连同摘要用一次 Read 恢复；50,632 字节、928 行留尾连同更新后的摘要用两次 Read。首、中、尾样本抽查正确，第二轮仅保留一个当前摘要，原待办已关闭，新待办生效。抽查不能证明宿主内部逐字保留所有内容，也不是实际 token 节省量。

两个 Skill 是给模型的操作说明，不能改写宿主的系统消息或原生历史。它们参考 [Pi 1.10 的压缩机制](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/compaction.md)，不保证切点、消息角色、模型输入或回复与 Pi 逐字一致。

## 许可

[MIT](LICENSE)。Pi 衍生部分的版权和许可见 [第三方声明](THIRD_PARTY_NOTICES.md)。
