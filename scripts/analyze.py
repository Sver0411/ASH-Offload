"""Seed-level paired inference. All tests form one release-wide Holm family."""
import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OURS = "ASH-Offload-B"
METRICS = ("accuracy", "risk", "sla_excess", "risk_sla_violation", "timely_accuracy", "p50_ms", "p95_ms",
           "p99_ms", "deadline_miss_rate", "energy_mj_frame", "uplink_kbps",
           "local_risk", "tier1_risk", "local_sla_excess", "tier1_sla_excess", "coverage", "early_exit_coverage", "early_exit_risk",
           "early_exit_sla_excess", "abstention_rate")
REPLICATES = 8192


def sign_test(d):
    wins = sum(float(x) > 0 for x in d)
    losses = sum(float(x) < 0 for x in d)
    n = wins + losses
    tail = sum(math.comb(n, i) for i in range(min(wins, losses) + 1))
    return min(1.0, 2 * tail / 2**n)


def holm(rows):
    corrected = 0.0
    observed = sorted((r for r in rows if r["p_sign"] != ""), key=lambda r: r["p_sign"])
    for i, row in enumerate(observed):
        corrected = max(corrected, min(1.0, (len(observed) - i) * row["p_sign"]))
        row["p_holm"] = corrected


def write_csv(path, rows, fields=None):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]) if rows else fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def analyze(directory):
    table = defaultdict(dict)
    with (directory / "runs.csv").open() as f:
        for row in csv.DictReader(f):
            key = (row["scenario"], row["policy"])
            seed = int(row["seed"])
            if seed in table[key]:
                raise ValueError(f"Duplicate replicate {key} {seed}")
            table[key][seed] = row

    indices = {}
    def interval(a):
        n = len(a)
        if n not in indices:
            rng = np.random.default_rng(0xA511 + n)
            indices[n] = rng.integers(n, size=(REPLICATES, n))
        draws = a[indices[n]].mean(axis=1)
        return [float(a.mean()), *map(float, np.quantile(draws, [0.025, 0.975]))]

    summaries, paired = [], []
    for (scenario, policy), rows in sorted(table.items()):
        reference = table.get((scenario, OURS))
        if reference is not None and rows.keys() != reference.keys():
            raise ValueError(f"Unpaired seeds {scenario}/{policy}")
        for metric in METRICS:
            def value(row):
                if metric == "coverage":
                    return int(row["completed"])/int(row["frames"]) if int(row["frames"]) else math.nan
                if metric == "abstention_rate":
                    return int(row["abstentions"])/int(row["frames"]) if int(row["frames"]) else math.nan
                if metric.startswith("early_exit_"):
                    n0,n1 = int(row["local_n"]),int(row["tier1_n"])
                    acc = n0+n1
                    if metric == "early_exit_coverage":
                        return acc/int(row["frames"]) if int(row["frames"]) else math.nan
                    if not acc:
                        return math.nan
                    errors = int(row["local_errors"])+int(row["tier1_errors"])
                    if metric == "early_exit_risk":
                        return errors/acc
                    return max(0.,(errors-.1*n0-.08*n1)/acc)
                if metric in ("sla_excess", "local_sla_excess", "tier1_sla_excess"):
                    source, target = {"sla_excess": ("risk", .10),
                                      "local_sla_excess": ("local_risk", .10),
                                      "tier1_sla_excess": ("tier1_risk", .08)}[metric]
                    return max(0., float(row[source]) - target) if row[source] else math.nan
                return float(row[metric]) if row[metric] else math.nan
            seeds = sorted(rows)
            current = np.array([value(rows[s]) for s in seeds])
            finite = current[np.isfinite(current)]
            mean, lo, hi = interval(finite) if len(finite) else ("", "", "")
            summaries.append(dict(scenario=scenario, policy=policy, metric=metric,
                                  n=len(finite), mean=mean, ci_low=lo, ci_high=hi))
            if policy == OURS or reference is None:
                continue
            ref = np.array([value(reference[s]) for s in seeds])
            valid = np.isfinite(ref) & np.isfinite(current)
            delta = (ref - current)[valid]
            mean, lo, hi = interval(delta) if len(delta) else ("", "", "")
            paired.append(dict(scenario=scenario, baseline=policy, metric=metric,
                               n=len(delta), candidate_minus_baseline=mean, ci_low=lo, ci_high=hi,
                               p_sign=sign_test(delta) if len(delta) else "", p_holm=""))
    holm(paired)
    write_csv(directory / "summary.csv", summaries)
    write_csv(directory / "paired.csv", paired, ("scenario","baseline","metric","n",
              "candidate_minus_baseline","ci_low","ci_high","p_sign","p_holm"))
    print(f"Seed-level inference: {len(paired)} contrasts, {REPLICATES} bootstrap resamples")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "results")
    analyze(parser.parse_args().out)
