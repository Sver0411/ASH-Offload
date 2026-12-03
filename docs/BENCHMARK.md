# Historical paired benchmark and shared workload

The final rescue release uses this workload and retains the original paired evaluation as a regression. [Confirmatory protocol](FINAL_EVALUATION.md) · [Final report](../results/REPORT.md)

The primary question is whether progressively acquired information can pay for its extra transmissions and model evaluations during a sudden difficulty surge. Every attempted task appears in the denominator. The release compares one candidate and eight fixed baselines on 24 paired seeds in each of four regimes. The common baseline fingerprint covers 768 baseline runs. [Reference profile and fingerprint](CALIBRATION.md) · [Run configuration](../results/benchmark_config.json)

## Shared workload

Each seed supplies one immutable arrival stream per device, a shared radio trace, and the local and three codec-dependent potential predictions for each frame. A natural-number seed and a fixed scenario identifier select independent random streams for the radio, per-device arrivals and images. Increasing fan-in preserves the earlier devices' streams. The trace generator, accuracy process, baseline action menus and baseline feedback rules originate in the reference benchmark. [Generator](../experiments/profiles.py) · [Baseline simulator](../experiments/baselines.py)

A run admits arrivals over 450 slots of 100 ms. It drains all jobs from that observation window. At most one frame per device arrives in each slot. Nominal arrival probability is 0.085, with a uniform within-slot arrival time. Every frame pays a 33 ms serialized MCU extraction and 8,712 µJ of device energy. A timely prediction must arrive within 300 ms of the original arrival.

| Regime | Devices | Arrival, image and radio changes |
|---|---:|---|
| Nominal | 12 | Hard-image probability 0.14 and 10.2 expected arrivals/s across the fleet. |
| Surge | 12 | Slots 150–299 raise arrival probability to 0.19 and hard-image probability to 0.83. Both revert at slot 300. |
| Fade | 12 | Good-to-bad and bad-to-good radio transition probabilities both become 0.16. In the middle third, available radio quanta are divided by three and the hard-image fraction rises to 0.83. |
| High fan-in | 48 | The first two slots of every 25-slot cycle raise each arrival probability to 0.45 and spread arrivals over only the first 10 ms. The middle third uses the same difficulty shift as surge. |

The ordinary radio starts good before its first transition, enters a fade with probability 0.035 per slot and recovers with probability 0.32. Good slots supply 70–108 uniformly sampled 256-byte quanta and bad slots supply 8–19. Per-slot available bytes integrate continuously across packet service. The radio uses the predeclared trace’s median delivered capacity during post-window drain. Current slot conditions are visible to a scheduler. The future service integral used to deliver its chosen packet is internal to the simulator.

Each frame has 4,096, 6,144 or 8,192 INT8 elements. The model draws one latent difficulty and common image effects that correlate margins and correctness across tiers. A shared residual at each gateway tier couples outcomes across 2-, 4- and 8-bit reconstructions. Distortion reduces both confidence and correctness at lower precision. These four core regimes use synthetic model outcomes. Separate labeled-image and native measurements are identified in the release report. [Profile assumptions](CALIBRATION.md)

## Progressive decisions

A device first presents its observed local top-two margin. A successful base grant sends the two most significant bits of each feature. A second grant sends the next two bits and a third sends the remaining four. Each grant pays for its own 32-byte header, 400 µs packet construction/control interval and one 36 ms fast-model call. A residual reconstructs the same cumulative 4- or 8-bit precision used by its baseline counterpart. Reaching 8 bits costs three headers and three model calls. The radio stays reserved during packet preparation under this conservative model. An observed prefix can be sent to the 182 ms heavy head at the same precision without another upload. All gateway calls share a single serial FIFO. [Event engine](../experiments/progressive.py)

Every slice charges 300 µJ of setup, 180 µJ of packing for a 2-bit increment or 90 µJ for a 4-bit increment, and transmission at 1.122 W for its active radio time. Active rates are 8 Mbit/s in good slots and 2 Mbit/s in bad slots. Radio capacity over elapsed wall time separately accounts for contention. Camera acquisition, idle power, downlink acknowledgments and gateway energy are outside the device-energy metric.

Each device maintains one local risk ledger and one ledger pooled across its fast-prefix exits. With current observed margin m, eligibility requires the margin floor (162 local, 176 fast) and 80 × debt ≤ 1,000,000 × m. Debt starts at zero. An actually returned local or fast prediction receives a label 200 ms after its terminal decision. The debt update is max(0, debt + 1,000,000 × error − target), with targets 100,000 and 80,000 ppm. A rejected candidate creates no feedback event. Heavy predictions have no early-exit certificate. When no continuing action is worthwhile, an ineligible arm abstains unless the available heavy action is cheaper. Proof constants and coverage conditions apply to the accepted subset. [Delayed feedback bounds](THEORY_AND_PROOFS.md)

The passive reference at a reached head is the cheaper of an eligible immediate exit (or abstention) and the priced heavy action if a prefix is present. For active action cost, let a be the ceiling of transmitted bytes/256, g the fast service in ms, and e the ceiling of incremental device µJ/100. V equals 480. The raw gain d is V times the stop-minus-continuation forecast, less H × g, Z × e, and the positive gain of heavy over immediate retirement if one exists. The index s equals d − Q × a. At a free-radio opportunity one FIFO head per device can compete. The scheduler grants the greatest strictly positive s, breaking equal gains by readiness order and frame ID. Other positive heads wait and are quoted again. Nonpositive heads retire. All presented heads in one scan see a common resource snapshot. The scan costs O(N) per grant opportunity for N devices. Multiple grants can occur per slot. [Integer functions](../experiments/index.py) · [Index and optimization scope](THEORY_AND_PROOFS.md)

For deficit u = 255 − m, the respective eligible stop forecasts at depths 0–3 are 18 + floor(590u/255), 85 + floor(320u/255), 25 + floor(320u/255), and 5 + floor(320u/255). Ineligibility gives stop cost 1,000. The next three slice forecasts start at 105, 35 and 15 plus floor(170u/255). Each adds ceil(0.65 × predicted service ms), four units per predicted late millisecond, and 220 units if the projected next margin fails the current fast gate, capped at 1,000. The respective next-margin estimates are floor((3m + 185)/4), m + 10 and m + 4, capped at 255. The heavy forecast at depths 1–3 starts at 34, 18 or 12 plus floor(55u/255), adds its service and lateness terms, and is also capped at 1,000. These per-mille scores are engineering forecasts. Predicted lateness uses the currently observed radio rate and already committed GPU completion time.

Q and H price radio and GPU reservation work. At each slot boundary, they drain prior backlog by the preceding slot's capacity, then add work committed during that slot. Every selected slice commits its fast GPU service. A heavy fallback commits its own service. Per-device Z updates once per slot to max(0, Z + charged energy units − 110 × local completions). The shared prices and device balances stay fixed between ticks. Beyond the last tick, final prices persist during physical drain. The published end balances include work admitted from the final in-window arrivals.

The scheduler can use its current margin, available actions, device, tensor length, elapsed age, current radio state, observed queue prices and already committed service. It obtains a new prefix’s margin only when the corresponding fast call completes. Replacing a selected prediction's hidden correctness can affect future decisions only through its delayed audit. Ground-truth fields are read to score a terminal result and keep the audit label. The evaluator's precomputed counterfactual arrays never enter an online action quote. The hindsight comparator has explicit access to all potential outcomes.

## Baselines

| Policy | Behavior |
|---|---|
| Always-Local-MCU | Return the local prediction for every frame, even at low confidence. |
| Always-Edge-Heavy | Send the entire 8-bit representation and evaluate the heavy head. |
| Static-Confidence-Exit | Return an eligible local prediction at fixed floor 162. Otherwise send 4 bits, evaluate fast at fixed floor 176, and use heavy if necessary. |
| Online-Conformal-NoQueue | Use the shared one-shot codec and route menu with adaptive local and fast risk gates. Retain per-device energy debt and set both shared-resource prices to zero. |
| Lyapunov-NoConformal | Use the same priced one-shot menu and fixed margin floors. |
| Greedy-Energy-Min | Return a fixed-floor-qualified local prediction or take the least device-energy codec with a fast-to-heavy cascade. Always-Local already realizes the unconditional immediate energy minimum. |
| Static-Split-50 | Use the shared trace's independent fair coin to select local or 8-bit direct heavy. |
| Hindsight-Oracle | Return a correct local result when possible, else use the smallest correct fast codec, else smallest correct heavy codec. Pay all physical service. If all reachable predictions are wrong, use local. This oracle upper-bounds eventual accuracy. |

The two priced reference baselines retain their original V, gate floors, density forecasts, service and reservation rules. The candidate adds a second radio and GPU opportunity only after its prior result becomes observable. Finite-run overall SLA flags, selective errors and coverages are reported for all policies.

## Statistical estimands and artifacts

- Each row of runs.csv is one policy, regime and seed. Accuracy and timely accuracy divide correct results (eventual or within deadline) by all arrivals. Overall risk is 1 minus eventual accuracy, and overall SLA violation is the indicator that this exceeds 0.10. Abstentions, timeouts and late answers fail the timely-correct objective. A wrong prediction before deadline is timely but contributes zero timely accuracy.
- P50/P95/P99 are the nearest-rank terminal delays for all offered frames. An immediate abstention is a short terminal delay. Coverage counts actual predictions at any tier divided by all arrivals. Local and fast risk count errors divided by that tier’s returned predictions. Pooled early-exit risk combines the local and fast counts inside each seed. Its excess uses their acceptance-weighted 0.10/0.08 target. Zero-denominator risk is missing.
- Device energy is mean modeled mJ per offered frame. Uplink kbps is eight times physically transmitted bytes inside the 45 s window divided by elapsed ms. The evidence also carries eventual bytes, including drain. Mixture frontiers constrain eventual bytes or device energy separately and measure the candidate’s pooled empirical P99.
- Summary statistics average seed-level metrics. Paired differences are candidate minus baseline for a common seed. Each 95% percentile interval uses 8,192 bootstrap resamples of whole seeds. Exact two-sided sign tests discard ties. A single Holm family covers every defined regime/baseline/metric contrast in the primary run. Intervals are marginal. Missing conditional metrics have an explicit effective sample count. [Seed estimates](../results/summary.csv) · [Paired contrasts](../results/paired.csv)
- The frame journal uses one terminal record per offered frame. Progressive jobs' aggregate timing fields span their first and final stages. The separate slice journal gives each selection, transmitted bit depth, current margin, all prices and forecasts, rival surplus, bytes, energy and exact radio/GPU timing. For baselines, the terminal journal's one-shot stage timestamps suffice. Ten-slot trajectories record candidate queue and risk trajectories. The device-tier audit exports every accepted count, error count, peak pending count, debt and finite upper bound. [Frames](../results/evidence.csv.gz) · [Slices](../results/slices.csv.gz) · [Risk audit](../results/audit.csv)

## Capacity boundaries and replication

Development began with a smoke check that included seed 0. It revealed the cost of forcing heavy service to wait for the third fast head. The candidate then allowed direct heavy service at any received prefix and priced likely future fast-gate rejection. Those revisions were checked on separate seeds 9000–9003 before the full four-regime run. Consequently the primary grid includes one previously inspected seed. Every policy is fixed across all released conditions. The native and theoretical checks use the final integer formulas.

A separate sweep runs surge at 1, 2, 4, 8, 12 and 24 devices on seeds 100–107. Its coarse-only ablation uses the same gate, pricing and scheduler with refinement after the base packet disabled, leaving current-prefix heavy available. Two additional 12-device conditions impose permanent isolation or make every local and fast prediction wrong while offering 28.8 heavy-demand frames/s. The latter needs 5.24 seconds of GPU work per second for an all-heavy response. A capacity audit upper-bounds timely heavy answers by the smaller of aggregate deadline-extended GPU and radio service. In isolation, every device must answer locally or incur a missing result. [Sweep](../results/stress_runs.csv) · [Full exploratory frontier grid](../results/stress_frontier.csv)

The exploratory eight-seed four-node surge showed a +3.89 percentage-point eventual and +1.03-point timely advantage over causal baseline mixtures at matched P99 and byte budget. That setting was selected for a fresh 24-seed replication (200–223), covering 5,223 frames. The replication yielded **−2.25 points eventual** (95% interval −4.75 to +1.54) and **−5.43 points timely** (−7.83 to −2.43). Each of the 8,192 bootstrap samples reselects whole paired seeds, computes a new candidate nearest-rank P99 and resource budget, measures every baseline's new tail probability, and reoptimizes the feasible mixture. The finite traces support an existence witness and sensitivity to sample composition. They do not establish a typical low-load advantage. [Held-out counts](../results/four_node_runs.csv) · [Held-out frontier](../results/four_node_replication.json)

To reproduce the primary benchmark, run the first command with CPython 3.13 and the pinned analysis dependencies. Use a separate output directory for a small smoke run. The latter two scripts generate the exploratory and held-out sensitivity tables.

```sh
.venv/bin/python scripts/run_experiments.py --workers 4
.venv/bin/python scripts/run_experiments.py --scenarios surge --seeds 2 --slots 45 --out .build/smoke
.venv/bin/python scripts/stress_sweep.py
.venv/bin/python scripts/confirm_frontier.py
```
