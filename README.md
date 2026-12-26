# MyCodexToolKit

[Windows、Linux、WSL、SSH 一键安装](docs/install.md) · [版本记录](CHANGELOG.md) · [可选启动提示](docs/hooks.md)

MyCodexToolKit 为同一台机器上的 Codex 会话提供项目文档、实验、知识复用和个人工具使用约定。每个运行环境安装一次。项目是否启用文档管理、哪些文档需要维护，由你按项目选择。普通问答不下载个人 Skill，也不自动更新。

## 从哪里开始

1. 在运行 Codex 的机器上确认账户和配置目录。Windows、WSL、Linux、SSH 远端如果使用不同的主目录，分别部署。在本机执行命令不会替远端安装。
2. 按[一键安装说明](docs/install.md)选择 PowerShell 或 Bash。入口会检查 Python 3.10+、Git 和目标版本，在临时目录取回源文件。不会修改系统环境、登录信息、MCP、已有 Skills 或 `config.toml`。
3. 在该环境运行下文的 `check`，确认文件完整，再开启新会话。可选的 [SessionStart 提示](docs/hooks.md)需要另行启用、检查和信任。即使不注册钩子，基础流程也依靠 [Codex 的 AGENTS.md 指令加载机制](https://learn.chatgpt.com/docs/agent-configuration/agents-md)和指南。
4. 第一次提出具体项目任务时，即便只是阅读代码，也应检查是否已经决定过文档管理。未决定时模型应询问 A 启用、B 不启用、C 本次跳过。选 A 后才列出七项，逐项复用、新建或跳过。你可以用自然语言回答。没有回答时，其他可独立完成的工作照常进行，同一会话不重复追问。

明确免问、普通非项目问答和无人值守定时任务不发起问卷。已有决定继续有效，独立子项目单独判断。只读任务可以提问，不能擅自写入选择。只读时即使选择 B，也须另获保存授权才能跨会话记住。损坏记录先核对，不能按空白项目覆盖。详见[项目指南](guides/project.md)。

### 安装到哪里

优先选择实际运行进程的 `CODEX_HOME`。未设置或为空时用当前账户的 `~/.codex`。使用可写的规范绝对路径，不依赖链接。首次安装后的托管文件如下。

```text
CODEX_HOME/
├── AGENTS.md
├── guides/
│   ├── project.md
│   ├── experiment.md
│   ├── knowledge.md
│   └── skills.md
└── mycodextoolkit/
    ├── toolkit.py
    ├── session_hook.py
    ├── state.json
    └── config.lock
```

安装器生成 `state.json`，记录来源、版本、文件校验值及恢复信息。内容相同不重写。只在替换原件前创建 `mycodextoolkit/backups/` 下的快照。个人指令、备份和本机状态请留在本机。可选钩子不会默认写入 `hooks.json`。每个项目首次需要个人 Skill 时，再按授权获取独立副本。

## 维护、迁移与恢复

以下简写仅在当前终端有效，按平台选一行执行。Windows 没有 `py` 时可将 `py -3` 换成已确认的 `python`。

**Bash**

```bash
mycodextoolkit() { python3 -IB -X utf8 "${CODEX_HOME:-$HOME/.codex}/mycodextoolkit/toolkit.py" "$@"; }
```

**PowerShell**

```powershell
function mycodextoolkit { $c = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }; py -3 -IB -X utf8 (Join-Path $c 'mycodextoolkit/toolkit.py') @args }
```

| 操作 | 两种终端均可使用 | 作用 |
|---|---|---|
| 查看 | `mycodextoolkit status` | 离线列出版本、备份编号、缺失或变动的文件 |
| 检查 | `mycodextoolkit check` | 离线校验安装记录、实际文件和全局覆盖指令 |
| 预览更新 | `mycodextoolkit update --preview` | 临时获取配置来源的默认分支，只报告变化 |
| 更新 | `mycodextoolkit update` | 仅在明确要求时执行。使用 `--ref` 加已核实的发布标签可锁定版本，建议预览也加相同参数 |
| 补回缺失文件 | `mycodextoolkit repair --preview`、`mycodextoolkit repair` | 从安装记录对应的原版本补回缺失内容，不升级、不覆盖手改文件 |
| 恢复历史快照 | `mycodextoolkit restore 备份编号` | 用 `status` 列出的实际编号。先保存当前快照，恢复前请核对时间和内容 |
| 中断后处理 | `mycodextoolkit recover` | 按写入前后的摘要识别已完成操作或回滚半成品。发现新的编辑即停止 |
| 卸载 | `mycodextoolkit uninstall --preview`、`mycodextoolkit uninstall` | 先停用可选钩子。还原接管前的用户文件，移除未改动的托管文件，保留备份、锁、其他配置和项目副本 |

- **从 1.0.x 迁移**。旧安装器严格核对原来的五个文件，不能用旧脚本的 `update` 接收扩展清单。等旧版写操作结束后，直接重跑新版本一键命令。新安装器识别原状态、核验本地修改、备份并迁移。无需卸载旧版或重建项目配置。原来源为本地镜像时，保留镜像路径并在可信新检出中用 `python scripts/toolkit.py install --repo` 加原镜像绝对路径。不要手改校验值。
- **保护已有指令**。未设置、空白、与发布内容一致或仅含原有英文简体中文要求且模板已涵盖时自动处理。非空 `AGENTS.override.md` 会遮蔽全局指令，安装停止并保留原件。遇到完整旧版、个人偏好或手改文件，程序给出变化的文件名和行号范围，不将私人正文输出到安装日志。
- **比较后合并**。在可信标签的检出根目录先运行 `python scripts/toolkit.py install --preview`。在本机对照 `templates/AGENTS.md` 与个人文件，核实冲突和重复段落。仅首次接管且确认两者兼容时用 `python scripts/toolkit.py install --append-agents` 保留原文并追加模板。旧版长指令有重叠时，应先备份、去重并只保留兼容的个人部分。升级中发现已托管指令有手改时先保存差异、比较并人工处理。安装或更新的 `--replace` 不能覆盖有冲突的全局指令，其他文件明确确认备份替换后才用它。
- **恢复注意事项**。旧快照可能包含旧版管理程序，甚至恢复到没有管理程序的状态。管理程序缺失时，可从可信完整检出运行 `python scripts/toolkit.py` 加相同子命令，或重新执行原版本一键安装。配置损坏先核对原件和备份，确认用指定快照替换时才给 `restore` 添加 `--replace`。对应脚本发生切换前先停用注册的钩子。需要管理员权限时请联系管理员，不要把私人配置切换到其他账户。
- **已有项目**。只有需要个人工具时检查 `mycodextoolkit project . --read-only`。如果此前缺少排除规则，获准后用 `mycodextoolkit project . --exclude` 补回。确认需要更新该项目才用 `mycodextoolkit project . --update --exclude`。不要强制暂存项目副本。

### 同时打开多个会话

可以同时初始化同一项目或同一父仓库中的不同子项目。管理器会按项目协调下载和更新，按 Git 公共目录协调排除规则，按配置目录协调全局安装、升级和恢复。排除规则的锁最多等待 30 秒，其他锁最多等待 180 秒。超时会停止该次操作，不抢占锁。进程退出后系统释放锁。保留的空锁文件可供下一次使用，不要手动删除。

Git 项目的锁和下载暂存目录位于 Git 公共目录的 `mycodextoolkit/`，需要和项目位于同一文件系统以便一次移动完成安装。非 Git 项目通过同一系统临时目录协调。Windows 使用 `msvcrt`，Linux 和 WSL 使用 `fcntl`。请在同一运行环境和支持文件锁的本地文件系统中操作同一副本。跨 Windows 与 WSL 同时写入同一挂载目录、网络盘和不遵守本锁的外部编辑器不在互斥保证范围内。

若写入期间遇到断电或强制退出，先运行 `check`。报告写入中断时，按上表用 `recover` 处理。新版不会自动清除旧版遗留的 `mycodextoolkit/install.lock` 目录、Git 自身的锁或来历不明的残留文件。

## 从空白项目开始

1. 在空白项目根目录启动 Codex。可以直接说“这个目录是独立项目，本次跳过文档管理。请按个人工具库的 server-connect 查看当前环境。允许首次获取副本和补充本地 Git 排除规则。只查本机，不连接远端、不提交作业。”
2. Codex 按全局指南先用 `mycodextoolkit project . --read-only` 检查。缺少副本且已获上述授权时运行 `mycodextoolkit project . --exclude`。只在所属 Git 的 `info/exclude` 排除该副本，非 Git 项目跳过此步。没有授权时沿用已有排除，无法排除就暂停下载。用户只要求检查时不能临时下载。
3. 打开返回的 `skills/index.json`，按描述匹配。用 `mycodextoolkit project . --read-only --skill server-connect` 得到入口，读取后从项目根运行 `python CodexDir/MyCodexToolKit/skills/server-connect/scripts/probe.py`。检查系统、解释器、工具和所在环境，不能仅凭一个环境变量推断已获得计算节点。
4. 换个新对话说“用个人工具库检查此环境的 GPU 可见性，不分配资源”。确认同一项目后只读复用，选择 `gpu-check`。重开会话不需要重新复制。若未下载且只准读取，说明缺失，按现有能力只读排查。

首次获取默认使用全局管理器安装版本对应的标签。也可用 `--ref` 指定已核实的发布标签。只有明确要求更新该项目时才用 `mycodextoolkit project . --update` 或加 `--ref <新标签>`。仅允许快进，分叉、本地修改、错误来源会中止，保留原工作。确认独立的子项目须从子项目根重新运行。不要对工具库使用 `git add -f`，也不要共用工作树或跨项目链接。项目副本中的 `guides/` 只随仓库分发。

**后来才启用 Git 的项目**在 `git init` 后、第一次 `git add` 前，先获准执行 `mycodextoolkit project . --exclude`。否则父项目可能会记录嵌套仓库的提交指针。已经暂存时管理脚本会停止，请先核对暂存区。

## 技能选择

| 请求 | Skill |
|---|---|
| 我现在在哪个环境，能不能连接指定别名 | [server-connect](skills/server-connect/SKILL.md) |
| 为什么训练看不到 GPU，还剩多少显存 | [gpu-check](skills/gpu-check/SKILL.md) |
| 预览资源申请、查日志、掉线后核对任务 | [cluster-job](skills/cluster-job/SKILL.md) |
| 创建或维护 Skill 并复核隐私 | [MetaSkill](skills/metaskill/SKILL.md) |
| 查哪些内容可能在本地保存或被同步 | [privacy-review](skills/privacy-review/SKILL.md) |
| 改善可读性，保持原意 | [text-readable](skills/text-readable/SKILL.md) |
| 精读指定论文并核实证据 | [paper-reader](skills/paper-reader/SKILL.md) |
| 分工审稿、裁决质疑、修订与追踪 | [paper-reviewer](skills/paper-reviewer/SKILL.md) |
| 新建或编辑 draw.io 科研图 | [paper-figure](skills/paper-figure/SKILL.md) |
| 准备可编辑幻灯片及逐页检查 | [ppt-maker](skills/ppt-maker/SKILL.md) |
| 按通用规则或自己提供的样文修改学术文段 | [academic-writing](skills/academic-writing/SKILL.md) |
| 梳理研究领域的主干论文与路线 | [research-field-survey](skills/research-field-survey/SKILL.md) |
| 跟踪研究方向近期的新论文 | [research-hotspot-follow](skills/research-hotspot-follow/SKILL.md) |
| 核实新闻并整理简报 | [news-chaser](skills/news-chaser/SKILL.md) |

所有入口采用 [Codex Skill 格式](https://learn.chatgpt.com/docs/build-skills)。项目默认由指南主动读取 [索引](skills/index.json)。自定义的存放路径通常不会出现在 `$` 菜单中。可用 `python tests/codex_discovery.py` 在临时目录对照测试默认路径、[App Server 额外根参数](https://learn.chatgpt.com/docs/app-server)和标准 `.agents/skills` 路径。该测试不向用户目录安装技能。`agents/` 中的审稿角色供支持子智能体的宿主按需使用，未自动注册。没有实际分工时不能声称完成独立审稿。

在 Windows 的 Codex CLI 0.160.1 上，用 App Server 的 `skills/list` 实测，默认项目副本和额外根参数两组均发现 0/14，标准路径对照组发现 14/14。这个结果只代表该版本的列表查询，不代表对话中的模型必然选择某个 Skill。

整库保留共享脚本、[输出保护约定](shared/outputs.md)与[外置 CCF 查询方法](shared/references/ccf/README.md)。不分发私人写作语料、服务器配置、参考目录数据或科研产物。论文导图依赖 Pillow，原生科研图渲染需要 draw.io，幻灯片制作需要相应的宿主工具。服务器连接复用仓库外已有的 OpenSSH 别名。自动作业管理适用于 POSIX 目标上的 Slurm 单作业和获准的 tmux，其他平台按站点流程操作。

## 开发与验收

参见[验证说明](docs/validation.md)和[版本记录](CHANGELOG.md)。

在工具库根运行 `python scripts/toolkit.py index --write` 更新索引和发布校验清单，再执行 `python scripts/toolkit.py index`。全局模板、指南和管理脚本变动时同步检查版本。配套标签与安装命令须匹配管理脚本的 VERSION。更改启动脚本后重新计算安装入口的 SHA-256。每个 Skill 文件头按顺序用单行 `name`、`description`。运行 `python -m unittest discover -s tests -v` 测试管理、隐私和服务器工具。安装 `skills/paper-reader/requirements.txt` 中的依赖后，可用 `python tests/run_legacy.py` 运行各迁移模块的测试。测试使用临时镜像与合成材料，不要求连接集群。`news-chaser` 的人工案例见 [验收说明](skills/news-chaser/tests/acceptance.md)。

修改任何 AI 工具后按 [隐私审查](skills/privacy-review/SKILL.md) 执行。`python skills/privacy-review/scripts/scan.py .` 扫描本地目录，`python skills/privacy-review/scripts/scan.py --staged .` 复查完整暂存快照。检查已有 hooks 设置，愿意在此克隆启用时执行 `git config --local core.hooksPath .githooks`。本地钩子可被跳过。CI 只能在上传后运行，发布前还要人工复核提交内容和提交身份。
