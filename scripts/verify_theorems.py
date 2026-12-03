#!/usr/bin/env python3
"""Finite exact checks for the proofs. Uses the shipped integer policy kernel."""
import argparse
from collections import Counter, defaultdict, deque
from bisect import bisect_left, bisect_right
import csv
import gzip
from fractions import Fraction
from itertools import combinations, groupby, product
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.index import (  # noqa: E402
    FLOOR, GAIN_Q, V, best_arm, forecast, gain, gate_eligible, heavy_forecast, update_risk,
)

PPM = 1_000_000


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def risk_graph():
    """Induct over the entire reachable graph, including non-FIFO feedback."""
    rows = []
    for alpha, limit in product((0, PPM // 4, PPM), (0, 1, 2)):
        k, floor = 255, 32
        start = (0, ())
        frontier, visited = deque([start]), {start}
        edges = reorders = refusals = 0
        while frontier:
            x, pending = frontier.popleft()
            credit = x + (PPM-alpha)*len(pending)
            hidden = x + sum(y*PPM-alpha for y in pending)
            check(k*credit <= 255*PPM+k*(PPM-alpha)*limit, "pending-credit invariant")
            check(-alpha*limit <= hidden <= credit, "two-sided hidden potential")
            successors = []
            if len(pending) < limit:
                for margin in (0, 32, 128, 255):
                    allowed = gate_eligible(margin, floor, k, x)
                    check(allowed == (margin >= floor and margin*PPM >= k*x), "gate")
                    if allowed:
                        for y in (0, 1):
                            successors.append((x, pending+(y,), y*PPM-alpha))
                    else:
                        refusals += 1
            for pos, y in enumerate(pending):
                after = update_risk(x, y, alpha)
                check(after == max(0, x+y*PPM-alpha), "audit update")
                successors.append((after, pending[:pos]+pending[pos+1:], 0))
                reorders += pos != 0
            for new_x, new_pending, admitted_loss in successors:
                new_hidden = new_x + sum(y*PPM-alpha for y in new_pending)
                check(new_hidden >= hidden+admitted_loss, "excess-error potential")
                state = (new_x, new_pending)
                if state not in visited:
                    visited.add(state)
                    frontier.append(state)
                edges += 1
        rows.append(dict(alpha_ppm=alpha, pending_cap=limit, states=len(visited),
                         edges=edges, refusals=refusals, non_fifo_audits=reorders))
    return rows


def shifted_gate():
    """Check every interval on a delayed shift and the sharp all-error example."""
    alpha, k, pending_cap = 100_000, GAIN_Q, 4
    x, pending, cumulative = 0, [], [(0, 0, 0)]
    for t in range(120):
        for _, y in reversed([item for item in pending if item[0] == t]):
            x = update_risk(x, y, alpha)
        pending = [item for item in pending if item[0] != t]
        y = int(35 <= t < 80 or t in (7, 19))
        margin = 255 if t % 8 else 0
        admitted = gate_eligible(margin, FLOOR[0], k, x)
        if admitted:
            pending.append((t+1+(t % pending_cap), y))
        check(len(pending) <= pending_cap, "audit lag")
        a, e, h = cumulative[-1]
        cumulative.append((a+admitted, e+admitted*y, h+y))
    windows = 0
    for i, j in combinations(range(len(cumulative)), 2):
        a, e, h = (b-c for b, c in zip(cumulative[j], cumulative[i]))
        n = j-i
        # Integer units of 1/(k*PPM). Prefix has smaller constant.
        b_num = 255*PPM+k*pending_cap*(PPM-alpha if i == 0 else PPM)
        check(k*(e*PPM-alpha*a) <= b_num, "interval selective rate")
        check(k*(PPM-alpha)*(n-a) >= k*(h*PPM-alpha*n)-b_num,
              "necessary abstention under counterfactual error load")
        windows += 1

    exact = (255*PPM)//(k*(PPM-alpha))+1
    x = 0
    accepted = 0
    for t in range(1000):
        if gate_eligible(255, FLOOR[0], k, x):
            accepted += 1
            x = update_risk(x, int(t < 500), alpha)
    check(accepted == exact and k*x > 255*PPM, "sharp closure then recovery refusal")
    return dict(windows_checked=windows, shifted_offers=120, shifted_accepted=cumulative[-1][0],
                synchronous_all_wrong_admissions=exact, correct_recovery_offers_declined=500)


def coverage_yield():
    """Two independent synchronous ledgers during 32 two-device bursts."""
    debts = [0, 0]
    n = errors = 0
    alpha, rate = 80_000, GAIN_Q
    for burst in range(32):
        for i in range(2):
            check(gate_eligible(200, FLOOR[1], rate, debts[i]), "coarse coverage condition")
            y = int((burst+i) % 16 == 0)
            errors += y
            n += 1
            debts[i] = update_risk(debts[i], y, alpha)
    b_per_gate = Fraction(255, rate)+1-Fraction(alpha, PPM)
    lower = (1-Fraction(alpha, PPM))*n-2*b_per_gate
    # Both compact items fit per deadline, at most one fixed rich item does.
    check(n-errors >= lower > n//2, "certified strict surge separation")
    return dict(offered=n, timely_coarse_correct=n-errors, rich_timely_upper_limit=n//2,
                coarse_timely_lower_bound=str(lower))


def single_grant():
    """Include tied scores, unpriced work, unequal work, and the null action."""
    score_vectors = 0
    for d0, d1, d2, q in product((-1, 0, 2, 6, 10), (-2, 0, 2, 5), (0, 3), (0, 1, 3)):
        sample = [(d0, 2, 4, 2), (d1, 1, 3, 1), (d2, 3, 4, 0)]
        for arms in (sample, sample[::-1]):
            chosen = best_arm(arms, q)
            values = [d-q*a for d, a, _, _ in arms]
            m = max([0]+values)
            if m == 0:
                check(chosen == -1, "strict passive tie")
            else:
                eligible = [i for i in range(len(arms)) if values[i] == m]
                expected = min(eligible, key=lambda i: arms[i][2:])
                check(chosen == expected, "exact one-grant optimum and tie order")
            score_vectors += 1
    check(best_arm([], 9) == -1, "empty batch")
    sample = [(6, 2, 0, 0), (10, 5, 0, 1)]
    check(best_arm(sample, 1) == 1 and Fraction(6, 2) > Fraction(10, 5),
          "unequal-work ratio counterexample")

    # The exact finite-chain subsidy index is the maximum average reward of
    # an active prefix when rewards and elapsed stages are deterministic.
    subsidies_checked = 0
    for rewards in product(range(-2, 4), repeat=3):
        critical = max(Fraction(sum(rewards[:k]), k) for k in range(1, 4))
        for subsidy2 in range(-6, 10):
            subsidy = Fraction(subsidy2, 2)
            value = 0
            for reward in reversed(rewards):
                value = max(0, reward-subsidy+value)
            check((value > 0) == (subsidy < critical), "rested-chain indexability")
            subsidies_checked += 1
    rewards = (-1, 6)
    check(max(Fraction(sum(rewards[:k]), k) for k in (1, 2)) == Fraction(5, 2),
          "myopic versus full-chain index")
    return dict(batch_price_cases=score_vectors, rested_chain_subsidy_cases=subsidies_checked,
                unequal_work_example={"gain": [6, 10], "air": [2, 5], "q": 1,
                                      "maximum_surplus_arm": 1, "maximum_ratio_arm": 0},
                chain_counterexample={"rewards": list(rewards), "one_step": -1, "full_chain": "5/2"})


def resource_bounds():
    scalar_cases = 0
    for queue, arrival, service in product(range(9), range(6), range(7)):
        nxt = max(0, queue-service)+arrival
        check(nxt*nxt-queue*queue <= arrival**2+service**2+2*queue*(arrival-service),
              "service-before-admission queue inequality")
        u = arrival-service
        check(max(0, queue+u)**2-queue*queue <= u*u+2*queue*u, "energy drift inequality")
        scalar_cases += 1

    # Two eligible devices. At most one grant. Each active incurs one unit
    # on both servers, uses two energy units and reduces penalty by two.
    # One fair random grant per slot realizes p*=2, with zero expected net
    # inputs. Doing nothing gives p_epsilon=4 and epsilon=1 on all queues.
    b = 3
    horizon = 512
    rows = []
    for v in (1, 2, 8, 32):
        q = h = 0
        z, energy = [0, 0], [0, 0]
        penalty = backlog = 0
        for t in range(1, horizon+1):
            arms = [(gain(v, 2, 0, h, 1, z[i], 2), 1, 0, i) for i in range(2)]
            chosen = best_arm(arms, q)
            send = int(chosen >= 0)
            penalty += 4-2*send
            backlog += q+h+sum(z)
            q, h = max(0, q-1)+send, max(0, h-1)+send
            for i in range(2):
                charge = 2*int(i == chosen)
                energy[i] += charge
                z[i] = max(0, z[i]+charge-1)
                check(energy[i] <= t+z[i], "per-node energy balance")
            check(v*(penalty-2*t) <= b*t, "finite horizon penalty")
            check(backlog <= (b+v*(4-2))*t, "finite horizon strong stability")
        rows.append(dict(v=v, horizon=horizon, penalty=penalty/horizon,
                         mean_backlog=backlog/horizon, terminal_energy_debts=z))
    return dict(scalar_drift_cases=scalar_cases, finite_prefixes=horizon*len(rows),
                one_grant_optimum=2, B=b, slater_epsilon=1, finite_runs=rows)


def separation():
    """Exact distribution over a synchronized two-node burst with one optional residual."""
    clear = Fraction(1, 4)
    r = Fraction(15, 16)
    # One identical 2-bit residual of 4096 elements + 32-byte header.
    air = (32+1024+255)//256
    scores = {}
    for depth, margin, eligible in ((0, 100, False), (1, 200, True), (2, 255, True)):
        check(gate_eligible(margin, FLOOR[int(depth > 0)], GAIN_Q, 0) == eligible,
              "witness gate eligibility")
        projected = (3*margin+185)//4 if depth == 0 else min(255, margin+(10, 4)[depth-1])
        reject = not gate_eligible(projected, FLOOR[1], GAIN_Q, 0)
        p0, p1 = forecast(depth, margin, eligible, 36, 0, reject)
        heavy_saving = 0
        if depth:
            heavy_cost = heavy_forecast(depth, margin, 182, 0)
            heavy_saving = max(0, gain(V, p0, heavy_cost, 0, 182, 0, 0))
        d = gain(V, p0, p1, 0, 36, 0, 0)-heavy_saving
        # The 4->8 residual uses four additional bits per value.
        a = air if depth < 2 else (32+2048+255)//256
        scores[str(depth)] = {}
        for name, q in (("clear", 0), ("busy", 6000)):
            winner = best_arm([(d, a, 0, 0)], q)
            expected = depth == 0 or (depth == 1 and name == "clear")
            check((winner == 0) == expected, "prefix witness score crossing")
            scores[str(depth)][name] = d-q*a

    def evaluate(clear_mask, busy_mask):
        distribution = Counter()
        total_e = total_y = 0
        for busy, mask, state_mass in ((False, clear_mask, clear), (True, busy_mask, 1-clear)):
            for i, enrich in enumerate(mask):
                mass = state_mass/2
                t = (450+36*i if busy else 150+36*i) if enrich else 75+36*i
                distribution[t] += mass
                total_y += mass*(1 if enrich else r)*int(t <= 300)
                total_e += mass*int(enrich)
        cdf = 0
        for t in sorted(distribution):
            cdf += distribution[t]
            if cdf >= Fraction(99, 100):
                return total_y, total_e, t

    adaptive = evaluate((1, 1), (0, 0))
    check(adaptive == (Fraction(61, 64), clear, 186), "adaptive witness")
    rows = []
    for mask in product((0, 1), repeat=2):
        y, e, t = evaluate(mask, mask)
        f = Fraction(sum(mask), 2)
        check(adaptive[0]-y == clear*(1-f)*(1-r)+(1-clear)*f*r, "yield difference")
        check(e-adaptive[1] == f-clear, "energy difference")
        if f > clear:
            check(y < adaptive[0] and e > adaptive[1] and t > adaptive[2],
                  "all three strict Pareto coordinates")
        rows.append(dict(mask=list(mask), yield_fraction=str(y), extra_slices=str(e), p99_ms=t))

    # Blind half split sends exactly four, with uniformly placed two hard items.
    # If the remaining work needs one rich packet, the residual window fits one.
    devices = range(8)
    hard_sets = [set(h) for h in combinations(devices, 2)]
    placements = 0
    for mask in combinations(devices, 4):
        correct_upper = sum(6+len(set(mask) & hard) for hard in hard_sets)
        check(Fraction(correct_upper, len(hard_sets)) == 7, "fixed half split")
        placements += len(hard_sets)
    # Negative control for inferring timely benefit from mere error control.
    # A prompt abstaining policy has latency 33, zero timely yield and zero TX.
    check(evaluate((0, 0), (0, 0))[1] < adaptive[1], "always-stop energy counterexample")
    return dict(prefix_surplus=scores, grant_air_units=air, coupled_yield=str(adaptive[0]),
                coupled_mean_extra_slices=str(adaptive[1]), coupled_p99_ms=adaptive[2],
                blind_masks=rows, blind_half_split_hard_placements=placements)


def replay_witness():
    """Two equally probable physical workloads, fresh prices, all policy decisions unmodified."""
    from experiments import baselines, progressive
    from experiments.profiles import Frame, Workload

    class Evidence:
        def __init__(self):
            self.rows = []

        def writerow(self, row):
            self.rows.append(dict(zip(baselines.EVIDENCE_FIELDS, row, strict=True)))

    names = ("Always-Local-MCU", "Always-Edge-Heavy", "Static-Confidence-Exit",
             "Online-Conformal-NoQueue", "Lyapunov-NoConformal", "Greedy-Energy-Min",
             "Static-Split-50", "Hindsight-Oracle")
    policies = ((progressive.POLICY, progressive.simulate), *((p, baselines.simulate) for p in names))
    pooled = {name: [] for name, _ in policies}
    episodes = {}
    for label, units, base_ok in (("tight", 5, True), ("loose", 16, False)):
        fs = tuple(Frame(i, i, 0, True, 100, False, (180, 255, 255), (base_ok, True, True),
                         (base_ok, True, True), 4096, i == 0) for i in range(2))
        w = Workload("theory_burst", 0, 2, (256*units,)*20, (False,)*20, fs, 36, 182)
        episodes[label] = {}
        for p, replay in policies:
            sink = Evidence()
            replay(w, p, evidence_writer=sink)
            pooled[p].extend(sink.rows)
            episodes[label][p] = [r["finish_us"] for r in sink.rows]
    candidate = progressive.POLICY
    def point(rows):
        latency = [r["finish_us"]-r["arrival_us"] for r in rows]
        return dict(frames=len(rows), eventual=sum(r["correct"] for r in rows),
                    timely=sum(r["correct"] for r, t in zip(rows, latency) if t <= 300_000),
                    p99_us=max(latency), above_candidate_p99=sum(t > 234800 for t in latency),
                    energy_uj=sum(r["energy_uj"] for r in rows),
                    bytes=sum(r["total_uplink_bytes"] for r in rows))
    points = {name: point(rows) for name, rows in pooled.items()}
    ours = points[candidate]
    check((ours["timely"], ours["p99_us"], ours["energy_uj"], ours["bytes"]) ==
          (4, 234800, 44838, 6336), "physical burst witness")
    for p in ("Static-Confidence-Exit", "Online-Conformal-NoQueue"):
        b = points[p]
        check(ours["timely"] > b["timely"] and ours["energy_uj"] < b["energy_uj"] and
              ours["p99_us"] < b["p99_us"], "strict comparison against named baseline")

    # Exact dual certificate in four-frame counts. Greedy and static confidence
    # saturate y<=2+tail. Tail<=4/100 under the desired quantile.
    feasible = [points[p] for p in names if p != "Hindsight-Oracle"]
    check(all(b["timely"] <= 2+b["above_candidate_p99"] for b in feasible),
          "baseline convex hull upper-bound certificate")
    weights = {"Greedy-Energy-Min": Fraction(24, 25), "Static-Confidence-Exit": Fraction(1, 25)}
    def mix(key):
        return sum(w*points[p][key] for p, w in weights.items())
    check(mix("above_candidate_p99") == Fraction(4, 100) and
          mix("timely")/4 == Fraction(51, 100), "mixture attains the upper bound")
    check(mix("bytes") <= ours["bytes"] and mix("energy_uj") <= ours["energy_uj"],
          "simultaneous resource budget feasibility")
    return dict(episode_response_us=episodes, pooled=points,
                optimal_baseline_mix={p: str(w) for p, w in weights.items()},
                optimal_mix_timely="51/100", candidate_minus_mix_timely="49/100",
                mixture_energy_uj_per_four=str(mix("energy_uj")), mixture_bytes_per_four=str(mix("bytes")))


def released_risk(out):
    """Independently check every resolved time cut of every audited release ledger."""
    def cell(row):
        return row["scenario"], row["seed"], row["policy"]
    with (out/"audit.csv").open() as f:
        ledger = {(cell(r),int(r["device"]),int(r["tier"])):r for r in csv.DictReader(f)}
    accepted = cuts = empty = 0
    with gzip.open(out/"evidence.csv.gz","rt") as f:
        for run, records in groupby(csv.DictReader(f),cell):
            groups = defaultdict(list)
            for row in records:
                tier = int(row["cert_tier"])
                if tier >= 0:
                    check(row["outcome"] == ("local","tier1")[tier],"certificate tier")
                    groups[int(row["device"]),tier].append((int(row["finish_us"]),1-int(row["correct"])))
            for (device,tier), events in groups.items():
                r = ledger.pop((run,device,tier))
                alpha, gain_q, pending = (int(r[k]) for k in ("risk_ppm","rate_q","outstanding_peak"))
                prefix_bound = 255*PPM//gain_q + (PPM-alpha)*pending
                check(prefix_bound==int(r["bound_ppm"]),"release certificate formula")
                check(sum(loss for _,loss in events)==int(r["errors"]),"release audited errors")
                check(len(events)==int(r["accepted"]),"release accepted count")
                events.sort()
                times = [t for t,_ in events]
                low_peak = high_peak = excess = minimum = 0
                for t,at_t in groupby(events,key=lambda e:e[0]):
                    batch = list(at_t)
                    # Labels at exactly t can be processed on either side of a simultaneous decision.
                    right = bisect_right(times,t)
                    low_peak = max(low_peak,right-bisect_right(times,t-200_000))
                    high_peak = max(high_peak,right-bisect_left(times,t-200_000))
                    excess += PPM*sum(loss for _,loss in batch)-alpha*len(batch)
                    check(excess<=prefix_bound,"release prefix selective risk")
                    check(excess-minimum<=255*PPM//gain_q+PPM*pending,"release interval selective risk")
                    minimum=min(minimum,excess)
                    cuts+=1
                check(low_peak <= pending <= high_peak,"release outstanding-label cap")
                accepted+=len(events)
    for r in ledger.values():
        check(all(int(r[k])==0 for k in ("accepted","errors","outstanding_peak","final_debt_ppm")),
              "unaccounted accepted labels")
        empty+=1
    return {"accepted_labels":accepted,"distinct_ledger_time_cuts":cuts,"empty_ledgers":empty}


def main():
    from rescue_witness import verify as rescue_witness
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", "--out", type=Path)
    parser.add_argument("--release", type=Path, help="verify all terminal certificates in this benchmark directory")
    args = parser.parse_args()
    report = {
        "equal_information_rescue": rescue_witness(), "risk_reachable_graphs": risk_graph(), "shift_and_abstention": shifted_gate(),
              "risk_to_timely_yield": coverage_yield(),
              "grant_optimality_and_index_scope": single_grant(),
              "resource_drift": resource_bounds(), "synchronized_surge": separation(),
              "paired_physical_witness": replay_witness(), "violations": 0}
    release = args.release or ROOT/"results"
    if args.release or (release/"evidence.csv.gz").is_file():
        report["release_risk"] = released_risk(release)
    result = json.dumps(report, indent=2, allow_nan=False)+"\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result, encoding="utf-8")
    print(result, end="")


if __name__ == "__main__":
    main()
