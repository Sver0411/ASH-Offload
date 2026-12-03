#!/usr/bin/env python3
"""Generate deterministic paired-policy measurements from shared exogenous workloads."""
import argparse
import csv
import gzip
import io
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.profiles import POLICIES, SCENARIOS, workload
from experiments.baselines import EVIDENCE_FIELDS, simulate as baseline
from experiments import progressive
from analyze import analyze


def run_cell(task):
    scenario, seed, slots, nodes, policies, native, chunk = task
    w = workload(scenario, seed, slots, nodes)
    results, trajectory, audit = [], [], []
    with ExitStack() as stack:
        writer = slices = None
        if chunk:
            file = stack.enter_context(open(chunk, "wb"))
            zipped = stack.enter_context(gzip.GzipFile(fileobj=file, filename="", mode="wb",
                                                       compresslevel=4, mtime=0))
            sink = stack.enter_context(io.TextIOWrapper(zipped, encoding="utf8", newline=""))
            writer = csv.writer(sink)
            raw = stack.enter_context(open(chunk+".slices", "wb"))
            compressed = stack.enter_context(gzip.GzipFile(fileobj=raw, filename="", mode="wb", compresslevel=4, mtime=0))
            rows = stack.enter_context(io.TextIOWrapper(compressed, encoding="utf8", newline=""))
            slices = csv.DictWriter(rows, fieldnames=progressive.SLICE_FIELDS)
        for policy in policies:
            if policy in (progressive.POLICY, progressive.NO_REFINEMENT):
                row, windows, gates = progressive.simulate(w, policy, writer, native, slices)
            else:
                row, windows, gates = baseline(w, policy, writer)
            results.append(row)
            trajectory.extend(windows)
            audit.extend(gates)
    return results, trajectory, audit


def write_csv(path, rows, fields):
    with path.open("w", newline="") as sink:
        writer = csv.DictWriter(sink, fieldnames=list(rows[0]) if rows else fields)
        writer.writeheader()
        writer.writerows(rows)


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slots", type=int, default=450)
    parser.add_argument("--seeds", type=int, default=24)
    parser.add_argument("--seed-start", type=int, default=0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--nodes", type=int, help="override scenario device count")
    parser.add_argument("--out", type=Path, default=ROOT/"results")
    parser.add_argument("--scenarios", default=",".join(SCENARIOS[:4]))
    parser.add_argument("--policies", default=",".join(POLICIES))
    parser.add_argument("--native", action="store_true", help="use compiled candidate kernels for progressive policies")
    parser.add_argument("--evidence", action=argparse.BooleanOptionalAction, default=True, help="export per-frame event evidence")
    args = parser.parse_args(argv)
    args.scenarios, args.policies = args.scenarios.split(","), args.policies.split(",")
    for choices, allowed in ((args.scenarios, SCENARIOS), (args.policies, (*POLICIES, progressive.NO_REFINEMENT))):
        if not choices or len(choices) != len(set(choices)) or set(choices)-set(allowed):
            parser.error(f"choose distinct values from {', '.join(allowed)}")
    if min(args.seeds, args.workers) < 1 or args.slots < 3 or (args.nodes is not None and args.nodes < 1):
        parser.error("seeds, workers and nodes must be positive; slots must be >=3")
    return args


def main():
    args = parse()
    dest = args.out.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".progressive-run-", dir=dest) as tmp:
        stage = Path(tmp)
        cells = [(s, seed, args.slots, args.nodes, args.policies, args.native,
                  str(stage/f"chunk-{i}-{seed}.gz") if args.evidence else "")
                 for i, s in enumerate(args.scenarios)
                 for seed in range(args.seed_start, args.seed_start+args.seeds)]
        results, trajectories, audit = [], [], []
        with ExitStack() as stack:
            if args.workers == 1:
                batches = map(run_cell, cells)
            else:
                pool = stack.enter_context(ProcessPoolExecutor(max_workers=args.workers))
                batches = pool.map(run_cell, cells)
            for rows, windows, ledgers in batches:
                results.extend(rows)
                trajectories.extend(windows)
                audit.extend(ledgers)
        write_csv(stage/"runs.csv", results, ())
        write_csv(stage/"trajectories.csv", trajectories, ("scenario", "seed", "policy", "start_slot"))
        write_csv(stage/"audit.csv", audit, ("scenario", "seed", "policy", "device", "tier"))
        outputs = ["runs.csv", "trajectories.csv", "audit.csv", "benchmark_config.json"]
        if args.evidence:
            with (stage/"evidence.csv.gz").open("wb") as combined:
                header = (",".join(EVIDENCE_FIELDS)+"\r\n").encode()
                combined.write(gzip.compress(header, mtime=0))
                for cell in cells:
                    with open(cell[-1], "rb") as src:
                        shutil.copyfileobj(src, combined)
                    Path(cell[-1]).unlink()
            outputs.append("evidence.csv.gz")
            with (stage/"slices.csv.gz").open("wb") as combined:
                combined.write(gzip.compress((",".join(progressive.SLICE_FIELDS)+"\r\n").encode(), mtime=0))
                for cell in cells:
                    with open(cell[-1]+".slices","rb") as src:
                        shutil.copyfileobj(src,combined)
                    Path(cell[-1]+".slices").unlink()
            outputs.append("slices.csv.gz")
        config = {key: getattr(args, key) for key in ("slots","seeds","seed_start","scenarios",
                                                      "policies","nodes","native","evidence")}
        (stage/"benchmark_config.json").write_text(json.dumps(config, indent=2)+"\n")
        analyze(stage)
        outputs.extend(["paired.csv", "summary.csv"])
        for filename in outputs:
            os.replace(stage/filename, dest/filename)
        if not args.evidence:
            (dest/"evidence.csv.gz").unlink(missing_ok=True)
            (dest/"slices.csv.gz").unlink(missing_ok=True)
    print(f"{len(results)} runs, {len(trajectories)} windows, {len(audit)} certified ledgers -> {dest}")


if __name__ == "__main__":
    main()
