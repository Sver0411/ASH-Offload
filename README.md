# ASH-Offload

**English** | [简体中文](README.zh-CN.md)

[![Timely Accuracy](https://img.shields.io/badge/Held--Out%20Surge-81.32%25%20vs.%2069.76%25%20Local-16a34a?style=flat-square)](#results)
[![Coverage & Deadline](https://img.shields.io/badge/On--Time%20Coverage-99.98%25%20(%3C%20300%20ms)-0284c7?style=flat-square)](#results)
[![ESP32-S3 Footprint](https://img.shields.io/badge/ESP32--S3%20Controller-616%20B%20%C2%B7%200%20B%20Heap-b9770e?style=flat-square)](#results)
[![Audit](https://img.shields.io/badge/Offline%20Audit-18%2F18%20Checks%20Pass-6c3483?style=flat-square)](#reproduce)
[![License: MIT](https://img.shields.io/badge/License-MIT-475569?style=flat-square)](LICENSE)

**ASH-Offload lets battery-powered edge cameras and MCUs offload hard inference frames over shared, fading links without missing deadlines — combining 2→4→8-bit progressive feature slicing, deadline draft escrow, and safe GPU batching in a `616 B` ESP32-S3 C11 controller.**

[How It Works](#how-it-works) · [Results](#results) · [Reproduce](#reproduce) · [Scope & Hardware Roadmap](#scope--hardware-roadmap)

---

## Why This Matters

Battery-powered edge cameras face an awkward dilemma on shared wireless networks:

- **Running everything locally misses hard scenes.** A tiny on-device model finishes fast (`33 ms`), but accuracy drops sharply (**69.76%**) when frames get blurry, occluded, or unfamiliar.
- **Blindly offloading breaks deadlines and drains battery.** Shipping full raw features over a congested or fading link stalls behind queues — leaving the edge GPU idle or returning answers long after the `300 ms` deadline has expired (`Always-Edge-Heavy` collapses to **0.24%** timely accuracy!).
- **Partial uploads can vanish mid-flight.** If a wireless link drops out right after an offload grant is issued, naive offload protocols leave the device with no answer at all.

---

## How It Works

ASH-Offload keeps a fast local draft ready while opportunistically using spare airtime and gateway GPU capacity to upgrade accuracy before the deadline:

- **Send detail in stages (2 → 4 → 8 bits).** Starts with a compact 2-bit quantized feature prefix and upgrades to 4 or 8 bits only when the link, energy cap, and remaining deadline allow.
- **Keep a deadline draft in escrow.** Reserves room in the device's error budget for its local answer; if the link fades, feedback drops, or the remote reply runs out of time, the escrowed draft commits cleanly before the `300 ms` cutoff.
- **Batch GPU work without starving other devices.** Groups compatible feature tensors on the gateway only when batching leaves every other ready frame enough slack to meet its deadline, governed by rotating 16-byte single-use grants.
- **Fits inside `616 B` on ESP32-S3 with zero heap.** Cross-compiles cleanly to Xtensa ESP32-S3 (`616 B` declared controller + stack bound, **0 B** runtime heap) and matches the Python reference with **0 mismatches** across a live 16-node compiled Unix-socket IPC fixture.

```mermaid
flowchart LR
    A["Edge Camera / MCU<br/>(616 B C11 Controller)"] -->|"1. Fast Local Draft<br/>Held in Escrow"| B["Deadline Draft Escrow<br/>(Guaranteed Fallback)"]
    A -->|"2. Progressive 2→4→8-bit<br/>Feature Slices"| C["Shared Wireless Link<br/>(16 B Rotating Grants)"]
    C -->|"3. Safe Tensor Batching"| D["Edge GPU Gateway<br/>(Fast + Heavy Pools)"]
    D -->|"4. Upgraded Answer<br/>(< 300 ms)"| E["On-Time Output<br/>(81.32% Timely Correct)"]
    B -.->|"Link Outage / Timeout"| E
```

![Timely accuracy, device energy and charged bytes during the held-out surge](assets/rescue_surge.png)

---

## Results

Audited across **15,593 held-out surge frames** (shared link, `300 ms` deadline, `11 mJ` energy cap, `2,000 B` wire cap per offer), **66 adaptive witness worlds**, and a live **16-node + gateway compiled IPC fixture** (**18/18** audit checks passing):

| Benchmark | ASH-Offload | Comparison & Context |
|---|---|---|
| **Held-out surge timely accuracy** | **81.32%** timely correct · **99.98%** coverage | **+11.56 pp** over `Always-Local` (**69.76%**, Holm `p = 9.37e-5`) and **+4.78 pp** over the deployment-baseline LP (**76.54%**) |
| **Tail latency & resource caps** | **296.6 ms** P99 (`< 300 ms`) · **10.87 mJ** · **1,559 B/offer** | Within `0.15 pp` of the full causal LP (**81.47%**); stretch endpoint against the development-fitted full mixture noted in [REPORT.md](results/REPORT.md) |
| **Adaptive 12-device witness (66 worlds)** | **66/66** worlds finished by **287.8 ms** (`12.2 ms` slack) | Strict gain over one-shot & singleton bounds under implemented grants and service |
| **Fault & outage survival** | **100%** atomic idempotent settlement & local fallback | Survives permanent post-grant outage, duplicate/missing feedback, and retired-ID wraparound |
| **Embedded C11 & live 16-node IPC** | **616 B** ESP32-S3 Xtensa profile · **0 B** heap allocs | **0** parity mismatches across `17` compiled processes & `10,080` native replay cells |

![Deployment and full causal frontiers across terminal P99 limits](assets/rescue_hull.png)

![Timely correctness as shared-link device demand grows from 1 to 96 devices](assets/rescue_scaling.png)

Full tables, risk-guarded operating points (`Rescue-Risk10`), stress regimes (`permanent isolation`, `confident label shift`), and exact LP mixture weights are archived in [results/REPORT.md](results/REPORT.md).

---

## Reproduce

Requires **Python 3.13**, **Make**, **C11 / C++17 compilers**, and the **ESP32-S3 Xtensa toolchain** (set `ESP32S3_CC` if installed in a custom path):

```sh
python3.13 -m venv .venv
.venv/bin/python3 -m pip install -r requirements.txt
.venv/bin/python3 scripts/audit_all.py
```

| Path | Contents |
|---|---|
| `native/` | Zero-allocation C11 edge controller, ESP32-S3 Xtensa build target, and compiled 16-node Unix-socket IPC fixture ([native/README.md](native/README.md)) |
| `experiments/` | Shared-link progressive offload simulator, escrow ledger, GPU batching, and full comparator baselines |
| `scripts/` | 18-step end-to-end auditor ([audit_all.py](scripts/audit_all.py)), fault/outage/witness verifiers, and matplotlib chart builders |
| `docs/` & `results/` | Evaluation protocol ([FINAL_EVALUATION.md](docs/FINAL_EVALUATION.md)), calibration scope ([CALIBRATION.md](docs/CALIBRATION.md)), full report ([REPORT.md](results/REPORT.md)), [audit_manifest.json](results/audit_manifest.json), and [SHA256SUMS](results/SHA256SUMS) |

---

## Scope & Hardware Roadmap

All synthetic shared-link replays, formal witness worlds, fault/outage tests, compiled 16-node Unix-socket IPC parity checks, and ESP32-S3 Xtensa cross-compilations (`616 B`) are fully verified in this release. Physical bench trials measuring live ESP32-S3 runtime memory, over-the-air radio retries, real GPU tensor batching latency, and synchronized power draw are documented in [docs/CALIBRATION.md](docs/CALIBRATION.md) and [results/native_evidence.json](results/native_evidence.json).

---

## License & Research Stack

Released under the [MIT License](LICENSE).

Part of a 4-layer AIoT & CPS research stack: **L1** [ShiftProof-CSI](https://github.com/Sver0411/ShiftProof-CSI) · [SensorTrust](https://github.com/Sver0411/SensorTrust) | **L2** [TAIS](https://github.com/Sver0411/TAIS) · [AdaptiveSense](https://github.com/Sver0411/AdaptiveSense) | **L3** [PQ-Slipstream](https://github.com/Sver0411/PQ-Slipstream) · [IoT-MPQUIC-Scheduler](https://github.com/Sver0411/IoT-MPQUIC-Scheduler) · [NetAdapt-IoT](https://github.com/Sver0411/NetAdapt-IoT) · [sqrtw-aoi-csit-artifacts](https://github.com/Sver0411/sqrtw-aoi-csit-artifacts) | **L4** **ASH-Offload** · [SafeAge-ROS2](https://github.com/Sver0411/SafeAge-ROS2) · [AgriTinyVision](https://github.com/Sver0411/AgriTinyVision) · [EdgeFaultLab](https://github.com/Sver0411/EdgeFaultLab)
