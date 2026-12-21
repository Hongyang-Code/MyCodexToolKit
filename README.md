# MyCodexToolKit 1.0.1

一台运行 Codex 的机器装一次指南。每个项目第一次用到个人 Skill 时，才在自己的 `CodexDir/MyCodexToolKit/` 获取独立副本。普通问答、换项目、开启新对话不检查远端更新。Windows、WSL、Linux、远程服务器如使用不同的主目录，分别安装。

## 首次配置

使用 Git 和 Python 3.10+。下文 `python` 代表本机可用的解释器，Linux 可以换成 `python3`，Windows 可以换成 `py -3`。安装器仅使用标准库。确认来源后，在**工具库以外**的任意可写位置用一条命令安装。将 `REPOSITORY_URL` 替换为本仓库 Code 菜单的 HTTPS 地址，不附带凭据。

```sh
python -c "import tempfile,subprocess,sys,pathlib; d=tempfile.TemporaryDirectory(); p=pathlib.Path(d.name)/'kit'; subprocess.run(['git','clone','--depth','1','--branch','v1.0.1','REPOSITORY_URL',str(p)],check=True); subprocess.run([sys.executable,str(p/'scripts/toolkit.py'),'install'],check=True); d.cleanup()"
```

如果已有可信的完整检出，在其根目录用 `python scripts/toolkit.py install --preview` 预览，去掉 `--preview` 安装。使用当前检出内容和 origin，四份指南和管理脚本须与 `release.json` 一致。有本地 Git 镜像时可用 `python scripts/toolkit.py install --repo "<镜像绝对路径>"` 从该镜像安装并记录此来源。校验清单用于发现损坏，下载前仍需确认仓库和版本可信。

管理脚本使用运行环境的 `CODEX_HOME`，未设置时用 `~/.codex`。目录下的 `guides/` 仅安装 [项目](guides/project.md)、[实验](guides/experiment.md)、[知识](guides/knowledge.md)、[Skills](guides/skills.md) 四份指南。`mycodextoolkit/` 保存管理脚本、`state.json` 和发生替换时的备份。`state.json` 的 `repo` 是本机唯一的来源配置。没有写权限时可由管理员安装，或经本人决定使用独立可写的 `CODEX_HOME`，并让启动 Codex 的进程使用同一目录。临时环境销毁后需要重新安装。切换配置目录也会切换 Codex 读取的其他设置。

**启用入口。** 安装器保持 `AGENTS.md` 和 `config.toml` 原样。已经使用全局指令第 9～12 节、能按任务读取上述四份指南的设备无需修改。若设置了非空 `AGENTS.override.md`，先核对它是否包含对应入口。全新设备尚无相应指令时，可在自己的全局指令中一次性加入下段，随后开启新对话。

> 新会话第一次处理项目或切换项目时，先读运行机器 CODEX_HOME（未设置用 ~/.codex）下的 guides/project.md 确定项目和授权范围。涉及服务器和实验先读同目录 experiment.md，跨项目经验复用读 knowledge.md。需要个人工具、创建或修改 AI 工具时先读 skills.md，从本机配置定位仓库，按权限在所属项目独立获取，查索引后只读相关入口。创建或修改工具后执行 privacy-review。只读任务不安装、不下载、不改 Git、不启动实验。缺少指南时说明影响，先用本人确认的仓库 README 完成首次配置，不从同名项目文件猜测全局规则。

## 维护指南

在默认位置更新用下列一条命令。PowerShell 用 `python "$HOME/.codex/mycodextoolkit/toolkit.py" update`，Linux、WSL 用 `python3 ~/.codex/mycodextoolkit/toolkit.py update`。自定义位置用 `"$env:CODEX_HOME/mycodextoolkit/toolkit.py"`（PowerShell）或 `"$CODEX_HOME/mycodextoolkit/toolkit.py"`（Shell）。后文的 `T` 表示这个脚本的完整路径。

| 命令 | 作用 |
|---|---|
| `python T check` | 离线查看版本并逐个读取、核验本机文件 |
| `python T update --preview` | 临时取回默认分支，显示文件差异状态，不写配置目录 |
| `python T update --ref v1.0.1` | 从确认的指定版本升级或补回缺失文件。省略版本时使用远端默认分支 |
| `python T restore 备份编号` | 恢复替换前的本机快照。编号见更新输出或 `mycodextoolkit/backups/` |

内容相同不重写文件。遇到修改先停下来，比较自己的版本与发布内容。要保留自定义内容可以先不升级。确认以发布版本替换时在命令后加 `--replace`，原件仍会备份。恢复也会先留存当前文件。恢复到首次接管前可能移除当时尚不存在的管理脚本。脚本本身丢失时从可信检出重新安装。不要手改来源或校验值来消除报错。写入中遇到可捕获的失败会尝试回滚，只恢复本次确实写入且之后未改动的内容。指南更新不会变动项目副本。

### 从 1.0.0 升级并核对旧项目

1. 每个运行环境各执行一次 `python T update --ref v1.0.1`，随后用 `python T check` 确认。旧版进程不识别新锁，首次升级应避开仍在执行的旧版写操作。若个人指令固定了首次安装版本，建议同步改成 `v1.0.1`。
2. 新管理器即可保护以后的项目操作。对已使用旧版并发初始化的项目，从每个项目根运行 `python T project . --read-only`。若确实缺失排除规则，获准后运行 `python T project . --exclude` 补回，保留项目原版本。已被跟踪或暂存时会停止，请先核对父仓库的暂存内容。
3. 只在需要同步项目内源码时运行 `python T project . --update --ref v1.0.1 --exclude`。项目可分别升级，不用重装或删除已有副本。

### 同时打开多个会话

可以同时初始化同一项目或同一父仓库中的不同子项目。管理器会按项目协调下载和更新，按 Git 公共目录协调排除规则，按配置目录协调全局安装、升级和恢复。排除规则的锁最多等待 30 秒，其他锁最多等待 180 秒。超时会停止该次操作，不抢占锁。进程退出后系统释放锁。保留的空锁文件可供下一次使用，不要手动删除。

Git 项目的锁和下载暂存目录位于 Git 公共目录的 `mycodextoolkit/`，需要和项目位于同一文件系统以便一次移动完成安装。非 Git 项目通过同一系统临时目录协调。Windows 使用 `msvcrt`，Linux 和 WSL 使用 `fcntl`。请在同一运行环境和支持文件锁的本地文件系统中操作同一副本。跨 Windows 与 WSL 同时写入同一挂载目录、网络盘和不遵守本锁的外部编辑器不在互斥保证范围内。

若写入期间遇到断电或强制退出，先运行 `check` 并核对项目状态和备份。新版不会自动清除旧版遗留的 `mycodextoolkit/install.lock` 目录、Git 自身的锁或来历不明的残留文件。

## 从空白项目开始

1. 在空白项目根目录启动 Codex。可以直接说“这个目录是独立项目，本次跳过文档管理。请按个人工具库的 server-connect 查看当前环境。允许首次获取副本和补充本地 Git 排除规则。只查本机，不连接远端、不提交作业。”
2. Codex 按全局指南先用 `python T project . --read-only` 检查。缺少副本且已获上述授权时运行 `python T project . --exclude`。只在所属 Git 的 `info/exclude` 排除该副本，非 Git 项目跳过此步。没有授权时沿用已有排除，无法排除就暂停下载。用户只要求检查时不能临时下载。
3. 打开返回的 `skills/index.json`，按描述匹配。用 `python T project . --read-only --skill server-connect` 得到入口，读取后从项目根运行 `python CodexDir/MyCodexToolKit/skills/server-connect/scripts/probe.py`。检查系统、解释器、工具和所在环境，不能仅凭一个环境变量推断已获得计算节点。
4. 换个新对话说“用个人工具库检查此环境的 GPU 可见性，不分配资源”。确认同一项目后只读复用，选择 `gpu-check`。重开会话不需要重新复制。若未下载且只准读取，说明缺失，按现有能力只读排查。

可在首次获取时加 `--ref v1.0.1` 固定版本。只有明确要求更新该项目时才用 `python T project . --update` 或加 `--ref <新标签>`。仅允许快进，分叉、本地修改、错误来源会中止，保留原工作。确认独立的子项目须从子项目根重新运行。不要对工具库使用 `git add -f`，也不要共用工作树或跨项目链接。项目副本中的 `guides/` 只随仓库分发。

**后来才启用 Git 的项目**在 `git init` 后、第一次 `git add` 前，先获准执行 `python T project . --exclude`。否则父项目可能会记录嵌套仓库的提交指针。已经暂存时管理脚本会停止，请先核对暂存区。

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

在工具库根运行 `python scripts/toolkit.py index --write` 更新索引和发布校验清单，再执行 `python scripts/toolkit.py index`。指南和管理脚本变动时同步检查版本。每个 Skill 文件头按顺序用单行 `name`、`description`。运行 `python -m unittest discover -s tests -v` 测试管理、隐私和服务器工具。安装 `skills/paper-reader/requirements.txt` 中的依赖后，可用 `python tests/run_legacy.py` 运行各迁移模块的测试。测试使用临时镜像与合成材料，不要求连接集群。`news-chaser` 的人工案例见 [验收说明](skills/news-chaser/tests/acceptance.md)。

修改任何 AI 工具后按 [隐私审查](skills/privacy-review/SKILL.md) 执行。`python skills/privacy-review/scripts/scan.py .` 扫描本地目录，`python skills/privacy-review/scripts/scan.py --staged .` 复查完整暂存快照。检查已有 hooks 设置，愿意在此克隆启用时执行 `git config --local core.hooksPath .githooks`。本地钩子可被跳过。CI 只能在上传后运行，发布前还要人工复核提交内容和提交身份。
