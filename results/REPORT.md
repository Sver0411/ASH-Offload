# ASH-Offload evaluation

On a held-out synthetic replay of 15,593 offered frames (every input arriving at a device), ASH-Offload delivered **81.32% timely correct predictions** and Always-Local delivered **69.76%**.

- Always-Local: +11.573 pp (95% CI +10.959 to +12.208), Holm-adjusted p = 9.3699e-05.
- Training mixture: -0.158 pp (95% CI -0.460 to +0.165), Holm-adjusted p = 1.

The overall endpoint was **unmet**. At 300 ms, 11 mJ and 2,000 B per offer, the deployment-baseline LP reached 76.54% and the full causal LP reached 81.47%. The gap to the full LP was -0.154 pp fixed and -0.019 pp at candidate-matched limits.

## Common held-out surge

Conditional error divides wrong timely predictions by timely predictions. Prediction P99 assigns late or absent predictions infinite latency. Mean terminal P99 averages the 24 seed quantiles.

| Policy | Timely correct | Coverage | Conditional error | Terminal P99 ms | Prediction P99 ms | Mean terminal P99 ms | mJ/offer | B/offer |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ASH-Offload | 81.32% | 99.98% | 18.67% | 296.552 | 296.713 | 296.339 | 10.8719 | 1558.99 |
| Always-Local | 69.76% | 100.00% | 30.24% | 33.000 | 33.000 | 33.883 | 8.7120 | 0.00 |
| Dual-NoAbstain | 75.94% | 100.00% | 24.06% | 273.318 | 273.318 | 275.130 | 10.1371 | 1069.35 |
| Draft-AdaptiveOneShot | 81.18% | 99.92% | 18.76% | 296.713 | 296.847 | 296.339 | 10.8470 | 1544.23 |
| Draft-FixedPrice | 81.22% | 99.97% | 18.76% | 296.933 | 297.016 | 296.740 | 10.7672 | 1455.45 |
| Draft-Progressive-NoRisk | 81.47% | 100.00% | 18.53% | 296.880 | 296.880 | 296.669 | 10.7698 | 1461.44 |
| Draft-Progressive-Singleton | 81.02% | 99.92% | 18.92% | 296.785 | 296.943 | 296.493 | 10.7652 | 1459.16 |
| Rescue-Risk10 | 35.82% | 39.29% | 8.81% | 297.013 | ∞ | 296.883 | 10.9396 | 1598.54 |
| Rescue-RiskBypass | 81.33% | 100.00% | 18.67% | 296.552 | 296.552 | 296.339 | 10.8719 | 1558.99 |
| Rescue-Singleton | 80.77% | 99.93% | 19.18% | 296.732 | 296.876 | 296.301 | 10.8756 | 1564.88 |
| Rescue-OneShot | 80.91% | 99.94% | 19.03% | 296.405 | 296.620 | 296.011 | 10.8818 | 1571.92 |
| Certified-Local-Only | 9.16% | 10.75% | 14.79% | 33.000 | ∞ | 33.883 | 8.8611 | 33.14 |
| Progressive-Only | 62.61% | 71.24% | 12.11% | 296.732 | ∞ | 296.301 | 10.8756 | 1564.88 |
| Batching-Only | 63.12% | 71.42% | 11.62% | 296.555 | ∞ | 296.163 | 10.8853 | 1572.86 |
| Progressive+Batch | 62.96% | 71.38% | 11.80% | 296.552 | ∞ | 296.339 | 10.8719 | 1558.99 |
| Online-Policy-Switch | 75.01% | 99.60% | 24.69% | 278.172 | 286.983 | 276.107 | 9.3472 | 405.26 |
| Earlier progressive controller | 55.47% | 68.04% | 18.47% | 456.531 | ∞ | 458.904 | 11.5281 | 1744.35 |
| Always-Edge-Tier1 | 81.06% | 91.39% | 11.31% | 370.418 | ∞ | 362.648 | 17.4854 | 6052.61 |
| Always-Edge-Heavy | 0.24% | 0.24% | 0.00% | 72076.586 | ∞ | 68681.895 | 17.4854 | 6052.61 |
| Online-Conformal-NoQueue | 40.07% | 47.78% | 16.15% | 20297.838 | ∞ | 18235.546 | 12.1258 | 2493.73 |
| Lyapunov-NoConformal | 68.09% | 87.52% | 22.20% | 712.296 | ∞ | 674.342 | 11.0239 | 1646.64 |
| Queue-Only | 68.09% | 87.52% | 22.20% | 712.296 | ∞ | 674.342 | 11.0239 | 1646.64 |
| Static-Confidence-Exit | 63.32% | 83.91% | 24.53% | 5278.794 | ∞ | 4269.407 | 9.7756 | 673.44 |
| Hindsight oracle | 96.01% | 96.29% | 0.29% | 471.744 | ∞ | 462.212 | 9.6697 | 548.67 |
| Greedy-Energy-Min | 61.89% | 82.30% | 24.80% | 7935.930 | ∞ | 6600.683 | 9.3144 | 342.86 |
| Static-Split-50 | 36.72% | 51.97% | 29.36% | 19412.555 | ∞ | 15918.353 | 13.2399 | 3051.55 |
| Always-Edge-Tier1-Guard10 | 32.26% | 34.89% | 7.55% | 300.000 | ∞ | 300.000 | 17.4854 | 6052.61 |
| Queue-Only-Guard10 | 20.80% | 23.22% | 10.41% | 525.518 | ∞ | 510.701 | 11.0239 | 1646.64 |

ASH-Offload corrected 2,387 local failures and lost 584 locally correct results. Early draft is a score category. The answer may wait while a remote attempt runs.

![Timely coverage and errors across operating points](../assets/rescue_risk.png)

## Mixture weights and resource slack

Each LP mixes whole policies and retains their queue trajectories. The development fit leaves at least 0.1 percentage points of tail slack, 150 µJ and 80 B per offer relative to the release limits.

| Mixture | Weights | Tail slack pp | Energy slack µJ | Wire slack B |
|---|---|---:|---:|---:|
| Full fit on development | Draft-Progressive-NoRisk 100.00% | 1.0000 | 217.664 | 529.519 |
| Full fit on holdout | Draft-Progressive-NoRisk 100.00% | 1.0000 | 230.170 | 538.556 |
| Deployment fit on development | Always-Edge-Tier1 9.82%, Dual-NoAbstain 90.18% | 0.4097 | 150.000 | 436.123 |
| Deployment fit on holdout | Always-Edge-Tier1 9.82%, Dual-NoAbstain 90.18% | 0.5168 | 141.086 | 441.149 |
| Held-out fixed LP | Draft-Progressive-NoRisk 100.00% | 1.0000 | 230.170 | 538.556 |
| Held-out deployment-baselines LP | Always-Edge-Tier1 11.74%, Dual-NoAbstain 88.26% | 0.4224 | 0.000 | 345.471 |
| Held-out matched LP | Rescue-RiskBypass 95.35%, Draft-Progressive-NoRisk 4.65% | 0.0000 | 4.747 | 4.536 |
| Held-out deployment-matched LP | Always-Edge-Tier1 9.41%, Dual-NoAbstain 90.59% | 0.0000 | 43.587 | 20.882 |
| ASH-Offload fixed caps | — | 1.0000 | 128.093 | 441.014 |

![Deployment and full causal frontiers across terminal P99 limits](../assets/rescue_hull.png)

Whole-seed resampling refits both LPs. The descriptive 95% gap intervals are fixed -0.477 to -0.006 pp, matched -0.289 to -0.002 pp, deployment-fixed +4.229 to +5.282 pp, deployment-matched +4.334 to +5.450 pp. The offer-pooled LPs and equal-seed paired contrasts estimate different quantities. [Full grids and endpoint decisions](rescue_frontier.json) · [Paired contrasts](rescue_paired.csv) · [Frozen development fits](evaluation_freeze.json)

## Escrow and coverage

The table sums the per-device bounds in the middle-third offer cohort. Each bound includes starting cash, inherited member reserves and external releases through drain.

| Policy | Branch | Accepted | Wrong | Unresolved | Inherited external reserves | External credit (milli-errors) | Error bound |
|---|---|---:|---:|---:|---:|---:|---:|
| ASH-Offload | deadline draft | 2922 | 1250 | 0 | 26 | 1,832,585 | 2911 |
| ASH-Offload | early draft | 747 | 183 | 0 | 15 | 873,840 | 747 |
| ASH-Offload | fast prefix | 3135 | 589 | 0 | 17 | 1,222,320 | 3032 |
| ASH-Offload | heavy | 1271 | 100 | 0 | 17 | 1,212,000 | 1270 |
| Rescue-Risk10 | deadline draft | 0 | 0 | 0 | 0 | 0 | 0 |
| Rescue-Risk10 | early draft | 503 | 125 | 0 | 12 | 333,700 | 357 |
| Rescue-Risk10 | fast prefix | 828 | 101 | 0 | 10 | 484,000 | 566 |
| Rescue-Risk10 | heavy | 906 | 68 | 0 | 17 | 777,000 | 725 |

Rescue-Risk10 targets 10% with a finite allowance. It observed 8.81% conditional error at 39.29% timely coverage. At 10% error, the LP coverage cuts were infeasible at 77% and infeasible at 80%.

## Workload stress and device service

| Held-out regime | Offers | ASH-Offload timely correct | Always-Local timely correct | ASH-Offload terminal P99 ms |
|---|---:|---:|---:|---:|
| all heavy overload | 31,049 | 17.46% | 0.00% | 297.941 |
| confident label shift | 11,134 | 62.69% | 60.28% | 295.665 |
| digits replay | 10,946 | 82.60% | 64.08% | 295.268 |
| fade | 10,854 | 79.31% | 73.36% | 293.135 |
| high fanin | 59,484 | 77.64% | 74.09% | 292.469 |
| nominal | 11,183 | 90.21% | 81.51% | 293.981 |
| permanent isolation | 11,039 | 83.81% | 81.11% | 288.842 |
| pi5 sensitivity | 11,001 | 87.93% | 81.14% | 247.851 |
| surge | 15,593 | 81.32% | 69.76% | 296.552 |
| zero bandwidth | 11,100 | 82.12% | 82.12% | 33.000 |

The transition begins in the middle third. Isolation persists through the last third, while the label reversal ends after the middle third. Each cell reports timely coverage and conditional error.

| Regime | Policy | Before | Middle third | Last third |
|---|---|---|---|---|
| permanent isolation | ASH-Offload | 100.00% coverage, 10.42% error | 100.00% coverage, 19.16% error | 100.00% coverage, 19.11% error |
| permanent isolation | Rescue-Risk10 | 63.80% coverage, 6.13% error | 19.19% coverage, 9.62% error | 15.74% coverage, 8.25% error |
| confident label shift | ASH-Offload | 100.00% coverage, 10.86% error | 100.00% coverage, 89.55% error | 100.00% coverage, 11.27% error |
| confident label shift | Rescue-Risk10 | 63.45% coverage, 6.31% error | 20.44% coverage, 91.06% error | 2.38% coverage, 7.95% error |

Per device and seed, ASH-Offload used 21–47 grants during the common surge. It used 23,856,336 physical slice bytes of 23,856,336 granted bytes. Device journals include opportunities, charged bytes, accelerator service and losses. Withheld samples carry zero escrow credit.

![Coverage through isolation and label shift](../assets/rescue_stress.png)

![Timely correctness as the number of devices grows](../assets/rescue_scaling.png)

[Frame and device journals](rescue_journal.jsonl.gz) · [Per-seed results](rescue_runs.csv) · [Fault tests and recovery](rescue_faults.json) · [Scaling runs](rescue_scaling.csv) · [Earlier evaluation](HISTORICAL_REPORT.md)

## Executable adaptive witness

All 66 hidden pairs complete 12 timely predictions. The charged calendar uses 15,216 B and 128.484 mJ across 12 offers and ends at 287.816 ms. The expected one-shot upper bound is 683/66 and the singleton bound is 7 under the declared windows and service contract. [Calendars, margins and charges](rescue_witness.json)

## Scope & Hardware Roadmap

The ESP32-S3 Xtensa cross-build reports 616 B for the declared controller profile, including its direct-call stack bound. The compiled socket fixture used 16 node processes and one gateway, with 0 parity mismatches. Native-substituted evidence matches the reference for every policy in every common replay cell. The allocator calibration measured seven transient calls totaling 357 B, and the measured kernel loops registered zero calls and bytes.

Host latency records show per-operation and full-epoch percentiles separately. The physical bench plan covers board memory high water, radio retries and control traffic, mixed-shape GPU service, deadline fallback under overruns, and synchronized current. [Native evidence](native_evidence.json) · [Host kernel timing](native.json) · [Socket timing](rescue_socket_timing.json) · [Sockets](rescue_socket.json)
