"""Label-aware dual relaxation for the frozen surge action space."""
import numpy as np

from experiments.profiles import DEADLINE_US, LOCAL_UJ, MCU_US, SLOT_US, workload
from experiments.rescue import cost
from experiments.rescue_calibration import EVAL_SEEDS, SLOTS
from experiments.rescue_kernel import batch_time


def upper_bound(energy_budget, wire_budget):
    works = [workload("surge", seed, SLOTS) for seed in EVAL_SEEDS]
    alternatives = []
    local, offers = 0, 0
    for w in works:
        offers += len(w.frames)
        peak = max(w.capacity)
        for f in w.frames:
            if f.local_ok:
                local += 1
                continue
            choices = []
            for service, correct in ((w.fast_ms, f.tier1_ok), (w.heavy_ms, f.tier2_ok)):
                for depth, ok in enumerate(correct, 1):
                    wire, energy = cost(f.elements, 0, depth, False)
                    # Fastest observed link and singleton time are optimistic
                    # for individual latency. Full batches are optimistic for GPU load.
                    if ok and MCU_US + 400 + (wire*SLOT_US+peak-1)//peak + service*1000 <= DEADLINE_US:
                        choices.append((energy, wire, batch_time(service*1000, 4)/4))
            alternatives.append(choices)
    budgets = np.array([offers*(energy_budget-LOCAL_UJ), offers*wire_budget,
                        len(works)*(SLOTS*SLOT_US+DEADLINE_US)])
    costs = np.zeros((len(alternatives), 7, 3))
    allowed = np.zeros(costs.shape[:2], dtype=bool)
    for i, choices in enumerate(alternatives):
        for j, entry in enumerate(choices):
            costs[i, j] = entry
            allowed[i, j] = True
    best = (local+int(allowed.any(axis=1).sum()), (0., 0., 0.))
    normalized = costs/np.maximum(1, budgets)*offers
    for e in (0., .25, .5, .75, 1., 1.5, 2.):
        for w in (0., .25, .5, .75, 1., 1.5, 2.):
            for g in (0., .25, .5, .75, 1., 1.5, 2.):
                prices = (e, w, g)
                net = np.where(allowed, 1-(normalized*prices).sum(axis=2), 0)
                dual = local+np.maximum(0, net.max(axis=1)).sum()+offers*sum(prices)
                if dual < best[0]:
                    best = float(dual), prices
    return dict(offers=offers, base_correct=local, one_rescue_per_offer=True,
                bound_correct=best[0], upper_fraction=best[0]/offers,
                normalized_dual_prices=best[1], method="optimistic RF, GPU sharing, energy and full frame precedence")
