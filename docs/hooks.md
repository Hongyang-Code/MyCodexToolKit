# 可选的会话启动提示

全局安装只放置 `mycodextoolkit/session_hook.py`。使用 [Codex Hooks](https://learn.chatgpt.com/docs/hooks) 的设备可以另行注册它。无需在每条消息里指定 Skill 或输入固定提示词。未启用时，模型仍应遵循全局指令和项目指南。

## 启用和停用

在运行 Codex 的账户下操作。先核对全局安装和脚本来源，使用长期保留的 Python 3.10+ 环境。命令会把本机解释器和已安装脚本的绝对路径写入本机配置。不要把该配置复制到其他用户或设备。以下示例中，把最后的 `enable` 换成 `status` 可只读检查注册，换成 `disable` 可撤销注册。

**Bash**，包括 Linux、WSL 及登录 SSH 后的远程 Linux

```bash
python3 -IB "${CODEX_HOME:-$HOME/.codex}/mycodextoolkit/session_hook.py" enable
```

**Windows PowerShell**

```powershell
$c = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
py -3 -IB (Join-Path $c 'mycodextoolkit/session_hook.py') enable
```

Windows 没有 `py` 启动器时可用 `python` 代替 `py -3`。生成的命令按 Windows PowerShell 或类 Unix 的 POSIX shell 编写，特殊 shell 应先核对兼容性。解释器路径变动前，用原解释器执行 `disable`。恢复到不含会话脚本的旧版本或卸载前，也应先停用。

**注册后还需用户审查。** 重新打开客户端，按提示检查来源、解释器和命令。在 CLI 执行 `/hooks`，或在支持的桌面版本进入 Hooks 设置，确认信任后再开新对话。脚本不会代你授权。注册状态不反映禁用策略、信任或实际执行情况。更新代码后要再次检查脚本，即使命令文本没有变。

## 执行范围

- 启用时在 `$CODEX_HOME/hooks.json` 添加一个独立的 `SessionStart` 组。保留原有事件、命令和组内顺序，可能重新排版 JSON。修改前将旧文件按内容摘要备份到 `mycodextoolkit/hook-backups/`。备份仅供本机核对，可能含其他工具的私有配置，切勿公开。
- 使用与管理程序相同的配置锁。重复启用同一条目不会重写。配置损坏、路径为链接、条目重复或手动改动时，先人工核对再操作。停用只移除完整匹配的条目。仅当文件完全等于工具新建的独立配置时才随之移除。不会修改 `config.toml`、项目或其他来源的 Hooks。若还在其他来源配置了相同命令，Codex 可能运行多次。
- 当客户端调用已信任的命令时，脚本处理 `startup` 和 `clear`。为减少重复提醒，跳过恢复、压缩和分叉。仅在当前工作目录和有限的上级目录查看 `CodexDir/.project-context.json` 的文件类型，最多检查 8 层，遇到 Git 根即停。没有向下扫描、联网、执行项目脚本或读取项目文本。脚本设置 2 秒的钩子超时。
- 脚本只通过 `additionalContext` 传入固定文字，提示发现候选、附近未见或无法确认。**模型需根据首条任务核实真实项目、有效配置和历史选择**。初次只读任务同样需要询问，明确免问、非项目问答和无人值守任务除外。是否提供交互选项、何时询问、未回答时继续原任务及切换项目时重查，都依赖宿主能力和模型执行。钩子不创建配置，不授予写权限，也不能保证弹出问卷。
- [官方 Hooks 文档](https://learn.chatgpt.com/docs/hooks)说明信任和策略限制。CLI 和本地桌面端应以当前版本实际显示为准，[更新记录](https://learn.chatgpt.com/docs/changelog)在桌面版本 26.506 记载了钩子信任审查。通过[桌面 SSH 远程项目](https://learn.chatgpt.com/docs/remote-connections)工作时，先核对远端运行账户和配置目录，再在该环境验证客户端支持。云端编排不支持此用户级命令钩子。禁用 Hooks、组织策略仅允许运维管理的 Hooks、客户端未支持该事件时，使用全局指令和指南。

## 验证边界

运行 `python -m unittest discover -s tests -p test_session_hook.py -v` 可在临时目录检查注册保护和事件输出。Linux 的 Codex CLI 0.178.0 独立探测中，临时配置的 `app-server` 通过 `hooks/list` 发现用户级 `sessionStart`，返回 `enabled=true`、`trustStatus=untrusted` 和零项配置错误。本次探测未授权运行钩子，也没有调用模型。Windows、桌面端和远程客户端的实际信任与执行仍需分别验证。
