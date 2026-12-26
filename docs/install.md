# 安装 MyCodexToolKit

> 此开发分支的命令仅用于离线验收。候选标签尚未发布，暂勿执行。正式安装请等待版本发布。

请在实际运行 Codex 的环境中打开终端，在自己的账户下复制对应代码框内的一条命令。Windows、WSL 和远端 Linux 通常各有自己的配置目录。SSH 会话需先登录目标机器，在远端执行 Bash 命令。先确认该终端与 Codex 使用同一 `CODEX_HOME`，未设置或为空时会使用当前账户的 `~/.codex`。

准备 Git、Python 3.10 或更高版本，并确保能通过 HTTPS 连接 github.com 和 raw.githubusercontent.com。命令会检查依赖，缺少时只提示，不安装系统软件。无需管理员权限、额外 Python 包、预建目录或手动复制指令。已有 v1.0.x 时也请用这里的命令迁移，让新安装器读取旧清单。

## Windows PowerShell

```powershell
& { $p=Get-Command py,python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1; if (!$p) { throw '请安装 Python 3.10+ https://www.python.org/downloads/' }; $a=@(); if ($p.Name -eq 'py.exe') { $a=@('-3') }; & $p.Source @a -IB -X utf8 -c "import hashlib,sys,urllib.request as u;r,v=sys.argv[1:];b=u.urlopen(r.replace('github.com','raw.githubusercontent.com')+'/'+v+'/scripts/bootstrap.py',timeout=30).read(65536);hashlib.sha256(b).hexdigest()=='625b334d95c2cdf2c05809e8f7f5ef9e42afb91ded875e3b1321959fd34a85c7' or sys.exit('安装入口校验失败');exec(b)" https://github.com/Hongyang-Code/MyCodexToolKit v1.1.0; if ($LASTEXITCODE) { throw '安装未完成，请检查上面的提示' } }
```

## Linux Bash、WSL 和 SSH 远程 Linux

```bash
( command -v python3 >/dev/null || { echo '请用发行版软件包管理器安装 Python 3.10+ 的 python3' >&2; exit 1; }; python3 -IB -X utf8 -c "import hashlib,sys,urllib.request as u;r,v=sys.argv[1:];b=u.urlopen(r.replace('github.com','raw.githubusercontent.com')+'/'+v+'/scripts/bootstrap.py',timeout=30).read(65536);hashlib.sha256(b).hexdigest()=='625b334d95c2cdf2c05809e8f7f5ef9e42afb91ded875e3b1321959fd34a85c7' or sys.exit('安装入口校验失败');exec(b)" https://github.com/Hongyang-Code/MyCodexToolKit v1.1.0 )
```

## 会做哪些修改

1. 用 Python 标准库取得指定标签的 `scripts/bootstrap.py`，与命令内固定的 SHA-256 匹配后才执行。在系统临时目录浅克隆指定版本。检查远端地址、标签指向、发布版本和安装脚本的 SHA-256，再由安装器核验完整发布文件。这里依赖你对仓库和该标签的信任，校验清单本身不提供作者签名。
2. 调用新版本的 `scripts/toolkit.py install`。没有传递强制覆盖选项。遇到自定义规则冲突时，保留原件，先查看安装器给出的差异和备份说明。不要直接手改状态文件。正常退出时清理临时副本。
3. 全局配置就绪后，重新开启 Codex 会话。项目独立副本仅在实际需要个人 Skill 时按授权获取。此次安装不会自动配置项目、拉取各项目的副本或注册可选 Hooks。

如果网络策略阻止 raw.githubusercontent.com，可从可信渠道取得同一标签的完整 Git 检出，在其根目录先运行 `python3 -IB scripts/toolkit.py install --preview`，核对后去掉 `--preview` 安装。Windows 将 `python3` 换为 `py -3`。

如果下载失败，核对网络、代理、Git 的 URL 重写规则和版本标签后重试。Windows 上若 `py -3` 启动失败或打开 Microsoft Store，请安装完整的 Python 3.10+ 运行时并重新打开 PowerShell。Linux 上若发行版提供的 Python 过旧，请使用该发行版支持的较新 Python 3 解释器。
