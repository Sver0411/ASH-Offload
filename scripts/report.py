"""Render the paper tables directly from the measured release."""
import csv
import json

from check_release import BASELINES, CANDIDATE, ROOT, SCENARIOS

R = ROOT/"results"
REGIME = {"nominal":"Nominal", "surge":"Difficulty surge", "fade":"Wireless fade","high_fanin":"High fan-in"}


def markdown():
    with (R/"summary.csv").open() as f:
        summary = {(r["scenario"],r["policy"],r["metric"]):r for r in csv.DictReader(f)}
    with (R/"paired.csv").open() as f:
        paired = {(r["scenario"],r["baseline"],r["metric"]):r for r in csv.DictReader(f)}
    def val(s,p,k,scale=1,digits=2):
        return f'{float(summary[s,p,k]["mean"])*scale:.{digits}f}'
    def interval(p,k,scale=1):
        r=paired["surge",p,k]
        return " ".join((f'{float(r["candidate_minus_baseline"])*scale:+.2f}',
                         f'[{float(r["ci_low"])*scale:+.2f}, {float(r["ci_high"])*scale:+.2f}]'))
    lines=["# Earlier progressive controller evaluation","",
           "The primary comparison uses the shared 450-slot workloads and 24 paired seeds per regime. "
           "Table entries average seed-level estimates. A timely correct answer must arrive within 300 ms. "
           "An abstention or a late correct answer contributes zero timely correct answers.","",
           "## Performance across regimes","",
           "| Regime | Timely correct % | Eventual accuracy % | Early risk % | Early coverage % | P50 / P95 / P99 ms | Deadline miss % | mJ/frame | Uplink kbit/s |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for s in SCENARIOS:
        ms=" / ".join(val(s,CANDIDATE,f"p{q}_ms",digits=1) for q in (50,95,99))
        metrics=[val(s,CANDIDATE,k,100) for k in ("timely_accuracy","accuracy","early_exit_risk","early_exit_coverage")]
        cells=[REGIME[s],*metrics,ms,val(s,CANDIDATE,"deadline_miss_rate",100),
               val(s,CANDIDATE,"energy_mj_frame"),val(s,CANDIDATE,"uplink_kbps")]
        lines.append("| "+" | ".join(cells)+" |")
    lines += ["","Early coverage counts MCU and fast exits as a fraction of all offers. Early risk counts wrong predictions among those exits. "
              "The per-device targets are 10% for MCU and 8% for fast exits. Finite per-ledger error allowances matter in these short runs. "
              "Each heavy answer contributes to overall accuracy and coverage. [Per-device certificate counts](audit.csv) · [Risk and coverage by cohort](../assets/risk_coverage.svg)",
              "","## Difficulty surge","",
              "| Policy | Timely correct % | Eventual accuracy % | P99 ms | Miss % | mJ/frame | kbit/s |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for p in (CANDIDATE,*BASELINES):
        cells=[p]+[val("surge",p,k,scale) for k,scale in
                   [("timely_accuracy",100),("accuracy",100),("p99_ms",1),("deadline_miss_rate",100),
                    ("energy_mj_frame",1),("uplink_kbps",1)]]
        lines.append("| "+" | ".join(cells)+" |")
    lines+=["","![Surge performance with seed bootstrap intervals](../assets/surge.svg)","",
            "## Paired differences during the surge","",
            "Each entry subtracts the named baseline from the progressive controller on the same seed and gives the mean with its percentile bootstrap 95% interval. "
            "The final column gives the two-sided paired sign-test p-value for timely correctness after Holm correction across the release. "
            "The oracle has access to every prediction's correctness before deciding. [All contrasts and adjusted p-values](paired.csv) · [All policy means and intervals](summary.csv)","",
            "| Baseline | Timely correct Δ, pp | Eventual accuracy Δ, pp | P99 Δ, ms | Energy Δ, mJ/frame | Timely Holm p |",
            "|---|---:|---:|---:|---:|---:|"]
    for p in BASELINES:
        cells=[p,interval(p,"timely_accuracy",100),interval(p,"accuracy",100),interval(p,"p99_ms"),
               interval(p,"energy_mj_frame"),f'{float(paired["surge",p,"timely_accuracy"]["p_holm"]):.3g}']
        lines.append("| "+" | ".join(cells)+" |")
    lines+=["","## Does the progressive controller extend the measured frontier?","",
            "Pool the offered frames across all 24 seeds. A trial draws one of the seven deployable baselines before seeing the workload. "
            "At the progressive controller's pooled P99, at most 1% of the mixture may finish later. Its average resource use must fit the progressive controller's budget in the indicated column. "
            "Each optimization maximizes timely or eventual correctness separately. Enumerating vertices with up to three nonzero weights solves this linear program in exact rational arithmetic. "
            "These empirical comparisons use frame-weighted totals. Policies that can switch within a trial form a larger comparator class.","",
            "| Regime / window | the progressive controller pooled P99 ms | Timely margin at matched bytes, pp | Timely margin at matched energy, pp | Eventual margin at matched bytes, pp | Eventual margin at matched energy, pp |",
            "|---|---:|---:|---:|---:|---:|"]
    rows=json.loads((R/"frontier.json").read_text())
    for r in (a for a in rows if a["resource"]=="bytes"):
        e=next(a for a in rows if (a["scenario"],a["period"],a["resource"])==(r["scenario"],r["period"],"energy"))
        name=REGIME[r["scenario"]]+(" (middle third)" if r["period"]=="middle" else "")
        cells=[name,f'{r["candidate_p99_ms"]:.2f}',f'{r["margin_pp"]:+.2f}',f'{e["margin_pp"]:+.2f}',
               f'{r["eventual_margin_pp"]:+.2f}',f'{e["eventual_margin_pp"]:+.2f}']
        lines.append("| "+" | ".join(cells)+" |")
    lines+=["","Positive margins exceed the best feasible mixture on this replay. Negative margins identify a feasible baseline mixture with better accuracy. "
            "Bytes include every transmitted header and all radio work during drain. [Exact mixture weights](frontier.json) · [Frontier figure](../assets/frontier.svg)",
            "","## Why the primary surge is difficult","",
            "The primary surge increases *both* arrival rate and hard-frame fraction. The closed fast gate can require another full GPU pass or a heavy fallback. "
            "A locally eligible result may also become unavailable after more delayed incorrect labels arrive. The all-local baseline can return every frame quickly, including confidently wrong frames. "
            "Its accuracy and abstention behavior explain how it can beat a selective policy on timely correctness. "
            "The conditional separation in the proof uses specified joint timing and information conditions. [Proof and witnesses](../docs/THEORY_AND_PROOFS.md)",
            "","The separate load sweep covers lower fan-in, higher fan-in, permanent isolation and an all-heavy overload. "
            "The coarse-only ablation uses the same machinery with refinements suppressed. [Load sweep](stress_frontier.csv) · [Four-node replication](four_node_replication.json) · [Benchmark details](../docs/BENCHMARK.md)",
            "","## Reproducibility","",
            "The frame and slice journals expose the terminal answers, grant quotes, per-round energy, and actual service times used in these calculations. "
            "The audit reconstructs counts and packet costs, checks for overlapping service, compares common baselines to their reference fingerprint, and checks the deployment kernels against the released candidate decisions. "
            "[Frame journal](evidence.csv.gz) · [Slice journal](slices.csv.gz) · [Native replay](native_release.json) · [Audit manifest](audit_manifest.json)"]
    native=json.loads((R/"native_evidence.json").read_text())
    native_rows=["","## Gateway scan and MCU footprint","",
                 "The build measures each compiled pricing and grant scan with preallocated inputs. "
                 "Transport, model execution and physical service run on separate clocks. "
                 "[Host timing evidence](native.json)"]
    target=native["esp32s3"]
    if target["available"]:
        native_rows+=["",f'The Xtensa controller object has {target["static_ram_bytes"]} B of writable static storage '
                       f'and {target["code_and_literals_bytes"]:,} B of code and constants. The compiled profile and symbol check '
                       'cover the ledger, integer head and streaming packing workspace. Retaining a full tensor for later requests '
                       'requires caller-owned storage or recomputation. [Memory ownership and stack](../native/README.md)']
    lines+=native_rows
    rep=json.loads((R/"four_node_replication.json").read_text())
    confirmation=next(r for r in rep["contrasts"] if r["outcome"]=="timely_correct" and r["resource"]=="total_uplink_bytes")
    lines.insert(lines.index("## Reproducibility")-1, (
        f'The exploratory four-node gain failed to replicate across {rep["seeds"]} new seeds. '
        f'At matched P99 and byte budget, the timely-correct margin was {confirmation["margin_pp"]:+.2f} pp '
        f'(paired bootstrap 95% interval {confirmation["ci_low_pp"]:+.2f} to {confirmation["ci_high_pp"]:+.2f}). '
        '[Held-out replication](four_node_replication.json)'))
    lines.insert(lines.index("## Reproducibility")-2,"")
    (R/"HISTORICAL_REPORT.md").write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    markdown()
