"""Check outage fallback, feedback faults and crop accounting on small exact cases."""
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from itertools import product
import json

from run_rescue import ROOT, independent
from run_experiments import write_csv
from rescue_evidence import certificate
from experiments import charges, rescue, rescue_kernel
from experiments.grants import Grants, ticket
from experiments.profiles import Frame, Workload, workload
from experiments.rescue_calibration import fit


class Decisions:
    def probability(self, model, depth, local, seen_depth=0, seen=0):
        return 900 if model == 0 else 1000

    def margins(self, local, depth, seen_depth, seen):
        return ((224, 1),)


def verify():
    draft = Frame(0, 0, 1_000, False, 230, True, (224,)*3, (True,)*3, (True,)*3, 4096, False)
    outage = Workload("outage_after_grant", 1, 2, (0, 8192, 0, 0, 0), (False,)*5,
                      (draft, replace(draft, index=1, device=1, arrival=155_000)), 36, 182)
    trace = rescue.simulate(outage, Decisions())
    independent(outage, trace)
    assert len(trace["packets"]) == 1
    packet = trace["packets"][0]
    assert 0 < packet[-1] < packet[9] and trace["terminal"][1][4] == "early_draft"
    assert trace["terminal"][1][3] == 455_000 and trace["counters"]["canceled_gpu_us"] == 36_000

    # One wrong receipt, a never-resolved result and reordered duplicate feedback.
    frames = tuple(replace(draft, index=i, arrival=100_000*i+1, local_ok=i != 2) for i in range(16))
    isolated = replace(outage, devices=1, frames=frames, capacity=(0,)*30, faded=(False,)*30)

    def faults(ix, branch):
        return () if ix == 1 else (800_000, 900_000) if ix == 0 else (20_000, 40_000)

    evidence = rescue.simulate(isolated, Decisions(), feedback=faults)
    independent(isolated, evidence, feedback=faults)
    native = rescue.simulate(isolated, Decisions(), native=True, feedback=faults)
    assert evidence == native and evidence["unresolved"] == [(1, "early_draft")]
    assert evidence["counters"]["duplicate_audits"] == 15
    assert evidence["feedback_bytes"] == 30*charges.LABEL_BACKHAUL_BYTES
    assert next(e[0] for e in evidence["bank_events"] if e[1] == 2 and e[3] == 3) < next(
        e[0] for e in evidence["bank_events"] if e[1] == 0 and e[3] == 2)

    mutations = [
        ("all_bank_evidence", lambda e: (e["bank_events"].clear(), e["ledgers"].clear())),
        ("empty_settlements", lambda e: e["bank_events"].clear()),
        ("missing_ledger", lambda e: e["ledgers"].pop()),
        ("duplicate_reserve", lambda e: e["bank_events"].insert(0, e["bank_events"][0])),
        ("miskeyed_reserve", lambda e: e["bank_events"].__setitem__(0, (33_001, 1, "early_draft", 0, 5755))),
        ("canceled_elected", lambda e: e["bank_events"].__setitem__(
            -1, (*e["bank_events"][-1][:3], 1, e["bank_events"][-1][-1]))),
        ("swapped_branch", lambda e: e["bank_events"].__setitem__(
            -1, (*e["bank_events"][-1][:2], "deadline_draft", *e["bank_events"][-1][3:]))),
    ]
    for name, alter in mutations:
        corrupted = deepcopy(evidence)
        alter(corrupted)
        try:
            independent(isolated, corrupted, feedback=faults)
        except (AssertionError, IndexError, KeyError):
            pass
        else:
            raise AssertionError(f"checker accepted {name}")

    strict_work = replace(isolated, frames=tuple(replace(f, local_ok=f.index != 0) for f in frames))
    strict = rescue.simulate(strict_work, Decisions(), rescue.STRICT)
    independent(strict_work, strict, rescue.STRICT)
    assert sum(r[4] == "abstain" for r in strict["terminal"]) == 15
    assert strict["withheld"] and all(r[2] for r in strict["withheld"])

    # The pre-crop correct label releases one full error equivalent after the cut.
    crop_work = replace(isolated, frames=(draft, replace(draft, index=1, arrival=310_000, local_ok=False)))
    crop_trace = rescue.simulate(crop_work, Decisions(), rescue.STRICT)
    independent(crop_work, crop_trace, rescue.STRICT)
    crop = certificate(crop_work, crop_trace, 200_000, 1_000_000)[0]
    assert (crop["initial_cash"], crop["external_correct_credit"], crop["known_wrong"], crop["error_bound"]) == (100,1000,1,1)

    histories = 0
    for alpha, initial in product((100, 240, 355), (1000, 3200)):
        for steps in product(range(4), repeat=7):
            cash, pending, accepted, wrong = initial, 0, 0, 0
            for action in steps:
                if (action and not pending) or (not action and pending >= rescue.PENDING_LIMIT):
                    break
                after = rescue_kernel.escrow(cash, alpha, action)
                if after < 0:
                    break
                cash = after
                pending += 1 if action == 0 else -1
                accepted += action >= 2
                wrong += action == 3
                assert cash == initial+alpha*accepted-1000*wrong-(1000-alpha)*pending >= 0
                assert 1000*(wrong+pending) <= initial+alpha*(accepted+pending)
            histories += 1

    opportunities = Counter()
    from experiments.rescue_native import ticket as native_ticket
    for epoch in range(24):
        g = Grants(12, epoch, 2240, True)
        for device in range(12):
            eligible = ticket(device, 12, epoch, 2240, 2240)
            assert eligible == native_ticket(device, 12, epoch, 2240, 2240)
            assert not native_ticket(device, 12, epoch, 2240, 2241)
            if eligible:
                opportunities[device] += 1
                assert not g.consume(device, epoch, 2193, 2240)
                assert not g.consume(device, epoch+1, 1080, 2240)
                assert not g.consume(device, epoch, 1080, 2241)
                assert g.consume(device, epoch, 1080, 2240)
                assert not g.consume(device, epoch, 1, 2240)
        assert g.remaining == 32
    assert set(opportunities.values()) == {4}
    scenarios = {}
    for scenario in ("permanent_isolation", "confident_label_shift"):
        work = workload(scenario, 5017, 90)
        scenarios[scenario] = {}
        for policy in (rescue.FINAL, rescue.STRICT):
            trial = rescue.simulate(work, fit("surge"), policy)
            independent(work, trial, policy)
            windows = {}
            for label, lo, hi in (("before",0,3_000_000), ("during",3_000_000,6_000_000), ("after",6_000_000,9_000_000)):
                cohort = [r for r in trial["terminal"] if lo <= r[2] < hi]
                windows[label] = dict(offers=len(cohort), accepted=sum(r[4] != "abstain" for r in cohort),
                                      correct=sum(r[7] for r in cohort))
            scenarios[scenario][policy] = windows
    return dict(outage=dict(packet=packet, fallback=trace["terminal"][1], gpu_canceled_us=36_000),
                feedback=dict(missing=evidence["unresolved"], duplicates=15, charged_backhaul_bytes=evidence["feedback_bytes"]),
                rejected_mutations=[n for n,_ in mutations], strict_isolated_abstentions=15,
                strict_withheld_sample=strict["withheld"], crop_counterexample=crop,
                exhaustive_bank_histories=histories, rotating_opportunities=dict(opportunities), regimes=scenarios)


def scaling():
    from experiments import baselines

    calibration = fit("surge")
    rows = []
    for devices in (1, 4, 12, 24, 48, 96):
        for seed in range(5300, 5308):
            work = workload("surge", seed, 120, devices)
            trace = rescue.simulate(work, calibration)
            independent(work, trace)
            nodes = trace["devices"]
            rows.append(dict(devices=devices, seed=seed, offers=len(work.frames),
                             ash_timely_correct=sum(r[7] for r in trace["terminal"]),
                             local_timely_correct=baselines.simulate(work, "Always-Local", common=True)[0]["timely_correct"],
                             ticket_epochs=sum(n.get("ticket_epochs",0) for n in nodes),
                             slice_grants=sum(n.get("granted_packets",0) for n in nodes),
                             nodes_served=sum(n.get("granted_packets",0)>0 for n in nodes)))
    return rows


if __name__ == "__main__":
    result = verify()
    (ROOT/"results/rescue_faults.json").write_text(json.dumps(result, indent=2)+"\n")
    write_csv(ROOT/"results/rescue_scaling.csv", scaling(), ())
    print("Escrow mutations, outage fallback, feedback faults and rotating grant checks passed")
