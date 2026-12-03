# Earlier progressive controller evaluation

The primary comparison uses the shared 450-slot workloads and 24 paired seeds per regime. Table entries average seed-level estimates. A timely correct answer must arrive within 300 ms. An abstention or a late correct answer contributes zero timely correct answers.

## Performance across regimes

| Regime | Timely correct % | Eventual accuracy % | Early risk % | Early coverage % | P50 / P95 / P99 ms | Deadline miss % | mJ/frame | Uplink kbit/s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Nominal | 84.09 | 86.59 | 12.85 | 90.69 | 33.0 / 289.1 / 375.2 | 3.82 | 10.59 | 96.54 |
| Difficulty surge | 54.64 | 63.60 | 18.72 | 71.41 | 202.6 / 428.3 / 470.6 | 33.19 | 11.55 | 201.36 |
| Wireless fade | 68.32 | 77.62 | 17.09 | 81.11 | 50.1 / 411.8 / 488.4 | 18.07 | 11.75 | 100.77 |
| High fan-in | 43.81 | 57.53 | 18.17 | 69.64 | 34.3 / 446.4 / 486.0 | 45.77 | 9.94 | 326.17 |

Early coverage counts MCU and fast exits as a fraction of all offers. Early risk counts wrong predictions among those exits. The per-device targets are 10% for MCU and 8% for fast exits. Finite per-ledger error allowances matter in these short runs. Each heavy answer contributes to overall accuracy and coverage. [Per-device certificate counts](audit.csv) · [Risk and coverage by cohort](../assets/risk_coverage.svg)

## Difficulty surge

| Policy | Timely correct % | Eventual accuracy % | P99 ms | Miss % | mJ/frame | kbit/s |
|---|---:|---:|---:|---:|---:|---:|
| ASH-Offload-B | 54.64 | 63.60 | 470.62 | 33.19 | 11.55 | 201.36 |
| Always-Local-MCU | 68.90 | 68.90 | 33.91 | 0.00 | 8.71 | 0.00 |
| Always-Edge-Heavy | 0.21 | 95.99 | 71946.76 | 99.79 | 17.92 | 704.85 |
| Static-Confidence-Exit | 61.64 | 77.80 | 5133.67 | 17.75 | 9.80 | 81.01 |
| Online-Conformal-NoQueue | 39.03 | 86.64 | 18833.54 | 53.15 | 12.11 | 287.48 |
| Lyapunov-NoConformal | 66.18 | 76.11 | 748.53 | 14.33 | 11.05 | 192.13 |
| Greedy-Energy-Min | 60.27 | 77.73 | 7734.79 | 19.22 | 9.33 | 40.92 |
| Static-Split-50 | 36.18 | 82.72 | 18026.90 | 48.60 | 13.37 | 356.75 |
| Hindsight-Oracle | 96.99 | 99.68 | 384.10 | 2.69 | 9.64 | 63.32 |

![Surge performance with seed bootstrap intervals](../assets/surge.svg)

## Paired differences during the surge

Each entry subtracts the named baseline from the progressive controller on the same seed and gives the mean with its percentile bootstrap 95% interval. The final column gives the two-sided paired sign-test p-value for timely correctness after Holm correction across the release. The oracle has access to every prediction's correctness before deciding. [All contrasts and adjusted p-values](paired.csv) · [All policy means and intervals](summary.csv)

| Baseline | Timely correct Δ, pp | Eventual accuracy Δ, pp | P99 Δ, ms | Energy Δ, mJ/frame | Timely Holm p |
|---|---:|---:|---:|---:|---:|
| Always-Local-MCU | -14.26 [-15.60, -13.01] | -5.30 [-6.40, -4.24] | +436.71 [+431.20, +442.15] | +2.84 [+2.78, +2.91] | 7.15e-05 |
| Always-Edge-Heavy | +54.43 [+53.00, +55.83] | -32.39 [-33.44, -31.32] | -71476.14 [-73291.06, -69765.89] | -6.37 [-6.58, -6.16] | 7.15e-05 |
| Static-Confidence-Exit | -7.01 [-8.40, -5.78] | -14.21 [-15.19, -13.28] | -4663.06 [-5206.28, -4148.17] | +1.75 [+1.70, +1.81] | 7.15e-05 |
| Online-Conformal-NoQueue | +15.61 [+14.47, +16.73] | -23.05 [-23.97, -22.11] | -18362.93 [-19320.97, -17461.07] | -0.55 [-0.60, -0.50] | 7.15e-05 |
| Lyapunov-NoConformal | -11.54 [-13.06, -10.19] | -12.51 [-13.55, -11.53] | -277.91 [-313.76, -243.20] | +0.51 [+0.44, +0.57] | 7.15e-05 |
| Greedy-Energy-Min | -5.63 [-6.99, -4.44] | -14.14 [-15.16, -13.18] | -7264.17 [-7853.40, -6700.71] | +2.23 [+2.17, +2.28] | 7.15e-05 |
| Static-Split-50 | +18.46 [+16.97, +19.83] | -19.12 [-20.37, -17.91] | -17556.29 [-18668.02, -16520.63] | -1.82 [-1.93, -1.70] | 7.15e-05 |
| Hindsight-Oracle | -42.35 [-43.90, -40.88] | -36.08 [-37.19, -34.99] | +86.52 [+51.65, +118.32] | +1.91 [+1.86, +1.97] | 7.15e-05 |

## Does the progressive controller extend the measured frontier?

Pool the offered frames across all 24 seeds. A trial draws one of the seven deployable baselines before seeing the workload. At the progressive controller's pooled P99, at most 1% of the mixture may finish later. Its average resource use must fit the progressive controller's budget in the indicated column. Each optimization maximizes timely or eventual correctness separately. Enumerating vertices with up to three nonzero weights solves this linear program in exact rational arithmetic. These empirical comparisons use frame-weighted totals. Policies that can switch within a trial form a larger comparator class.

| Regime / window | the progressive controller pooled P99 ms | Timely margin at matched bytes, pp | Timely margin at matched energy, pp | Eventual margin at matched bytes, pp | Eventual margin at matched energy, pp |
|---|---:|---:|---:|---:|---:|
| Nominal | 376.86 | -0.51 | -0.78 | -0.04 | -0.40 |
| Difficulty surge | 470.34 | -14.29 | -14.29 | -6.28 | -6.28 |
| Wireless fade | 488.20 | -5.79 | -5.79 | +1.96 | +1.96 |
| High fan-in | 487.57 | -30.16 | -30.16 | -16.84 | -16.84 |
| Difficulty surge (middle third) | 484.45 | -23.70 | -23.70 | -13.03 | -13.03 |

Positive margins exceed the best feasible mixture on this replay. Negative margins identify a feasible baseline mixture with better accuracy. Bytes include every transmitted header and all radio work during drain. [Exact mixture weights](frontier.json) · [Frontier figure](../assets/frontier.svg)

## Why the primary surge is difficult

The primary surge increases *both* arrival rate and hard-frame fraction. The closed fast gate can require another full GPU pass or a heavy fallback. A locally eligible result may also become unavailable after more delayed incorrect labels arrive. The all-local baseline can return every frame quickly, including confidently wrong frames. Its accuracy and abstention behavior explain how it can beat a selective policy on timely correctness. The conditional separation in the proof uses specified joint timing and information conditions. [Proof and witnesses](../docs/THEORY_AND_PROOFS.md)

The separate load sweep covers lower fan-in, higher fan-in, permanent isolation and an all-heavy overload. The coarse-only ablation uses the same machinery with refinements suppressed. [Load sweep](stress_frontier.csv) · [Four-node replication](four_node_replication.json) · [Benchmark details](../docs/BENCHMARK.md)

The exploratory four-node gain failed to replicate across 24 new seeds. At matched P99 and byte budget, the timely-correct margin was -5.43 pp (paired bootstrap 95% interval -7.83 to -2.43). [Held-out replication](four_node_replication.json)

## Reproducibility

The frame and slice journals expose the terminal answers, grant quotes, per-round energy, and actual service times used in these calculations. The audit reconstructs counts and packet costs, checks for overlapping service, compares common baselines to their reference fingerprint, and checks the deployment kernels against the released candidate decisions. [Frame journal](evidence.csv.gz) · [Slice journal](slices.csv.gz) · [Native replay](native_release.json) · [Audit manifest](audit_manifest.json)

## Gateway scan and MCU footprint

The build measures each compiled pricing and grant scan with preallocated inputs. Transport, model execution and physical service run on separate clocks. [Host timing evidence](native.json)

The Xtensa controller object has 488 B of writable static storage and 5,244 B of code and constants. The compiled profile and symbol check cover the ledger, integer head and streaming packing workspace. Retaining a full tensor for later requests requires caller-owned storage or recomputation. [Memory ownership and stack](../native/README.md)
