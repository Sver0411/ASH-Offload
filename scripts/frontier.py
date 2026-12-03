"""Optimize the empirical baseline mixture at Track B's measured P99 and resource budget."""
from array import array
from dataclasses import dataclass, field
import csv
from fractions import Fraction
import gzip
from itertools import combinations
import json
from math import ceil

from check_release import BASELINES, CANDIDATE, ROOT, SCENARIOS


@dataclass
class Sample:
    latency: array = field(default_factory=lambda: array("q"))
    timely: int = 0
    correct: int = 0
    bytes: int = 0
    energy: int = 0


def best_mix(points, late_limit, resource_limit):
    """Vertices have at most three positive weights for these two inequalities."""
    best = None
    for size in (1, 2, 3):
        for names in combinations(points, size):
            vectors = [points[name] for name in names]
            for active in combinations((0, 1), size-1):
                matrix = [[Fraction(1)]*size + [Fraction(1)]]
                for j in active:
                    limit = (late_limit, resource_limit)[j]
                    matrix.append([Fraction(v[j]) for v in vectors] + [Fraction(limit)])
                for col in range(size):
                    pivot = next((r for r in range(col, size) if matrix[r][col]), None)
                    if pivot is None:
                        break
                    matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
                    matrix[col] = [c/matrix[col][col] for c in matrix[col]]
                    for r in range(size):
                        if r != col:
                            factor = matrix[r][col]
                            matrix[r] = [a-factor*b for a, b in zip(matrix[r], matrix[col])]
                else:
                    weights = [r[-1] for r in matrix]
                    if min(weights) < 0:
                        continue
                    late, resource, correct = (sum(w*v[j] for w, v in zip(weights, vectors))
                                               for j in range(3))
                    if late <= late_limit and resource <= resource_limit and (best is None or correct > best[0]):
                        best = correct, {p: w for p, w in zip(names, weights) if w}, late, resource
    if best is None:
        raise ValueError("No feasible baseline mixture")
    return best


def frontier():
    periods = [(s, "full") for s in SCENARIOS] + [("surge", "middle")]
    policies = (*BASELINES, CANDIDATE)
    samples = {period: {p: Sample() for p in policies} for period in periods}
    with gzip.open(ROOT/"results/evidence.csv.gz", "rt") as source:
        for row in csv.DictReader(source):
            scenario, policy = row["scenario"], row["policy"]
            slot = int(row["arrival_us"])//100_000
            windows = ["full"]
            if scenario == "surge" and 150 <= slot < 300:
                windows.append("middle")
            latency = int(row["finish_us"]) - int(row["arrival_us"])
            for window in windows:
                s = samples[scenario, window][policy]
                s.latency.append(latency)
                s.correct += int(row["correct"])
                s.timely += latency <= 300_000 and int(row["correct"])
                s.bytes += int(row["total_uplink_bytes"])
                s.energy += int(row["energy_uj"])
    rows = []
    for (scenario, period), data in samples.items():
        ours = data[CANDIDATE]
        n = len(ours.latency)
        assert n and all(len(s.latency) == n for s in data.values())
        q99 = sorted(ours.latency)[ceil(Fraction(99*n, 100))-1]
        late = {p: sum(v > q99 for v in s.latency) for p, s in data.items()}
        for cost in ("bytes", "energy"):
            points = {p: (late[p], getattr(data[p], cost), data[p].timely)
                      for p in BASELINES if p != "Hindsight-Oracle"}
            budget = getattr(ours, cost)
            best, weights, tail, cost_used = best_mix(points, Fraction(n, 100), budget)
            eventual_points = {p: (v[0], v[1], data[p].correct) for p, v in points.items()}
            eventual, eventual_weights, *_ = best_mix(eventual_points, Fraction(n,100), budget)
            delta = (ours.timely - best)/n
            rows.append(dict(scenario=scenario, period=period, frames=n, resource=cost,
                             candidate_p99_ms=q99/1000, candidate_budget_per_frame=budget/n,
                             candidate_timely=ours.timely/n, mixture_timely=float(best/n),
                             margin_pp=float(100*delta), strictly_above=delta>0,
                             candidate_eventual=ours.correct/n, mixture_eventual=float(eventual/n),
                             eventual_margin_pp=float(100*(ours.correct-eventual)/n),
                             eventual_mixture_weights={p: str(w) for p,w in eventual_weights.items()},
                             mixture_weights={p: str(w) for p, w in weights.items()},
                             mixture_probability_above_p99=float(tail/n),
                             mixture_resource_per_frame=float(cost_used/n)))
    return rows


if __name__ == "__main__":
    # An interior intersection is strictly best in this exact, three-policy check.
    tiny = {"a": (0, 0, 0), "b": (3, 0, 3), "c": (0, 3, 3)}
    optimum, weights, *_ = best_mix(tiny, 1, 1)
    assert optimum == 2 and set(weights.values()) == {Fraction(1, 3)}
    result = frontier()
    path = ROOT/"results/frontier.json"
    path.write_text(json.dumps(result, indent=2)+"\n")
    for row in result:
        print(row["scenario"], row["period"], row["resource"], f'{row["margin_pp"]:+.3f} pp')
