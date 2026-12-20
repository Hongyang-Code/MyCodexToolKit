---
name: paper-figure
description: 根据自然语言、论文材料、截图或已有 draw.io 文件新建和局部修改可编辑科研图，检查科学关系、布局、连接及预览。完整幻灯片用 ppt-maker。
---

# paper-figure

需要原始说明或获准使用的文件。核心工具使用 Python 3.10+ 标准库，原生渲染需 draw.io Desktop，PDF 与图像读取依赖见 pyproject.toml。缺少相应工具时记录未执行项。

> 例如，把输入经过两个并行模块再合并的过程画成可编辑的 draw.io 图，并检查连接关系。

说明和脚本路径相对本 Skill。只读任务仅在对话中交付。写入前按[保存约定](../../shared/outputs.md)核对实际路径、链接、Git 跟踪和排除状态，仅在获准后单独排除输出目录。下文的工作区、inputs/、outputs/ 和缓存位于本项目的 `CodexDir/outputs/<任务编号>/` 下。正式产物按用户和项目约定交付，不写回工具库。

读取本目录 agent.md，按当前阶段读取 prompts/，执行 tools-contract.md 与 state-spec.md。这是 Codex 宿主适配入口；平台无关行为位于 agent.md。

接收自然语言与已有材料，由当前任务中的宿主 AI 进行真实语义理解、视觉观察和设计评审，调用 run.py 完成确定性工具工作。不得要求用户整理 JSON、节点、端口或坐标。不要把示例图的内容作为默认科学结构。不默认启动子智能体，不自动提交或推送。

运行 `python run.py capabilities` 检查本地能力，再以 `python run.py start <任务简述> --root <工作区输出目录>` 创建任务，不要把密钥、私人原文或病历作为命令行参数。可选材料通过 --material 传入获准的文件。设置 DRAWIO_BIN 选择已安装的 draw.io Desktop。宿主看图、读取及交互能力按真实调用结果记录。依赖缺失时继续可做部分，不能把预览构造或结构测试写成原生编辑验收通过。
