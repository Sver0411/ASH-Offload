"""Causal surge fan-in, coarse-head ablation and empirical capacity boundaries.

The sweep uses seeds 100..107, independent of the main four-regime experiment.
"""
import csv
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from math import ceil
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from experiments import progressive
from experiments.baselines import simulate as baseline
from experiments.profiles import DEADLINE_US, POLICIES, SLOT_US, workload
from frontier import best_mix
from run_experiments import write_csv


class Terminal:
    def __init__(self):
        self.latencies = []

    def writerow(self, row):
        self.latencies.append(row[6]-row[5])


def cell(settings):
    scenario, nodes, seed = settings
    w = workload(scenario,seed,450,nodes)
    results = []
    for policy in (*POLICIES, progressive.NO_REFINEMENT):
        sink = Terminal()
        simulator = progressive.simulate if policy in (progressive.POLICY, progressive.NO_REFINEMENT) else baseline
        row = simulator(w,policy,sink)[0]
        fields = ('scenario','nodes','policy','seed','frames','correct','timely_correct','completed',
                  'abstentions','gpu_used_ms','total_uplink_bytes','energy_uj','p99_ms','accuracy',
                  'timely_accuracy','energy_mj_frame','uplink_kbps')
        results.append(({k:row[k] for k in fields},sink.latencies))
        if scenario == 'all_heavy_overload':
            # Every local and fast potential outcome is wrong. Relax temporal release,
            # tandem precedence, packing, heavy errors, and other work on both servers.
            min_bytes = min(32+f.elements//4 for f in w.frames)
            horizon = 450*SLOT_US+DEADLINE_US
            gpu_bound = horizon//(1000*w.heavy_ms)
            radio_bound = (sum(w.capacity)+sorted(w.capacity)[225]*DEADLINE_US//SLOT_US)//min_bytes
            assert row['timely_correct'] <= min(gpu_bound,radio_bound)
        if scenario == 'zero_bandwidth':
            assert row['total_uplink_bytes'] == 0
    return results


def main():
    configs = [('surge',n) for n in (1,2,4,8,12,24)] + [('zero_bandwidth',12),('all_heavy_overload',12)]
    by_cell = defaultdict(list)
    runs = []
    cells = [(scenario,n,seed) for scenario,n in configs for seed in range(100,108)]
    with ProcessPoolExecutor(max_workers=4) as pool:
        for (scenario,n,_), group in zip(cells,pool.map(cell,cells),strict=True):
            for row,latencies in group:
                by_cell[scenario,n,row['policy']].append((row,latencies))
                runs.append(row)
    out = ROOT/'results'
    write_csv(out/'stress_runs.csv',runs,())
    tables = []
    for scenario,n in configs:
        samples = {p:by_cell[scenario,n,p] for p in (*POLICIES,progressive.NO_REFINEMENT)}
        ours = samples[progressive.POLICY]
        latency = sorted(t for _,times in ours for t in times)
        total = len(latency)
        q99 = latency[ceil(Fraction(99*total,100))-1]
        for outcome in ('correct','timely_correct'):
            for resource in ('total_uplink_bytes','energy_uj'):
                def point(policy):
                    data = samples[policy]
                    return (sum(t>q99 for _,times in data for t in times),
                            sum(r[resource] for r,_ in data),sum(r[outcome] for r,_ in data))
                _,budget,score = point(progressive.POLICY)
                points = {p:point(p) for p in POLICIES if p not in (progressive.POLICY,'Hindsight-Oracle')}
                # Rarely the pure local P99 is above the candidate P99.
                try:
                    value,weights,*_ = best_mix(points,Fraction(total,100),budget)
                except ValueError:
                    value,weights = None,{}
                tables.append(dict(scenario=scenario,nodes=n,seeds=8,frames=total,outcome=outcome,resource=resource,
                        p99_ms=q99/1000,candidate=score/total,coarse_only=point(progressive.NO_REFINEMENT)[2]/total,
                        baseline_hull=float(value/total) if value is not None else '',
                        margin_pp=float(100*(score-value)/total) if value is not None else '',
                        mixture=' + '.join(f'{float(w):.7f} {p}' for p,w in weights.items())))
    write_csv(out/'stress_frontier.csv',tables,())
    print(f'{len(runs)} seed-policy stress replicates and {len(tables)} capacity/frontier cells')


if __name__ == '__main__':
    main()
