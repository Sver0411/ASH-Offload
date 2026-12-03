"""Counterfactual regression checks for premature use of labels, margins or service."""
from dataclasses import replace
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from experiments import progressive
from experiments.profiles import Frame, Workload, workload


class Records:
    def __init__(self):
        self.rows = []

    def writerow(self, row):
        self.rows.append(row)

    def writerows(self, rows):
        self.rows.extend(rows)


def trace(work):
    frames,slices = Records(),Records()
    result,_,_ = progressive.simulate(work,evidence_writer=frames,slice_writer=slices)
    return result,frames.rows,slices.rows


def decision(row):
    # Transmission, queueing and gateway completion may depend on service after the cut.
    keys = ('frame_id','depth','offer_us','select_us','margin_seen','Q','H','Z','p_stop','p_next',
            'd','air','surplus','runner_up_surplus','positive_heads','d_heavy','gate_eligible')
    return tuple(row[k] for k in keys)


def main():
    # Force every early exit to be ineligible. Even a complete flip of every
    # counterfactual correctness bit can then affect only the evaluator's scoring.
    work = workload('all_heavy_overload',825,90,3)
    flipped = tuple(replace(f,local_ok=not f.local_ok,tier1_ok=tuple(not x for x in f.tier1_ok),
                            tier2_ok=tuple(not x for x in f.tier2_ok)) for f in work.frames)
    a,frames_a,slices_a = trace(work)
    b,frames_b,slices_b = trace(replace(work,frames=flipped))
    assert a['local_n'] == a['tier1_n'] == b['local_n'] == b['tier1_n'] == 0
    assert slices_a == slices_b and a['tier2_n'] > 0
    assert [x[:8]+x[9:] for x in frames_a] == [x[:8]+x[9:] for x in frames_b]

    # Change future capacities, arrivals' margins and correctness. Actions selected
    # before the cut must agree even for a packet completing after it.
    work = workload('surge',977,90)
    stop = 30
    cut = stop*100_000
    altered = tuple(replace(f,local_q=0,local_ok=False,tier1_q=(0,0,0),tier1_ok=(False,)*3,
                            tier2_ok=(False,)*3) if f.arrival>=cut else f for f in work.frames)
    other = replace(work,frames=altered,capacity=work.capacity[:stop]+(256,)*(90-stop),
                    faded=work.faded[:stop]+(True,)*(90-stop))
    _,fa,sa = trace(work)
    _,fb,sb = trace(other)
    actions = [decision(x) for x in sa if x['select_us']<cut]
    assert actions and actions == [decision(x) for x in sb if x['select_us']<cut]
    assert [x for x in fa if x[6]<cut] == [x for x in fb if x[6]<cut]

    # A one-frame pair changes the first fast margin and label while fixing the
    # current MCU observation. The changed value must reach the decision only after
    # the first fast stage completes.
    f = Frame(0,0,0,False,0,False,(0,0,0),(False,)*3,(True,)*3,4096,False)
    w = Workload('nominal',82,1,(25600,)*8,(False,)*8,(f,),36,182)
    _,_,sa = trace(w)
    _,_,sb = trace(replace(w,frames=(replace(f,tier1_q=(255,0,0),tier1_ok=(True,False,False)),)))
    assert sa and sb and sa[0] == sb[0]
    assert [decision(x) for x in sa] != [decision(x) for x in sb]
    print('Three counterfactual checks passed for delayed labels, future service and unseen margins.')


if __name__ == '__main__':
    main()
