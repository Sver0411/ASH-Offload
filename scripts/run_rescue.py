"""Run and audit the frozen draft-preserving policy on development and holdout traces."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import csv
from dataclasses import replace
from functools import lru_cache
from heapq import heappop, heappush
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from analyze import holm, sign_test, REPLICATES
from experiments import baselines, rescue, progressive
from experiments.deployment_lp import mixture
from experiments.profiles import DEADLINE_US, SLOT_US, SCENARIOS, workload
from experiments.rescue_calibration import DEV_SEEDS, EVAL_SEEDS, SLOTS, fit
from run_experiments import write_csv
from rescue_bound import upper_bound
from rescue_evidence import certificate, independent

CORE = ("Always-Local", "Always-Edge-Tier1", "Always-Edge-Heavy",
        "Online-Conformal-NoQueue", "Lyapunov-NoConformal", "Queue-Only",
        "Static-Confidence-Exit", "Dual-NoAbstain", "Hindsight-Oracle")
OTHERS = ("Greedy-Energy-Min", "Static-Split-50")
GUARDED = {"Always-Edge-Tier1-Guard10":"Always-Edge-Tier1", "Queue-Only-Guard10":"Queue-Only"}
NATIVE = rescue.POLICIES
POLICIES = (*NATIVE, progressive.POLICY, *CORE, *OTHERS, *GUARDED)
LOCAL = CORE[0]
ORACLE = CORE[-1]
HULL = tuple(p for p in POLICIES if p not in (rescue.FINAL, ORACLE, "Queue-Only"))
PRESET = (.01, 11000, 2000)
RISK = (.10, .77)
FIT_BUDGET = (.009, 10850, 1920)
DEPLOYMENT = tuple(p for p in (*CORE, *OTHERS, progressive.POLICY) if p not in (ORACLE, "Queue-Only"))
COHORTS = ("full", "middle")
FRAME_FIELDS = ("frame", "node", "arrival_us", "finish_us", "branch", "model", "depth",
                "correct", "local_correct", "energy_uj", "wire_bytes", "window_bytes",
                "gpu_us", "loss")
@lru_cache(maxsize=None)
def calibration(scenario):
    return fit("surge" if scenario in ("permanent_isolation", "confident_label_shift") else scenario)


def quantile(values, q):
    return values[(q*len(values)+99)//100-1]


def summarize(frames):
    n = len(frames)
    lat = sorted(r[3]-r[2] for r in frames)
    outcomes = Counter()
    totals = Counter()
    for row in frames:
        _, _, arrive, finish, branch, _, _, correct, local, energy, wire, inside, gpu, loss = row
        timely = finish-arrive <= DEADLINE_US and branch not in ("abstain", "drop")
        rescue_win, rescue_loss = timely and correct and not local, local and not (timely and correct)
        totals.update(offers=1, timely_correct=timely and correct, late_correct=correct and not timely,
                      timely_predictions=timely, eventual_correct=correct, energy_uj=energy, wire_bytes=wire,
                      window_bytes=inside, gpu_us=gpu, rescues=rescue_win, lost_local=rescue_loss)
        if rescue_loss:
            outcomes["lost_"+(loss or branch)] += 1
        outcomes[branch] += 1
    total = dict(totals)
    errors = total["timely_predictions"]-total["timely_correct"]
    misses = n-total["timely_predictions"]
    prediction = sorted(r[3]-r[2] for r in frames if r[4] not in ("abstain", "drop")
                        and r[3]-r[2] <= DEADLINE_US)
    total.update(p99_us=quantile(lat, 99),
                 p99_prediction_us="infinity" if 100*misses > n else quantile(prediction+[math.inf]*misses, 99),
                 timely_error=errors, misses=misses)
    return total, lat, dict(outcomes)


def legacy(work, policy, native=False):
    f = io.StringIO()
    (progressive.simulate if policy == progressive.POLICY else baselines.simulate)(
        work, policy, csv.writer(f), native=native, common=True)
    rows, receipts = [], 0
    for r, frame in zip(csv.reader(f.getvalue().splitlines()), work.frames, strict=True):
        ix, node, at, finish = map(int, r[3:7])
        branch, correct, energy, window = r[7], *map(int, r[8:11])
        wire, depth = map(int, r[12:14])
        gpu = int(r[15])*1000
        receipts += int(r[11]) >= 0
        assert (ix, node, at) == (frame.index, frame.device, frame.arrival)
        why = ("late" if finish-at > DEADLINE_US else branch) if not correct or finish-at > DEADLINE_US else ""
        rows.append((ix, node, at, finish, branch, -1, depth, correct, int(frame.local_ok),
                     energy, wire, window, gpu, why))
    return rows, receipts


def guard_baseline(work, c, control, native=False):
    """Apply the same 10% ledger and observed calibration after service."""
    from experiments import rescue_kernel
    if native:
        from experiments import rescue_native as rescue_kernel
    original, receipts = legacy(work, GUARDED[control], native=native)
    output = original.copy()
    banks = [[rescue.Bank(100, 1000) for _ in range(3)] for _ in range(work.devices)]
    audits = []
    branch_id = {"local":0, "tier1":1, "tier2":2}
    for row in sorted(original, key=lambda r: (r[3], r[0])):
        ix, node, at, finish, branch, _, depth, correct, *tail = row
        while audits and audits[0][0] <= finish:
            _, dev, key, action = heappop(audits)
            banks[dev][key].settle(rescue_kernel, action)
        if branch not in branch_id:
            continue
        model = branch_id[branch]
        f = work.frames[ix]
        d = rescue.DEPTHS.index(depth) if model else 0
        seen = d if model == 1 else 0
        q = f.tier1_q[d-1] if seen else 0
        p = c.probability(model, d, f.local_q, seen, q)
        bank = banks[node][model]
        if finish > at+DEADLINE_US or p < 850 or not bank.reserve(rescue_kernel):
            output[ix] = (ix, node, at, min(finish, at+DEADLINE_US), "abstain", -1, depth, 0,
                          *tail[:-1], "guard10")
        else:
            bank.accepted += 1
            receipts += 1
            heappush(audits, (finish+baselines.FEEDBACK_US, node, model, 2 if correct else 3))
    while audits:
        _, node, model, action = heappop(audits)
        banks[node][model].settle(rescue_kernel, action)
    for cohort in banks:
        for bank in cohort:
            assert not bank.pending and bank.balance == bank.initial+bank.alpha*bank.accepted-1000*bank.wrong >= 0
    return output, receipts


def cell(spec):
    split, scenario, seed, path = spec
    work = workload(scenario, seed, SLOTS)
    c = calibration(scenario)
    out, latency, digests = [], {}, {}
    from experiments.charges import LABEL_BACKHAUL_BYTES
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as journal:
        for policy in POLICIES:
            if policy in NATIVE:
                evidence = rescue.simulate(work, c, policy)
                independent(work, evidence, policy)
                compiled = rescue.simulate(work, c, policy, native=True)
                assert compiled == evidence, (scenario, seed, policy)
                frames = evidence["terminal"]
                if (split, scenario) == ("holdout", "surge"):
                    evidence["middle_certificate"] = certificate(work, evidence, 150*SLOT_US, 300*SLOT_US) if rescue.bank_config(policy)[0] else []
            else:
                evaluate = (lambda native: guard_baseline(work, c, policy, native)) if policy in GUARDED else (
                    lambda native: legacy(work, policy, native))
                frames, receipts = evaluate(False)
                assert (frames, receipts) == evaluate(True), (scenario, seed, policy)
                evidence = {"terminal": frames, "feedback_bytes": receipts*LABEL_BACKHAUL_BYTES}
            digests[policy] = hashlib.sha256(json.dumps(evidence, separators=(",", ":")).encode()).hexdigest()
            window = tuple(r for r in frames if 150*SLOT_US <= r[2] < 300*SLOT_US)
            for cohort, frame_set in zip(COHORTS, (frames, window), strict=True):
                stats, lat, counts = summarize(frame_set)
                assert stats["rescues"]-stats["lost_local"] == stats["timely_correct"]-sum(r[8] for r in frame_set)
                latency[policy, cohort] = lat
                out.append(dict(split=split, scenario=scenario, seed=seed, policy=policy, cohort=cohort,
                                **stats, branches=json.dumps(counts, sort_keys=True)))
            if split != "holdout" or (scenario != "surge" and policy not in (rescue.FINAL, rescue.STRICT)):
                continue
            journal.write((json.dumps(dict(split=split, scenario=scenario, seed=seed, policy=policy,
                                           **evidence), separators=(",", ":"))+"\n").encode())
    return out, latency, digests


def distribution(rows, lats, cutoff):
    return np.array([(r["timely_correct"], len(l)-np.searchsorted(l, cutoff, side="right"),
                      r["energy_uj"], r["wire_bytes"], r["timely_error"], r["timely_predictions"])
                     for r, l in zip(rows, lats, strict=True)], dtype=float)


def aggregate(rows, lat, cutoff):
    totals = distribution(rows, lat, cutoff).sum(axis=0)
    return totals/sum(r["offers"] for r in rows)


def weights_json(weights, policies):
    return {p: float(w) for p, w in zip(policies, weights, strict=True) if w > 1e-9}


def resources(point, budget):
    values = point[1:4]
    return list(map(float, values)), list(map(float, np.array(budget)-values))


def pooled_p99(lats):
    return quantile(sorted(x for row in lats for x in row), 99)


def interval(values, draws):
    return [float(values.mean()), *map(float, np.quantile(values[draws].mean(axis=1), [.025,.975]))]


def contrasts(rows, training_mix):
    result = []
    rng = np.random.default_rng(0x4533)
    for split, scenario, cohort in sorted({k[:3] for k in rows}):
        ours = rows[split, scenario, cohort, rescue.FINAL]
        n = np.array([r["offers"] for r in ours])
        y = np.array([r["timely_correct"] for r in ours])/n
        draws = rng.integers(len(y), size=(REPLICATES, len(y)))
        values = {p: np.array([r["timely_correct"] for r in rows[split, scenario, cohort, p]])/n for p in HULL}
        values[ORACLE] = np.array([r["timely_correct"] for r in rows[split, scenario, cohort, ORACLE]])/n
        if scenario == "surge":
            values["Training mixture"] = sum(weight*values[p] for p, weight in training_mix.items())
        for p, ref in values.items():
            delta = y-ref
            mean, low, high = interval(delta, draws)
            result.append(dict(split=split, scenario=scenario, cohort=cohort, comparator=p,
                               seeds=len(y), delta=mean, ci_low=low, ci_high=high,
                               p_sign=sign_test(delta), p_holm=""))
    holm(result)
    return result


def frontier(rows, lats):
    points = {}
    for split, scenario, cohort in sorted({k[:3] for k in rows}):
        prefix = (split, scenario, cohort)
        for p in POLICIES:
            assert [r["offers"] for r in rows[(*prefix, p)]] == [r["offers"] for r in rows[(*prefix, LOCAL)]]
        matched = pooled_p99(lats[(*prefix, rescue.FINAL)])
        for cutoff in sorted({matched, 100000, 200000, 250000, 300000}):
            a = np.array([aggregate(rows[(*prefix, p)], lats[(*prefix, p)], cutoff) for p in HULL])
            ours = aggregate(rows[(*prefix, rescue.FINAL)], lats[(*prefix, rescue.FINAL)], cutoff)
            key = (*prefix, cutoff)
            points[key] = []
            for name, budget, risk in (("fixed", PRESET, None),
                                       ("deployment-baselines", PRESET, None),
                                       ("matched", (.01, ours[2], ours[3]), None),
                                       ("deployment-matched", (.01, ours[2], ours[3]), None),
                                       ("risk", PRESET, RISK), ("risk80", PRESET, (.10, .80)),
                                       ("zero-wire", (.01, PRESET[1], 0), None)):
                policies = HULL
                points_here = a
                if name in ("deployment-baselines", "deployment-matched"):
                    policies = DEPLOYMENT
                    points_here = a[[HULL.index(p) for p in policies]]
                w = mixture(points_here, budget, risk)
                winner = points_here.T @ w if w is not None else None
                points[key].append(dict(split=split, scenario=scenario, cohort=cohort, cutoff_us=cutoff,
                                        candidate_pooled_p99_us=matched, budget=name, constraints=budget,
                                        candidate=list(ours), optimum=list(winner) if winner is not None else None,
                                        gap=float(ours[0]-winner[0]) if winner is not None else None,
                                        weights=weights_json(w, policies) if w is not None else {}))
    return points


def bootstrap_hull(rows, lats, samples=512):
    key = ("holdout", "surge", "full")
    ours_rows = rows[(*key, rescue.FINAL)]
    ours_lats = lats[(*key, rescue.FINAL)]
    rng = np.random.default_rng(0xB452)
    n = np.array([r["offers"] for r in ours_rows])
    draws = rng.multinomial(len(n), np.full(len(n), 1/len(n)), size=samples)
    fixed = np.stack([distribution(rows[(*key, p)], lats[(*key, p)], 300000) for p in (*HULL, rescue.FINAL)], axis=1)
    grid = np.unique(np.concatenate(ours_lats))
    cdf = np.stack([np.searchsorted(lat, grid, side="right") for lat in ours_lats])
    gaps = {k: [] for k in ("fixed", "matched", "deployment-fixed", "deployment-matched")}
    dep = [HULL.index(p) for p in DEPLOYMENT]
    for sample in draws:
        offers = sample @ n
        fixed_sample = np.einsum("s,spk->pk", sample, fixed)/offers
        cutoff = grid[np.searchsorted(sample @ cdf, (99*offers+99)//100)]
        cdf_sample = np.array([sum(s*np.searchsorted(lat, cutoff, side="right")
                                   for s, lat in zip(sample, lats[(*key, p)], strict=True))
                               for p in (*HULL, rescue.FINAL)])
        matched = fixed_sample.copy()
        matched[:, 1] = 1-cdf_sample/offers
        for kind, sample_points, budget in (
                ("fixed", fixed_sample, PRESET), ("matched", matched, (.01, matched[-1, 2], matched[-1, 3]))):
            w = mixture(sample_points[:-1], budget)
            assert w is not None
            gaps[kind].append(float(sample_points[-1, 0]-sample_points[:-1, 0] @ w))
            dep_points = sample_points[dep]
            dep_w = mixture(dep_points, budget)
            assert dep_w is not None
            gaps["deployment-"+kind].append(float(sample_points[-1, 0]-dep_points[:, 0] @ dep_w))
    return dict(samples=samples, seed=0xB452,
                intervals={k: list(map(float, np.quantile(v, [.025,.975]))) for k, v in gaps.items()})


def check_causality():
    work = workload("surge", 5000, 90)
    c = calibration("surge")
    changed = replace(work, frames=tuple(replace(f, local_ok=not f.local_ok,
                      tier1_ok=tuple(not x for x in f.tier1_ok),
                      tier2_ok=tuple(not x for x in f.tier2_ok)) for f in work.frames))
    a, b = (rescue.simulate(w, c, rescue.BYPASS) for w in (work, changed))
    for field in ("packets", "launches", "epochs"):
        assert a[field] == b[field], ("outcome leak", field)
    for first, second in zip(a["terminal"], b["terminal"], strict=True):
        assert first[:7] == second[:7] and first[9:13] == second[9:13]
    cut = 30*SLOT_US
    future = replace(work, capacity=work.capacity[:30]+tuple(reversed(work.capacity[30:])),
                     faded=work.faded[:30]+tuple(reversed(work.faded[30:])))
    a, b = (rescue.simulate(w, c) for w in (work, future))
    for field, when in (("packets", 6), ("launches", 0), ("terminal", 3), ("bank_events", 0)):
        prior_a = [e for e in a[field] if e[when] < cut]
        prior_b = [e for e in b[field] if e[when] < cut]
        if field == "packets":
            # Actual completion and arrival-window bytes are recorded retrospectively.
            prior_a, prior_b = ([p[:8]+p[9:10]+p[12:14] for p in traces] for traces in (prior_a, prior_b))
        assert prior_a == prior_b, ("future trace leak", field)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    check_causality()
    out, temp = ROOT/"results", ROOT/".build/rescue"
    temp.mkdir(parents=True, exist_ok=True)
    specs = [(split, s, seed, str(temp/f"{split}-{s}-{seed}.gz"))
             for split, scenarios, seeds in (
                 ("development", ("surge",), DEV_SEEDS),
                 ("historical", SCENARIOS[:4], range(24)),
                 ("holdout", SCENARIOS, EVAL_SEEDS))
             for s in scenarios for seed in seeds]
    rows, lats, all_rows, native = {}, {}, [], {}

    def ingest(pool, group_specs, journal):
        for (split, scenario, seed, path), (group, latency, digest) in zip(group_specs, pool.map(cell, group_specs), strict=True):
            all_rows.extend(group)
            native[f"{split}/{scenario}/{seed}"] = digest
            for row in group:
                p, cohort = row["policy"], row["cohort"]
                key = (split, scenario, cohort, p)
                rows.setdefault(key, []).append(row)
                lats.setdefault(key, []).append(latency[p, cohort])
            with open(path, "rb") as source:
                while chunk := source.read(1024*1024):
                    journal.write(chunk)
            os.unlink(path)

    freeze_path = out/"evaluation_freeze.json"
    with ProcessPoolExecutor(max_workers=args.workers) as pool, (temp/"journal.gz").open("wb") as journal:
        ingest(pool, specs[:len(DEV_SEEDS)], journal)
        fit_prefix = ("development", "surge", "full")
        fits = {}
        for name, policies in (("full", HULL), ("deployment", DEPLOYMENT)):
            dev = np.array([aggregate(rows[(*fit_prefix, p)], lats[(*fit_prefix, p)], 300000) for p in policies])
            w = mixture(dev, FIT_BUDGET)
            assert w is not None
            point = dev.T @ w
            values, slack = resources(point, PRESET)
            fits[name] = dict(weights=weights_json(w, policies), development=list(point),
                              development_resources=values, development_slacks=slack)
        sources = sorted((ROOT/"experiments").glob("*.py"))+[
            ROOT/"docs/FINAL_EVALUATION.md", ROOT/"scripts/run_rescue.py", ROOT/"scripts/rescue_evidence.py",
            ROOT/"scripts/rescue_bound.py", *sorted((ROOT/"data").glob("*.csv*")), ROOT/"data/digit_heads.json"]
        hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
        freeze = dict(schema=1, commitment_date_utc="2026-12-03", fit_seeds=list(DEV_SEEDS),
                      holdout_seeds=list(EVAL_SEEDS), resource_limits=PRESET, fit_limits=FIT_BUDGET,
                      fit=fits, source_data_sha256=hashes, comparator_sets=dict(full=HULL, deployment=DEPLOYMENT),
                      contrasts=[LOCAL,"Training mixture"], paired_family="all published scenario/cohort comparisons")
        frozen_bytes = json.dumps(freeze, indent=2, sort_keys=True)+"\n"
        if freeze_path.exists():
            assert freeze_path.read_text() == frozen_bytes, "evaluation freeze changed; a new study requires fresh seeds"
        else:
            freeze_path.write_text(frozen_bytes)
        print(f"Frozen development fits and holdout seed commitment {hashlib.sha256(frozen_bytes.encode()).hexdigest()}", flush=True)
        ingest(pool, specs[len(DEV_SEEDS):], journal)
    (temp/"journal.gz").replace(out/"rescue_journal.jsonl.gz")
    front = frontier(rows, lats)
    for record in fits.values():
        weights = record["weights"]
        holdout = np.array([aggregate(rows["holdout", "surge", "full", p],
                                      lats["holdout", "surge", "full", p], 300000) for p in weights])
        observed = holdout.T @ np.array(list(weights.values()))
        values, slack = resources(observed, PRESET)
        record.update(holdout=list(observed), resource_values=values, resource_slacks=slack, feasible=min(slack)>=-1e-8)
    train = fits["full"]["weights"]
    slack = fits["full"]["resource_slacks"]
    effects = contrasts(rows, train)
    write_csv(out/"rescue_runs.csv", all_rows, ())
    write_csv(out/"rescue_paired.csv", effects, ())
    designated = [r for r in effects if (r["split"],r["scenario"],r["cohort"],r["comparator"]) in
                  {("holdout","surge","full",LOCAL), ("holdout","surge","full","Training mixture")}]
    assert len(designated) == 2
    fixed = front["holdout", "surge", "full", 300000][0]
    matched = next(r for key, group in front.items() for r in group
                   if key[:3] == ("holdout", "surge", "full") and r["cutoff_us"] == r["candidate_pooled_p99_us"]
                   and r["budget"] == "matched")
    result = dict(protocol="docs/FINAL_EVALUATION.md", fit_seeds=list(DEV_SEEDS), holdout_seeds=list(EVAL_SEEDS),
                  resource_limits=PRESET, risk_limits=RISK, comparators=list(HULL), fixed=fixed, matched=matched,
                  training_mixture=fits["full"], development_fits=fits, fit_limits=FIT_BUDGET,
                  deployment_comparators=DEPLOYMENT,
                  freeze_sha256=hashlib.sha256(frozen_bytes.encode()).hexdigest(),
                  primary_contrasts=designated, empirical_frontiers=[r for group in front.values() for r in group],
                  offline_upper_bound=upper_bound(PRESET[1], PRESET[2]),
                  hull_bootstrap=bootstrap_hull(rows, lats), native_frames={k:v for k,v in native.items()})
    observed = fits["full"]["holdout"]
    candidate_slack = resources(fixed["candidate"], PRESET)[1]
    result["candidate_fixed_slacks"] = candidate_slack
    result["pooled_latency"] = {}
    # Only the terminal ranking determines the quantile when <=1% are missing;
    # the per-frame prediction ranking itself is recovered from the sealed journal.
    from collections import defaultdict
    prediction_times = defaultdict(list)
    with gzip.open(out/"rescue_journal.jsonl.gz", "rt") as journal:
        for line in journal:
            row = json.loads(line)
            if row["scenario"] != "surge":
                continue
            prediction_times[row["policy"]].extend(
                r[3]-r[2] if r[4] not in ("abstain","drop") and r[3]-r[2] <= DEADLINE_US else math.inf
                for r in row["terminal"])
    for policy in POLICIES:
        times = sorted(prediction_times[policy])
        pred = quantile(times, 99)
        result["pooled_latency"][policy] = dict(terminal_p99_us=pooled_p99(lats["holdout","surge","full",policy]),
                                                prediction_p99_us=pred if pred != math.inf else "infinity")
    result["endpoints"] = {row["comparator"]: bool(row["ci_low"] > 0 and row["p_holm"] < .05
                           and min(candidate_slack) >= -1e-8
                           and (row["comparator"] != "Training mixture" or min(slack) >= -1e-8))
                           for row in designated}
    result["primary_passed"] = all(result["endpoints"].values())
    (out/"rescue_frontier.json").write_text(json.dumps(result, indent=2)+"\n")
    print(f"Rescue audit: {len(specs)} paired native replay cells; primary endpoint {result['primary_passed']}; "
          f"fixed hull gap {fixed['gap']:+.4%}; candidate-matched hull gap {matched['gap']:+.4%}")
    assert result["endpoints"][LOCAL]
    # The audit verifies evidence integrity regardless of the measured sign of the
    # broader comparator gap. The preregistered scientific decision stays explicit.



if __name__ == "__main__":
    main()
