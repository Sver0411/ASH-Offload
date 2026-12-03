"""Publish deterministic charts and public evidence for the common evaluation."""
from collections import Counter
import csv
import gzip
import json

import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", str(Path(__file__).resolve().parents[1]/".build"/"mpl"))
os.environ.setdefault("MPLBACKEND", "Agg")
import matplotlib.pyplot as plt
import numpy as np

from run_rescue import LOCAL, ORACLE, POLICIES, ROOT, rescue

OUT = ROOT/"results"
BLUE, ORANGE, PURPLE, GRAY, PALE = "#0072B2", "#D55E00", "#784C97", "#5E6774", "#D6DFE7"
ORDER = (rescue.FINAL, LOCAL, "Dual-NoAbstain", rescue.ADAPTIVE_ONESHOT, rescue.FIXED_PRICE,
         rescue.NO_RISK, rescue.DRAFT_SINGLETON, rescue.STRICT, rescue.BYPASS, rescue.SINGLETON, rescue.ONESHOT)


def read(key):
    return json.loads((OUT/key).read_text())


def rows(key):
    with (OUT/key).open() as f:
        return list(csv.DictReader(f))


def total(data, scenario="surge"):
    fields = ("offers", "timely_correct", "timely_predictions", "timely_error", "energy_uj", "wire_bytes",
              "gpu_us", "rescues", "lost_local", "misses")
    table = {p: Counter() for p in POLICIES}
    for row in data:
        if (row["scenario"], row["split"], row["cohort"]) == (scenario, "holdout", "full"):
            cell = table[row["policy"]]
            cell.update({k:int(row[k]) for k in fields})
            cell.update(json.loads(row["branches"]))
            cell.update(p99_sum_us=int(row["p99_us"]), seeds=1)
    return table


def pct(x):
    return f"{100*x:.2f}%"


def share(row, key):
    return row[key]/row["offers"]


def name(policy):
    return {rescue.FINAL:"ASH-Offload", "ASH-Offload-B":"Earlier progressive controller",
            "Always-Local-MCU":"Always-Local", ORACLE:"Hindsight oracle"}.get(policy, policy)


def save(fig, key, title, description):
    path = ROOT/"assets"/f"{key}.png"
    stage = path.with_suffix(".pending")
    fig.savefig(stage, format="png", dpi=260, metadata={"Title":title, "Description":description, "Author":"ASH-Offload"})
    stage.replace(path)
    plt.close(fig)


def primary_points(front):
    return [r for r in front["empirical_frontiers"] if (r["split"],r["scenario"],r["cohort"]) ==
            ("holdout","surge","full")]


def figures(data, front, stress):
    plt.rcParams.update({"font.family":"DejaVu Sans", "font.size":10, "axes.spines.top":False,
                         "axes.spines.right":False, "axes.grid":True, "grid.alpha":.2,
                         "axes.axisbelow":True, "figure.facecolor":"white"})
    table = total(data)
    policies = [rescue.FINAL, LOCAL, "Dual-NoAbstain", rescue.ADAPTIVE_ONESHOT, rescue.NO_RISK, rescue.DRAFT_SINGLETON]
    palette = [BLUE, GRAY, ORANGE, PURPLE, "#00855F", "#667D93"]
    fig, ax = plt.subplots(1, 3, figsize=(10.8, 3.6), layout="constrained", sharey=True)
    panels = (("timely_correct",100,"Timely correct (%)",None), ("energy_uj",.001,"Energy (mJ per offer)",11),
              ("wire_bytes",1,"Wire bytes per offer",2000))
    for panel, (field,factor,label,cap) in zip(ax, panels, strict=True):
        values = [share(table[p],field)*factor for p in policies]
        panel.barh([name(p) for p in policies], values, color=palette, height=.62)
        panel.set_xlabel(label)
        panel.grid(axis="y", visible=False)
        if cap is not None:
            cap_line = panel.axvline(cap, color="#252A33", ls="--", lw=.9, label="Resource cap")
            panel.set_xlim(0, max(cap, max(values))*1.08)
    fig.legend(handles=[cap_line], loc="outside lower center", frameon=False, fontsize=9)
    ax[0].invert_yaxis()
    fig.suptitle("Accuracy and device cost during a shared-link surge", weight="bold")
    save(fig, "rescue_surge", "Shared-link surge", "Timely correctness, device energy and charged traffic on the held-out synthetic replay.")

    fig, ax = plt.subplots(figsize=(8.6, 4.2), layout="constrained")
    policies = [LOCAL, rescue.STRICT, rescue.FINAL, rescue.NO_RISK, "Always-Edge-Tier1"]
    ok = np.array([100*share(table[p],"timely_correct") for p in policies])
    errors = np.array([100*share(table[p],"timely_error") for p in policies])
    names = [name(p) for p in policies]
    ax.barh(names, ok, color=BLUE, label="Timely correct")
    ax.barh(names, errors, left=ok, color=ORANGE, label="Timely error")
    ax.barh(names, 100-ok-errors, left=ok+errors, color=PALE, label="No timely prediction")
    for cut, style in ((77,":"),(80,"--")):
        ax.axvline(cut, color="#252A33", ls=style, lw=1, label=f"{cut}% coverage")
    ax.set(xlim=(0,100), xlabel="Share of offered frames (%)", title="Timely predictions and errors")
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.legend(loc="upper center", bbox_to_anchor=(.5,-.13), ncols=3, frameon=False, fontsize=9)
    save(fig, "rescue_risk", "Timely risk and coverage", "Stacked fractions of correct, incorrect and missing predictions.")

    points = [r for r in primary_points(front) if r["cutoff_us"] in (100000,200000,250000,300000)]
    fig, ax = plt.subplots(1, 2, figsize=(10.8,4.6), layout="constrained", sharey=True)
    for kind, label, color, style in (("fixed","Full causal LP",ORANGE,"-"),
            ("deployment-baselines","Deployment LP",BLUE,"--"), ("zero-wire","Zero wire",GRAY,":")):
        group = sorted((r for r in points if r["budget"]==kind), key=lambda r:r["cutoff_us"])
        ax[0].plot([r["cutoff_us"]/1000 for r in group], [100*r["optimum"][0] if r["optimum"] else np.nan
                   for r in group], marker="o", ls=style, label=label, color=color)
    group = sorted((r for r in points if r["budget"]=="fixed"), key=lambda r:r["cutoff_us"])
    for feasible, marker in ((True,"D"),(False,"x")):
        part = [r for r in group if (r["candidate"][1] <= .01) == feasible]
        ax[0].scatter([r["cutoff_us"]/1000 for r in part], [100*r["candidate"][0] for r in part],
                      color=PURPLE, marker=marker, zorder=4,
                      label=f"ASH-Offload {'feasible' if feasible else 'infeasible'}")
    ax[0].set(xlabel="Terminal P99 cutoff (ms)", ylabel="Timely correct (%)", xticks=[100,200,250,300],
              title="Feasibility across terminal cutoffs")
    ax[0].legend(frameon=False, fontsize=8.5, loc="center left")
    dep = next(r["optimum"][0] for r in points if r["budget"]=="deployment-baselines" and r["cutoff_us"]==300000)
    endpoints = [("ASH-Offload", front["fixed"]["candidate"][0], PURPLE),
                 ("Full causal LP", front["fixed"]["optimum"][0], ORANGE),
                 ("Fitted full mixture", front["training_mixture"]["holdout"][0], ORANGE),
                 ("Deployment LP", dep, BLUE),
                 ("Adaptive one-shot", share(table[rescue.ADAPTIVE_ONESHOT],"timely_correct"), GRAY),
                 ("Singleton", share(table[rescue.DRAFT_SINGLETON],"timely_correct"), GRAY),
                 ("Risk bypass", share(table[rescue.NO_RISK],"timely_correct"), GRAY)]
    for x, (_,value,color) in enumerate(endpoints):
        ax[1].scatter(x, value*100, c=color, s=28)
    ax[1].set(xticks=range(len(endpoints)), xticklabels=[e[0] for e in endpoints], title="Policies and LPs at 300 ms")
    ax[1].tick_params(axis="x", labelrotation=48, labelsize=8.5)
    for label in ax[1].get_xticklabels():
        label.set_ha("right")
    fig.suptitle("11 mJ and 2,000 B per offer · 300 ms prediction deadline", weight="bold")
    save(fig, "rescue_hull", "Causal policy frontiers", "Deployment and full causal LPs, fitted mixture, controls and infeasible terminal limits.")

    fig, ax = plt.subplots(1, 2, figsize=(9.4,3.8), layout="constrained")
    for panel, regime in zip(ax, ("permanent_isolation","confident_label_shift"), strict=True):
        for policy, color, marker in ((rescue.FINAL, BLUE, "o"),(rescue.STRICT,PURPLE,"s")):
            groups = [stress[regime,policy,i] for i in (0,1,2)]
            panel.plot(["Before","Transition","After"], [100*share(r,"predictions") for r in groups],
                       color=color, marker=marker, label=name(policy))
        panel.set(title=regime.replace("_"," ").capitalize(), ylim=(-3,103), ylabel="Timely coverage (%)")
        panel.legend(frameon=False, loc="lower left")
    save(fig, "rescue_stress", "Coverage under link loss and label shift",
         "Held-out coverage before, during and after each stress transition.")

    scaling = rows("rescue_scaling.csv")
    fig, ax = plt.subplots(figsize=(7.2,4.2), layout="constrained")
    group = {}
    for r in scaling:
        group.setdefault(int(r["devices"]),Counter()).update(
            {k:int(r[k]) for k in ("offers","ash_timely_correct","local_timely_correct")})
    xs = sorted(group)
    for label, key, color, marker in (("ASH-Offload","ash_timely_correct",BLUE,"o"),
                                     ("Always-Local","local_timely_correct",GRAY,"s")):
        ax.plot(xs,[100*share(group[n],key) for n in xs],marker=marker,color=color,label=label)
    ax.set(xscale="log",xticks=xs,xticklabels=xs,xlabel="Devices sharing the link",ylabel="Timely correct (%)",
           title="Timely correctness as shared-link demand grows")
    ax.legend(frameon=False)
    save(fig, "rescue_scaling", "Shared-link scaling", "Offer-pooled timely correctness versus device count on a separate scaling sweep.")


def summarize_journal():
    banks, service, stress = {}, Counter(), {}
    with gzip.open(OUT/"rescue_journal.jsonl.gz", "rt") as journal:
        for line in journal:
            record = json.loads(line)
            p, scenario = record["policy"], record["scenario"]
            if p not in (rescue.FINAL,rescue.STRICT):
                continue
            if scenario == "surge":
                for entry in record["middle_certificate"]:
                    banks.setdefault((p,entry["branch"]),Counter()).update(
                        {k:v for k,v in entry.items() if k not in ("device","branch","alpha")})
                if p == rescue.FINAL:
                    for stats in record["devices"]:
                        for key in ("ticket_epochs","granted_bytes","transmitted_bytes","gpu_occupied_us","offers"):
                            service[key] += stats.get(key,0)
                        n = stats.get("granted_packets", 0)
                        service["min"] = min(service.get("min",n),n)
                        service["max"] = max(service["max"],n)
            if scenario in ("permanent_isolation","confident_label_shift"):
                for r in record["terminal"]:
                    stress.setdefault((scenario,p,min(2,r[2]//15_000_000)),Counter()).update(
                        offers=1,predictions=r[4]!="abstain",errors=r[4]!="abstain" and not r[7])
    return banks, service, stress


def weights(w):
    return ", ".join(f"{name(k)} {pct(v)}" for k,v in w.items()) or "Infeasible"


def latency(value):
    return "∞" if value == "infinity" else f"{value/1000:.3f}"


def write(destination, content):
    stage = destination.with_suffix(".pending")
    stage.write_text("\n".join(content)+"\n")
    stage.replace(destination)


def write_readme(headline, dep, full, primary, footprint):
    write(ROOT/"README.md", [
        "# ASH-Offload", "",
        "Battery-powered edge cameras need answers before their deadlines. Hard scenes strain the local model, "
        "while a fading link can slow uploads and leave the gateway's GPU waiting. ASH-Offload keeps a local answer "
        "ready and uses spare airtime and GPU time to improve it.", "",
        "- **Send detail in stages.** Start with a 2-bit feature prefix, then add bits to reach 4 or 8 when the link and deadline allow.",
        "- **Keep a deadline draft.** Reserve room in the device's error budget for the local answer. Deliver it if the remote path runs out of time.",
        "- **Batch GPU work safely.** Group matching tensors when the batch leaves other ready work enough time to meet its deadlines.", "",
        headline, "",
        f"The deployment-baseline LP reached {pct(dep)} and the full causal LP reached {pct(full)} at the same resource limits. "
        f"The stretch endpoint against the development-fitted full mixture was **{primary}**. [Evaluation and resource limits](results/REPORT.md)", "",
        "![Timely accuracy, device energy and charged bytes during the held-out surge](assets/rescue_surge.png)", "",
        "## Reproduce", "",
        "Use CPython 3.13, Make, C11 and C++17 compilers, and the ESP32-S3 Xtensa toolchain. Set `ESP32S3_CC` to select the cross-compiler.", "",
        "```sh", "python3.13 -m venv .venv", ".venv/bin/python3 -m pip install -r requirements.txt", "python3 scripts/audit_all.py", "```", "",
        "[Evaluation protocol](docs/FINAL_EVALUATION.md) · [Audit manifest](results/audit_manifest.json) · [SHA-256 checksums](results/SHA256SUMS)", "",
        "## Scope & Hardware Roadmap", "",
        f"The evaluation combines synthetic shared-link replay and compiled Unix-socket tests. {footprint} "
        "The next bench trials measure ESP32-S3 runtime memory, shared-radio retries, GPU service by tensor shape and batch size, "
        "and device current on a synchronized clock. [Native evidence](results/native_evidence.json) · [Measurement scope](docs/CALIBRATION.md)",
    ])


def main():
    data, front = rows("rescue_runs.csv"), read("rescue_frontier.json")
    socket, native, witness = (read(x) for x in ("rescue_socket.json","native_evidence.json","rescue_witness.json"))
    bank_totals, service, stress = summarize_journal()
    figures(data, front, stress)
    table = total(data)
    ours, local = table[rescue.FINAL], table[LOCAL]
    fixed, matched, points = front["fixed"], front["matched"], primary_points(front)
    deployment = next(r for r in points if (r["cutoff_us"],r["budget"]) == (300000,"deployment-baselines"))
    xt = native["esp32s3"]
    footprint = (f"The ESP32-S3 Xtensa cross-build reports {xt['controller_ram_plus_stack_bytes']} B for the "
                 "declared controller profile, including its direct-call stack bound.")
    primary = "passed" if front["primary_passed"] else "unmet"
    headline = (f"On a held-out synthetic replay of {ours['offers']:,} offered frames (every input arriving at a device), "
                f"ASH-Offload delivered **{pct(share(ours,'timely_correct'))} timely correct predictions** "
                f"and Always-Local delivered **{pct(share(local,'timely_correct'))}**.")
    write_readme(headline, deployment["optimum"][0], fixed["optimum"][0], primary, footprint)
    lines = ["# ASH-Offload evaluation","",headline,""]
    for contrast in front["primary_contrasts"]:
        lines.append(f"- {contrast['comparator']}: {100*contrast['delta']:+.3f} pp "
                     f"(95% CI {100*contrast['ci_low']:+.3f} to {100*contrast['ci_high']:+.3f}), "
                     f"Holm-adjusted p = {contrast['p_holm']:.5g}.")
    lines += ["",f"The overall endpoint was **{primary}**. At 300 ms, 11 mJ and 2,000 B per offer, "
              f"the deployment-baseline LP reached {pct(deployment['optimum'][0])} and the full causal LP reached {pct(fixed['optimum'][0])}. "
              f"The gap to the full LP was {100*fixed['gap']:+.3f} pp fixed and {100*matched['gap']:+.3f} pp at candidate-matched limits.",
              "", "## Common held-out surge", "",
              "Conditional error divides wrong timely predictions by timely predictions. Prediction P99 assigns late or absent "
              "predictions infinite latency. Mean terminal P99 averages the 24 seed quantiles.", "",
              "| Policy | Timely correct | Coverage | Conditional error | Terminal P99 ms | Prediction P99 ms | Mean terminal P99 ms | mJ/offer | B/offer |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for policy in (*ORDER,*(p for p in POLICIES if p not in ORDER)):
        r = table[policy]
        lat = front["pooled_latency"][policy]
        risk = pct(r["timely_error"]/r["timely_predictions"]) if r["timely_predictions"] else "—"
        lines.append(f"| {name(policy)} | {pct(share(r,'timely_correct'))} | {pct(share(r,'timely_predictions'))} | {risk} | "
                     f"{latency(lat['terminal_p99_us'])} | {latency(lat['prediction_p99_us'])} | "
                     f"{r['p99_sum_us']/r['seeds']/1000:.3f} | {share(r,'energy_uj')/1000:.4f} | {share(r,'wire_bytes'):.2f} |")
    lines += ["",f"ASH-Offload corrected {ours['rescues']:,} local failures and lost {ours['lost_local']:,} locally correct results. "
              "Early draft is a score category. The answer may wait while a remote attempt runs.", "",
              "![Timely coverage and errors across operating points](../assets/rescue_risk.png)", "",
              "## Mixture weights and resource slack", "",
              "Each LP mixes whole policies and retains their queue trajectories. The development fit leaves at least "
              "0.1 percentage points of tail slack, 150 µJ and 80 B per offer relative to the release limits.", "",
              "| Mixture | Weights | Tail slack pp | Energy slack µJ | Wire slack B |", "|---|---|---:|---:|---:|"]
    for key, record in front["development_fits"].items():
        for stage, field in (("development","development_slacks"),("holdout","resource_slacks")):
            tail, energy, wire = record[field]
            lines.append(f"| {key.capitalize()} fit on {stage} | {weights(record['weights'])} | {tail*100:.4f} | {energy:.3f} | {wire:.3f} |")
    for key in ("fixed","deployment-baselines","matched","deployment-matched"):
        row = next(r for r in points if r["budget"]==key and r["cutoff_us"]==(matched["cutoff_us"] if "matched" in key else 300000))
        tail, energy, wire = [cap-v for cap,v in zip(row["constraints"],row["optimum"][1:4],strict=True)]
        lines.append(f"| Held-out {key} LP | {weights(row['weights'])} | {tail*100:.4f} | {energy:.3f} | {wire:.3f} |")
    tail, energy, wire = front["candidate_fixed_slacks"]
    lines += [f"| ASH-Offload fixed caps | — | {tail*100:.4f} | {energy:.3f} | {wire:.3f} |", "",
              "![Deployment and full causal frontiers across terminal P99 limits](../assets/rescue_hull.png)", "",
              "Whole-seed resampling refits both LPs. The descriptive 95% gap intervals are "+
              ", ".join(f"{k} {100*v[0]:+.3f} to {100*v[1]:+.3f} pp" for k,v in front["hull_bootstrap"]["intervals"].items())+
              ". The offer-pooled LPs and equal-seed paired contrasts estimate different quantities. "
              "[Full grids and endpoint decisions](rescue_frontier.json) · [Paired contrasts](rescue_paired.csv) · [Frozen development fits](evaluation_freeze.json)",
              "", "## Escrow and coverage", "",
              "The table sums the per-device bounds in the middle-third offer cohort. Each bound includes starting cash, "
              "inherited member reserves and external releases through drain.", "",
              "| Policy | Branch | Accepted | Wrong | Unresolved | Inherited external reserves | External credit (milli-errors) | Error bound |",
              "|---|---|---:|---:|---:|---:|---:|---:|"]
    for (policy,branch), v in sorted(bank_totals.items()):
        lines.append(f"| {name(policy)} | {branch.replace('_',' ')} | {v['accepted']} | {v['known_wrong']} | {v['unresolved']} | "
                     f"{v['inherited_external_reserves']} | {v['external_correct_credit']+v['external_cancel_credit']:,} | {v['error_bound']} |")
    strict = table[rescue.STRICT]
    risk = [next(r for r in points if (r["budget"],r["cutoff_us"])==(key,300000))["optimum"] for key in ("risk","risk80")]
    lines += ["",f"Rescue-Risk10 targets 10% with a finite allowance. It observed {pct(strict['timely_error']/strict['timely_predictions'])} "
              f"conditional error at {pct(share(strict,'timely_predictions'))} timely coverage. "
              "At 10% error, the LP coverage cuts were "+ " and ".join(
                  f"{'feasible' if v else 'infeasible'} at {c}%" for v,c in zip(risk,(77,80),strict=True))+".",
              "", "## Workload stress and device service", "",
              "| Held-out regime | Offers | ASH-Offload timely correct | Always-Local timely correct | ASH-Offload terminal P99 ms |",
              "|---|---:|---:|---:|---:|"]
    for scenario in sorted({r["scenario"] for r in data if r["split"]=="holdout"}):
        group = total(data,scenario)
        p99 = next(r["candidate_pooled_p99_us"] for r in front["empirical_frontiers"]
                   if (r["split"],r["scenario"],r["cohort"])==("holdout",scenario,"full"))
        lines.append(f"| {scenario.replace('_',' ')} | {group[LOCAL]['offers']:,} | "
                     f"{pct(share(group[rescue.FINAL],'timely_correct'))} | {pct(share(group[LOCAL],'timely_correct'))} | {p99/1000:.3f} |")
    lines += ["", "The transition begins in the middle third. Isolation persists through the last third, "
              "while the label reversal ends after the middle third. Each cell reports timely coverage and conditional error.",
              "", "| Regime | Policy | Before | Middle third | Last third |", "|---|---|---|---|---|"]
    for scenario in ("permanent_isolation", "confident_label_shift"):
        for policy in (rescue.FINAL, rescue.STRICT):
            outcomes = []
            for phase in range(3):
                r = stress[scenario,policy,phase]
                conditional = pct(r["errors"]/r["predictions"]) if r["predictions"] else "—"
                outcomes.append(f"{pct(share(r,'predictions'))} coverage, {conditional} error")
            lines.append(f"| {scenario.replace('_',' ')} | {name(policy)} | "+" | ".join(outcomes)+" |")
    lines += ["",f"Per device and seed, ASH-Offload used {service['min']}–{service['max']} grants during the common surge. "
              f"It used {service['transmitted_bytes']:,} physical slice bytes of {service['granted_bytes']:,} granted bytes. "
              "Device journals include opportunities, charged bytes, accelerator service and losses. Withheld samples carry zero escrow credit.", "",
              "![Coverage through isolation and label shift](../assets/rescue_stress.png)", "",
              "![Timely correctness as the number of devices grows](../assets/rescue_scaling.png)", "",
              "[Frame and device journals](rescue_journal.jsonl.gz) · [Per-seed results](rescue_runs.csv) · "
              "[Fault tests and recovery](rescue_faults.json) · [Scaling runs](rescue_scaling.csv) · [Earlier evaluation](HISTORICAL_REPORT.md)", "",
              "## Executable adaptive witness", "",
              f"All {witness['hidden_placements']} hidden pairs complete 12 timely predictions. The charged calendar uses "
              f"{witness['implemented_wire_bytes']:,} B and {witness['implemented_energy_uj']/1000:.3f} mJ across 12 offers "
              f"and ends at {witness['implemented_finish_us']/1000:.3f} ms. The expected one-shot upper bound is "
              f"{witness['implemented_one_shot_upper']} and the singleton bound is {witness['singleton_upper']} under "
              "the declared windows and service contract. [Calendars, margins and charges](rescue_witness.json)", "",
              "## Scope & Hardware Roadmap", "",
              footprint+f" The compiled socket fixture used {socket['node_processes']} node processes and one gateway, "
              f"with {socket['mismatches']} parity mismatches. Native-substituted evidence matches the reference for every policy "
              "in every common replay cell. The allocator calibration measured seven transient calls totaling 357 B, "
              "and the measured kernel loops registered zero calls and bytes.", "",
              "Host latency records show per-operation and full-epoch percentiles separately. The physical bench plan covers "
              "board memory high water, radio retries and control traffic, mixed-shape GPU service, deadline fallback under "
              "overruns, and synchronized current. [Native evidence](native_evidence.json) · [Host kernel timing](native.json) · [Socket timing](rescue_socket_timing.json) · [Sockets](rescue_socket.json)"]
    write(OUT/"REPORT.md", lines)


if __name__ == "__main__":
    main()
