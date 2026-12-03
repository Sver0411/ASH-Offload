"""Independently reconstruct terminal metrics and compare shared policies to the reference release."""
from collections import Counter
import csv
import gzip
import hashlib
from itertools import groupby
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ("nominal", "surge", "fade", "high_fanin")
CANDIDATE = "ASH-Offload-B"
BASELINES = ("Always-Local-MCU", "Always-Edge-Heavy", "Static-Confidence-Exit",
             "Online-Conformal-NoQueue", "Lyapunov-NoConformal", "Greedy-Energy-Min",
             "Static-Split-50", "Hindsight-Oracle")
COUNTS = ("frames", "completed", "correct", "timely_correct", "deadline_misses", "abstentions",
          "drops", "local_n", "local_errors", "tier1_n", "tier1_errors", "tier2_n",
          "tier2_errors", "energy_uj", "total_uplink_bytes", "uplink_bytes", "gpu_used_ms")
QUANTILES = ("p50_ms", "p95_ms", "p99_ms")


def key(row):
    return row["scenario"], int(row["seed"]), row["policy"]


def fingerprint(rows):
    fields = ("scenario", "seed", "policy", "nodes", "duration_ms", *COUNTS, *QUANTILES)
    matched = [r for r in rows if r["scenario"] in SCENARIOS and r["policy"] in BASELINES]
    canonical = [[r[k] for k in fields] for r in sorted(matched, key=key)]
    digest = hashlib.sha256(json.dumps(canonical, separators=(",", ":")).encode()).hexdigest()
    return {"fields": fields, "baseline_seed_rows": len(matched), "sha256": digest}


def check():
    out = ROOT/"results"
    with (out/"runs.csv").open() as f:
        rows = list(csv.DictReader(f))
    known = {key(r): r for r in rows}
    expected = {(s, i, p) for s in SCENARIOS for i in range(24) for p in (*BASELINES, CANDIDATE)}
    assert len(known) == len(rows) and set(known) == expected, "release grid / duplicate key"
    for r in rows:
        assert (int(r["duration_ms"]), int(r["nodes"])) == (45_000, 48 if r["scenario"] == "high_fanin" else 12)
    reference = json.loads((ROOT/"data/shared_baseline_fingerprint.json").read_text())
    actual = fingerprint(rows)
    assert actual["sha256"] == reference["sha256"] and actual["baseline_seed_rows"] == reference["baseline_seed_rows"], (
        "shared baseline mismatch", actual, reference)
    seen, signatures, total = set(), {}, 0
    with gzip.open(out/"evidence.csv.gz", "rt", newline="") as f:
        for (scenario, seed, policy), group in groupby(csv.DictReader(f), key):
            cell = scenario, seed, policy
            assert cell not in seen
            seen.add(cell)
            terminal, offered, counts = [], [], Counter()
            for i, e in enumerate(group):
                arrival, finish = int(e["arrival_us"]), int(e["finish_us"])
                correct, outcome = int(e["correct"]), e["outcome"]
                assert int(e["frame_id"]) == i and finish >= arrival and correct in (0, 1)
                assert outcome in ("local", "tier1", "tier2", "drop", "abstain")
                predicted = outcome in ("local", "tier1", "tier2")
                assert not correct or predicted
                offered.append((arrival, int(e["device"])))
                terminal.append(finish - arrival)
                timely = predicted and terminal[-1] <= 300_000
                counts.update(frames=1, completed=int(predicted), correct=correct,
                              timely_correct=correct*int(timely), deadline_misses=int(not timely))
                if predicted:
                    counts[outcome+"_n"] += 1
                    counts[outcome+"_errors"] += 1-correct
                else:
                    counts["drops" if outcome == "drop" else "abstentions"] += 1
                for field in ("energy_uj", "total_uplink_bytes", "uplink_bytes", "gpu_used_ms"):
                    value = int(e[field])
                    assert value >= 0
                    counts[field] += value
                assert int(e["uplink_bytes"]) <= int(e["total_uplink_bytes"])
            assert offered == signatures.setdefault((scenario, seed), offered), "unpaired frames"
            published = known[cell]
            for field in COUNTS:
                assert counts[field] == int(published[field]), (cell, field)
            terminal.sort()
            n = len(terminal)
            total += n
            for q in (50, 95, 99):
                assert float(published[f"p{q}_ms"]) == terminal[(q*n+99)//100-1]/1000, (cell, q)
            metrics = {"timely_accuracy": counts["timely_correct"]/n, "accuracy": counts["correct"]/n,
                       "energy_mj_frame": counts["energy_uj"]/(1000*n),
                       "uplink_kbps": 8*counts["uplink_bytes"]/int(published["duration_ms"]),
                       "deadline_miss_rate": counts["deadline_misses"]/n}
            for field, v in metrics.items():
                assert math.isclose(float(published[field]), v, rel_tol=1e-12), (cell, field)
    assert seen == expected
    return {"baseline_seed_rows_matching_reference": actual["baseline_seed_rows"],
            "baseline_sha256": actual["sha256"], "seed_policy_rows": len(rows),
            "terminal_events_checked": total, "paired_offered_frames": sum(map(len, signatures.values()))}


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
