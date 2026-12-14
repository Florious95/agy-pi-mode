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
| `~/.gemini/antigravity-cli/skills/` | `pi-compact/` 和 `pi-resume/` |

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

钩子从 CLI 提供的会话记录识别 `CHECKPOINT`，只在会话产物目录保存识别标记，不另存对话。钩子本身不联网，但注入的规则和 Skill 清单会随会话发给模型。请只在可信项目中启用。

## 压缩与恢复

在同一项目、同一会话里，每次发送一条，等上一步完成。无需复制路径或会话 ID。

1. `/pi-compact`：按 Pi 的估算（可见字符数 ÷ 4）从尾部保留约 8,000 token，不拆开工具调用与结果。只把更早的内容整理成结构化摘要。**看到 `[pi:…] 已保存` 后再继续**；若提示无需压缩或原文不全，就停在这一步。
2. `/compact`：由 [Antigravity 原生命令](https://antigravity.google/docs/commands/compact/) 压缩上下文。两个 Skill 都不会替你执行它。
3. `/pi-resume`：核对本会话的检查点，按“摘要 → 保留的近期原文 → 截止点后的新消息”恢复上下文。有多个候选时按标题编号选择；找不到可核对的原文时会报告缺口，不猜最近的文件。

Pi 默认保留 20,000，本项目固定为 8,000。它只用于选切点，不是硬上限，也不代表 Gemini 实际 token 或恢复后的总用量：完整消息或工具组跨线时会超出，数字、中文等密集文本的实际 token 可能明显更多。

检查点写在**工作项目**的 `.pi-compact/`，每个会话一份。除摘要外，能重读的近期原文只记出处和边界，否则可能内嵌对话和完整工具输出。请把这个目录视为私有数据，不要提交或分享。再次压缩时沿用旧摘要，从上次保留的第一条原文起增量更新。旧版按 20,000 保存的检查点照原边界恢复，下次压缩再按 8,000 选切点。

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

在源码目录运行 `python3 -I -B tests/smoke.py`，可用临时用户目录和合成会话记录离线检查安装、更新、卸载及钩子行为，不启动 `agy`。

在 Antigravity CLI 1.5.22 上用对照 Skill 验证过：设置手动调用标记后，普通对话未读到测试描述，显式斜杠命令仍能读到正文。这不是全流程实测或跨版本保证。原生 `CHECKPOINT` 记录格式如有变化，压缩后自动补入规则可能失效。

两个 Skill 是给模型的操作说明，不能改写宿主的系统消息或原生历史。它们参考 [Pi 1.10 的压缩机制](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/docs/compaction.md)，不保证切点、消息角色、模型输入或回复与 Pi 逐字一致。

## 许可

[MIT](LICENSE)。Pi 衍生部分的版权和许可见 [第三方声明](THIRD_PARTY_NOTICES.md)。
