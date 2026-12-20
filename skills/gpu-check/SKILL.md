---
name: gpu-check
description: 只读检查 GPU、驱动、CUDA、PyTorch 或 TensorFlow 的可见性与占用，区分沙盒、容器、集群分配和框架问题。用于排查没有 GPU、CUDA 不可用或训练跑在 CPU。
---

# GPU 检查

在实际训练环境中检查。地址或运行位置不明时先读同级 `server-connect/SKILL.md`。涉及服务器和实验先按全局 `guides/experiment.md` 核实范围。此流程不分配资源、安装框架、执行训练、重置驱动或终止进程。申请资源走 `cluster-job/SKILL.md`。

从目标环境调用本 Skill 的 `scripts/gpu.py`，使用训练所用的 Python 解释器和可信依赖。脚本路径相对本 Skill。基础模式只查询 NVIDIA 管理工具和编译器，返回 JSON。仅在需要时加 `--framework torch` 或 `--framework tensorflow`，可分别指定两次。导入框架可能初始化驱动，在已授权的环境内运行。已知上下文用可重复的 `--scope sandbox`、`--scope container`、`--scope cluster` 补充。退出码 0 表示完成采集，具体判断看各字段。

例如用户说“训练显示没有 CUDA，帮我找原因”，在分配到的作业容器内运行 `python scripts/gpu.py --scope cluster --scope container --framework torch`，对照同一节点、同一解释器的分配和设备映射。若只允许在本地沙盒检查，就报告这个范围，避免推断远端状态。

| 证据 | 分析与下一步 |
|---|---|
| `denied`、`sandbox` 或工具缺失 | 可能受权限限制，或命令未加入 PATH。只在授权后对同一目标做外层只读对照，不能据此断言机器没卡。 |
| 容器内不可见或 `runtime_mask_hint` | 对照外层可见性、运行时的设备映射和容器启动配置。`NVIDIA_VISIBLE_DEVICES` 仅为线索，不能单凭它认定映射结果。 |
| 集群环境 | 查调度器中自己作业的资源及当前步骤。没有任务标记只表示尚未证实分配。已分配仍不可见要核实节点、作业步骤和掩码。不要改掩码绕过分配。 |
| `driver_library_mismatch`、`driver_inaccessible`、`nvml_error` | 区分驱动与库版本冲突、驱动服务、权限和容器库映射。外层正常时先查容器。 |
| 管理工具可见但框架不可用 | 对照目标解释器、框架编译后端、`CUDA_VISIBLE_DEVICES` 及运行时兼容性。`nvcc` 只说明编译器版本，缺失时预编译框架仍可能工作。驱动支持的 CUDA 上限也不能代替框架构建版本。 |
| GPU 利用率或计算进程数量非零 | 有活动，不能据此断言归属。`memory.total`、`memory.used`、`memory.free` 分别是总量、已用和空闲显存，单位 MiB，利用率单位 %。已用显存可含缓存，空闲快照不代表有权限。不得结束他人任务。 |
| 需要判断宿主机是否有 GPU | 须核对可信的宿主机硬件清单或管理员记录，包括非 NVIDIA 设备。Linux 可在宿主机用 `lspci -nn` 核对显示控制器，虚拟机只能见到分配给自己的设备。无充分证据统一报告未知。 |

给出确认的可见层级、待核实的原因和最小下一步。修复后在相同环境复查框架的 `available` 和 `count`，不以命令成功代替训练验证。此脚本不检测其他厂商的物理库存，非 NVIDIA 设备需使用对应的官方工具。

参见 [NVIDIA 管理工具](https://docs.nvidia.com/deploy/nvidia-smi/index.html)、[容器设备映射](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/docker-specialized.html)、[Slurm GRES](https://slurm.schedmd.com/gres.html)、[PyTorch](https://docs.pytorch.org/docs/stable/generated/torch.cuda.is_available.html) 和 [TensorFlow](https://www.tensorflow.org/api_docs/python/tf/config/list_physical_devices)。
