"""Verify every published candidate decision by rerunning its cells with the native kernel."""
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.profiles import workload
from experiments.progressive import POLICY, SLICE_FIELDS, simulate


def collect(path):
    opener = gzip.open if path.suffix == ".gz" else open
    digests, counts = defaultdict(hashlib.sha256), Counter()
    with opener(path, "rb") as data:
        fields = data.readline().decode().strip().split(",")
        for line in data:
            scenario, seed, policy, _ = line.split(b",", 3)
            if policy == POLICY.encode():
                key = scenario.decode(), int(seed)
                digests[key].update(line)
                counts[key] += 1
    return fields, digests, counts


def output_hash(rows, fields):
    data = io.StringIO(newline="")
    csv.DictWriter(data,fields).writerows(rows)
    return hashlib.sha256(data.getvalue().encode()).digest()


def main():
    dest = ROOT/"results"
    config = json.loads((dest/"benchmark_config.json").read_text())
    assert POLICY in config["policies"] and config["evidence"]
    sources = {s: collect(dest/s) for s in ("runs.csv","trajectories.csv","audit.csv",
                                             "evidence.csv.gz","slices.csv.gz")}
    counts = Counter()
    all_cells = hashlib.sha256()
    for scenario in config["scenarios"]:
        for seed in range(config["seed_start"],config["seed_start"]+config["seeds"]):
            key = scenario,seed
            work = workload(scenario,seed,config["slots"],config["nodes"])
            frames,slices = io.StringIO(newline=""),io.StringIO(newline="")
            m,trajectory,audit = simulate(work,native=True,evidence_writer=csv.writer(frames),
                                          slice_writer=csv.DictWriter(slices,SLICE_FIELDS))
            digests = {name: output_hash(rows,sources[name][0]) for name,rows in
                       (("runs.csv",[m]),("trajectories.csv",trajectory),("audit.csv",audit))}
            digests["evidence.csv.gz"] = hashlib.sha256(frames.getvalue().encode()).digest()
            digests["slices.csv.gz"] = hashlib.sha256(slices.getvalue().encode()).digest()
            for name,digest in digests.items():
                if sources[name][1][key].digest() != digest:
                    raise AssertionError(f"native/reference divergence in {name} for {key}")
                counts[name] += sources[name][2][key]
                all_cells.update(digest)
    result = {"passed": True, "seed_scenario_cells": len(config["scenarios"])*config["seeds"],
              "matching_rows": dict(counts), "combined_cell_digests_sha256": all_cells.hexdigest(),
              "scope": "Native forecasts, gain, gate, feedback, activation and grant decisions driving the shared event simulator"}
    path = dest/"native_release.json"
    path.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
