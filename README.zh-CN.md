# ASH-Offload

[English](README.md) | **简体中文**

[![准时准确率](https://img.shields.io/badge/%E7%95%99%E5%87%BA%E6%B3%A2%E5%B3%B0-81.32%25%20%E5%AF%B9%E6%AF%94%2069.76%25%20%E7%BA%AF%E6%9C%AC%E5%9C%B0-16a34a?style=flat-square)](#核心实测效果)
[![准时覆盖率](https://img.shields.io/badge/%E5%87%86%E6%97%B6%E8%A6%86%E7%9B%96-99.98%25%20(%3C%20300%20ms)-0284c7?style=flat-square)](#核心实测效果)
[![ESP32-S3 体量](https://img.shields.io/badge/ESP32--S3%20%E6%8E%A7%E5%88%B6%E5%99%A8-616%20B%20%C2%B7%200%20B%20%E5%A0%86-b9770e?style=flat-square)](#核心实测效果)
[![离线审计](https://img.shields.io/badge/%E7%A6%BB%E7%BA%BF%E5%AE%A1%E8%AE%A1-18%2F18%20%E9%A1%B9%E9%80%9A%E8%BF%87-6c3483?style=flat-square)](#一键复现)
[![License: MIT](https://img.shields.io/badge/License-MIT-475569?style=flat-square)](LICENSE)

**ASH-Offload 让电池供电的边缘相机和单片机在共享弱网下也能把疑难画面安全卸载到云/边 GPU 提精度，同时绝不错过截止时间——结合 2→4→8 位渐进特征切片、截止期草稿托管与安全 GPU 批处理，ESP32-S3 C11 控制器仅占 `616 B`。**

[工作原理](#工作原理) · [核心实测效果](#核心实测效果) · [一键复现](#一键复现) · [适用边界与硬件路线](#适用边界与硬件路线)

---

## 解决什么问题

共享无线链路上的低功耗边缘相机经常面临两难：

- **全靠本地小模型，遇到难图就识别不准。** 端侧模型算得快（`33 ms`），但在模糊、遮挡或复杂场景下准确率直掉到 **69.76%**。
- **盲目全量上传，一堵车就全超时。** 把完整特征一股脑扔上拥塞或衰落的无线链路，排队卡死后结果返回早就超过 `300 ms` 截止时间（`Always-Edge-Heavy` 准时准确率直接崩到 **0.24%**）。
- **传到一半断网，设备两手空空。** 如果刚拿到上传许可无线就断联，普通卸载协议既等不到远端结果，也交不出本地保底答案。

---

## 工作原理

ASH-Offload 在本地始终备好一份快速草稿，只在链路、电量和时间允许时见缝插针地用边缘 GPU 升级答案：

- **特征分阶段渐进传输（2 → 4 → 8 bit）。** 先发紧凑的 2 位量化特征前缀，链路通畅且截止裕度充足时再追加位宽到 4 位或 8 位，避免一次性堵死信道。
- **本地草稿托管兜底。** 为本地快速结果预留误差预算与托管槽位——一旦断网、丢反馈或远端来不及在 `300 ms` 内返回，本地草稿立刻无缝提交，确保不丢帧、不超时。
- **不饿死邻居的安全 GPU 批处理。** 网关只在确认不影响其他就绪帧按期完成的前提下，把兼容张量合并成批次送进 GPU，并用 16 字节轮换一次性授权严防超支与重放。
- **ESP32-S3 仅占 `616 B` 且零堆分配。** C11 控制器在 ESP32-S3 Xtensa 交叉编译仅占 **`616 B`**（含直接调用栈上界，**0 B** 运行时堆），并在真实编译的 16 节点 Unix 套接字多进程测试中实现 **0** 偏差。

```mermaid
flowchart LR
    A["边缘相机 / 单片机<br/>(616 B C11 控制器)"] -->|"1. 快速本地草稿<br/>写入托管槽位"| B["截止期草稿托管<br/>(断网超时自动兜底)"]
    A -->|"2. 渐进 2→4→8 bit<br/>特征分片上传"| C["共享无线链路<br/>(16 B 轮换一次性授权)"]
    C -->|"3. 安全张量批处理"| D["边缘 GPU 网关<br/>(快/重双计算池)"]
    D -->|"4. 高精度结果回传<br/>(< 300 ms)"| E["准时交付输出<br/>(81.32% 准时准确率)"]
    B -.->|"链路中断 / 临近超时"| E
```

![留出波峰场景下的准时准确率、设备能耗与通信字节对比](assets/rescue_surge.png)

---

## 核心实测效果

在 **15,593 帧留出共享链路波峰回放**（`300 ms` 截止时间、`11 mJ` 能耗上限、`2,000 B` 字节上限）、**66 个自适应见证场景**与 **16 节点 + 网关编译态多进程 IPC 实测**中完成验证（**18/18** 项审计全部通过）：

| 测试项 | ASH-Offload | 对比与说明 |
|---|---|---|
| **留出波峰准时准确率** | **81.32%** 准时正确 · **99.98%** 覆盖率 | 超纯本地 `Always-Local` **+11.56 pp**（**69.76%**，`p = 9.37e-5`），超部署基线线性规划 **+4.78 pp**（**76.54%**） |
| **尾时延与资源合规** | P99 **296.6 ms**（`< 300 ms`）· **10.87 mJ** · **1,559 B/帧** | 逼近全因果线性规划上限（**81.47%**，仅差 `0.15 pp`）；扩展终点对比详见 [REPORT.md](results/REPORT.md) |
| **12 设备 66 场景自适应见证** | **66/66** 全部在 **287.8 ms** 内完成（余量 `12.2 ms`） | 在真实授权与服务约束下严格优于单次上传与单帧上限 |
| **断网与故障韧性** | **100%** 原子幂等结算与断网本地回退 | 通过授权后永久断网、重复/丢失反馈与 Retired-ID 回绕检验 |
| **嵌入式 C11 与 16 节点 IPC** | ESP32-S3 仅 **616 B** · **0 B** 运行时堆分配 | 17 个编译进程与 `10,080` 组原生回放单元 **0** 项偏差 |

![不同 P99 时延截止下的部署基线与全因果前沿对比](assets/rescue_hull.png)

![共享链路并发设备数从 1 扩展到 96 时的准时准确率变化](assets/rescue_scaling.png)

完整对比表、风险受控模式（`Rescue-Risk10`）、极端压力场景（`permanent isolation`、`confident label shift`）及混合策略权重详见 [results/REPORT.md](results/REPORT.md)。

---

## 一键复现

依赖 **Python 3.13**、**Make**、**C11 / C++17 编译器**与 **ESP32-S3 Xtensa 工具链**（自定义路径可通过 `ESP32S3_CC` 指定）：

```sh
python3.13 -m venv .venv
.venv/bin/python3 -m pip install -r requirements.txt
.venv/bin/python3 scripts/audit_all.py
```

| 目录 | 说明 |
|---|---|
| `native/` | 零堆分配 C11 端侧控制器、ESP32-S3 Xtensa 编译目标与 16 节点 Unix 套接字 IPC 测试夹具（[native/README.md](native/README.md)） |
| `experiments/` | 共享链路渐进卸载仿真器、托管账本、GPU 批处理与完整基线对比 |
| `scripts/` | 18 步全量离线审计脚本（[audit_all.py](scripts/audit_all.py)）、断网/见证校验器与 matplotlib 绘图脚本 |
| `docs/` & `results/` | 评测协议（[FINAL_EVALUATION.md](docs/FINAL_EVALUATION.md)）、校准范围（[CALIBRATION.md](docs/CALIBRATION.md)）、完整报告（[REPORT.md](results/REPORT.md)）、[audit_manifest.json](results/audit_manifest.json) 与 [SHA256SUMS](results/SHA256SUMS) |

---

## 适用边界与硬件路线

本仓库已完成全部共享链路回放、自适应见证、断网与故障注入、16 节点编译态 Unix 套接字一致性校验以及 ESP32-S3 Xtensa 交叉编译（`616 B`）。下一步实机台架测试（ESP32-S3 运行时内存、空口无线重传、真实 GPU 批处理时延与同步电流功耗采集）详见 [docs/CALIBRATION.md](docs/CALIBRATION.md) 与 [results/native_evidence.json](results/native_evidence.json)。

---

## 开源协议与研究体系

采用 [MIT License](LICENSE) 开源。

属于四层 AIoT 与 CPS 研究体系的 **L4 · 边缘 AI 与协同卸载层**：**L1** [ShiftProof-CSI](https://github.com/Sver0411/ShiftProof-CSI) · [SensorTrust](https://github.com/Sver0411/SensorTrust) | **L2** [TAIS](https://github.com/Sver0411/TAIS) · [AdaptiveSense](https://github.com/Sver0411/AdaptiveSense) | **L3** [PQ-Slipstream](https://github.com/Sver0411/PQ-Slipstream) · [IoT-MPQUIC-Scheduler](https://github.com/Sver0411/IoT-MPQUIC-Scheduler) · [NetAdapt-IoT](https://github.com/Sver0411/NetAdapt-IoT) · [sqrtw-aoi-csit-artifacts](https://github.com/Sver0411/sqrtw-aoi-csit-artifacts) | **L4** **ASH-Offload** · [SafeAge-ROS2](https://github.com/Sver0411/SafeAge-ROS2) · [AgriTinyVision](https://github.com/Sver0411/AgriTinyVision) · [EdgeFaultLab](https://github.com/Sver0411/EdgeFaultLab)
