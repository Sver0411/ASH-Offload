"""Development-only conditional yield tables for the progressive controller."""
from collections import Counter, defaultdict
from dataclasses import dataclass

from .profiles import workload

DEV_SEEDS = range(5000, 5024)
EVAL_SEEDS = range(430120, 430144)
SLOTS = 450
# Margins are model outputs. Cohort membership and correctness never enter policy state.
STEP = 32
LOCAL, FAST, HEAVY = 0, 1, 2


@dataclass(frozen=True)
class Calibration:
    counts: dict
    transitions: dict

    def probability(self, model, depth, local, seen_depth=0, seen=0):
        parent = self.counts[model, depth, local // STEP, 0, 0]
        base = (parent[0] + 8) * 1000 // (parent[1] + 10)
        if not seen_depth:
            return base
        hit, n = self.counts.get((model, depth, local // STEP, seen_depth, seen // STEP), (0, 0))
        return (hit * 1000 + base * 16) // (n + 16)

    def margins(self, local, depth, seen_depth, seen):
        row = self.transitions.get((local // STEP, depth, seen_depth, seen // STEP))
        if not row:
            row = self.transitions[local // STEP, depth, 0, 0]
        return tuple((q * STEP + STEP // 2, n) for q, n in sorted(row.items()))


def fit(scenario):
    counts = defaultdict(lambda: [0, 0])
    transitions = defaultdict(Counter)
    for seed in DEV_SEEDS:
        for f in workload(scenario, seed, SLOTS).frames:
            outputs = [(LOCAL, 0, f.local_ok)]
            outputs += [(FAST, d, result) for d, result in enumerate(f.tier1_ok, 1)]
            outputs += [(HEAVY, d, result) for d, result in enumerate(f.tier2_ok, 1)]
            keys = [(0, 0), *((d, q//STEP) for d, q in enumerate(f.tier1_q, 1))]
            local = f.local_q // STEP
            for prev, q in keys:
                for model, depth, ok in outputs:
                    cell = counts[model, depth, local, prev, q]
                    cell[0] += ok
                    cell[1] += 1
                for depth in range(prev+1, 4):
                    transitions[local, depth, prev, q][f.tier1_q[depth-1]//STEP] += 1
    for model, depth in [(LOCAL, 0), *((m, d) for m in (FAST, HEAVY) for d in (1, 2, 3))]:
        rows = [counts[model, depth, q, 0, 0] for q in range(8)]
        populated = [q for q, (_, n) in enumerate(rows) if n]
        for q, (_, n) in enumerate(rows):
            if not n:
                counts[model, depth, q, 0, 0] = rows[min(populated, key=lambda k: abs(k-q))]
    for depth in (1, 2, 3):
        populated = [q for q in range(8) if transitions[q, depth, 0, 0]]
        for q in range(8):
            if not transitions[q, depth, 0, 0]:
                transitions[q, depth, 0, 0] = transitions[min(populated, key=lambda k: abs(k-q)), depth, 0, 0]
    return Calibration(dict(counts), dict(transitions))
