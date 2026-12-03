"""Execute every world in the two-window finite adaptive schedule."""
from fractions import Fraction
from itertools import combinations
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments import charges
from experiments.grants import Grants
from experiments.rescue import cost
from experiments.rescue_kernel import batch_time, dispatch, epoch_read, epoch_wire

DEVICES = 12
SERVICE, DEADLINE = 36_000, 300_000
FIRST_WINDOW = 33_000
MARGIN_HARD, MARGIN_EASY = 48, 224
SHAPE_KEY = (4096 << 4) | (1 << 2)


def world(hidden, base, residual, *, implemented, native):
    from experiments.rescue_native import dispatch as native_dispatch

    setup = charges.TX_SETUP if implemented else 0
    beacon = charges.BEACON_WIRE if implemented else 0
    capacity = 100_000  # The open windows serve one byte per microsecond.
    packets, launches, observed, terminals, beacons = [], [], {}, {}, []
    initial = list(range(DEVICES))
    clock = FIRST_WINDOW

    def send_window(nodes, epoch, before, after, charge):
        nonlocal clock
        size, energy = charge
        opened, close = clock, clock+beacon+len(nodes)*(setup+size)
        wire = epoch_wire(0, 0, 0, epoch)
        assert epoch_read(wire, epoch) == (0, 0, 0, epoch)
        pool = Grants(DEVICES, epoch, capacity, True)
        if implemented:
            beacons.append((clock, close, wire.hex(), beacon, DEVICES*charges.CONTROL_RX_UJ))
        clock += beacon
        for node in nodes:
            assert pool.consume(node, epoch, size, capacity)
            assert not pool.consume(node, epoch, size, capacity)
            begin = clock+setup
            clock = begin+size
            assert clock <= close
            packets.append((node, epoch, before, after, begin, clock, size, energy, pool.remaining))
        assert clock == close
        return opened, close

    early = send_window(initial, 0, 0, 2, base)

    def run_batch(nodes, depth):
        nonlocal clock
        while nodes:
            jobs = [(DEADLINE, SHAPE_KEY | depth, SERVICE) for _ in nodes]
            mask = dispatch(clock, jobs, None, True)
            if native:
                assert native_dispatch(clock, jobs, None, True) == mask
            assert mask > 0
            members = tuple(node for i,node in enumerate(nodes) if mask >> i & 1)
            begin = clock
            clock += batch_time(SERVICE, len(members))
            assert clock <= DEADLINE
            launches.append((begin, clock, depth*2, members, DEADLINE))
            for node in members:
                margin = MARGIN_HARD if depth == 1 and node in hidden else MARGIN_EASY
                observed[node, depth] = (clock, margin)
                if margin == MARGIN_EASY:
                    terminals[node] = (node, clock, depth*2, 1)
            nodes = [node for node in nodes if node not in members]

    run_batch(initial, 1)
    refinement = [node for node in initial if observed[node, 1][1] == MARGIN_HARD]
    late = send_window(refinement, 2, 2, 4, residual)
    run_batch(refinement, 2)
    assert len(terminals) == DEVICES
    wire_bytes = sum(p[6] for p in packets)+sum(b[3] for b in beacons)
    energy = DEVICES*8712+sum(p[7] for p in packets)+sum(b[4] for b in beacons)
    return dict(hidden=sorted(hidden), windows=(early, late), beacons=beacons, packets=packets,
                launches=launches, margin_observations=[(i,d,*v) for (i,d),v in sorted(observed.items())],
                terminal=[terminals[n] for n in initial], finish_us=clock, bytes=wire_bytes, energy_uj=energy)


def optimum(worlds, early, late, compact, rich):
    # A direct 8-bit packet costs more than 4 bits and has exactly the same label.
    # Give the comparator the late hidden pair and waive every energy constraint.
    best = Fraction(0)
    for n_rich in range(DEVICES+1):
        for n_compact in range(DEVICES-n_rich+1):
            if rich*n_rich+compact*n_compact > early:
                continue
            coarse = set(range(n_rich, n_rich+n_compact))
            deferred = set(range(n_rich+n_compact, DEVICES))
            values = []
            for hidden in worlds:
                easy, hard = len(deferred-hidden), len(deferred & hidden)
                later = max(
                    take_rich + min(easy, (late-take_rich*rich)//compact)
                    for take_rich in range(min(hard, late//rich)+1)
                )
                values.append(n_rich+len(coarse-hidden)+later)
            best = max(best, Fraction(sum(values), len(values)))
    return best


def verify(publish=False):
    worlds = tuple(set(hard) for hard in combinations(range(DEVICES), 2))
    base = cost(4096, 0, 1, False)
    rich, _ = cost(4096, 0, 2, False)
    residual = cost(4096, 1, 2, False)
    assert base[0] == residual[0]
    ideal = [world(h, base, residual, implemented=False, native=publish) for h in worlds]
    implemented = [world(h, base, residual, implemented=True, native=publish) for h in worlds]
    early, late = DEVICES*base[0], 2*residual[0]
    upper = optimum(worlds, early, late, base[0], rich)
    setup = charges.TX_SETUP
    common_upper = optimum(worlds, early+DEVICES*setup, late+2*setup, base[0]+setup, rich+setup)
    single = (DEADLINE-FIRST_WINDOW)//SERVICE
    assert upper == Fraction(683, 66) and common_upper < DEVICES and single == 7
    finish = max(r["finish_us"] for r in implemented)
    assert len({r["finish_us"] for r in implemented}) == 1
    assert dispatch(0, [(50_000, 5, 36_000), (55_000, 9, 19_000)], (1_000, 51_000, 5), True) == 1
    assert dispatch(0, [(50_000, 5, 36_000)], (1_000, 51_000, 5), True) == 0
    assert dispatch(0, [(50_000, 5, 36_000)], (1_000, 51_000, 6), True) == 1
    assert dispatch(0, [(50_000, 5, 36_000), (50_000, 5, 37_000)], None, True) == 1
    result = dict(devices=DEVICES, hidden_placements=len(worlds), adaptive_timely=DEVICES,
                  one_shot_upper=str(upper), singleton_upper=single,
                  paid_wire_bytes=ideal[0]["bytes"], energy_uj=ideal[0]["energy_uj"],
                  completion_bound_us=ideal[0]["finish_us"], arrival_window_tokens_us=[early, late],
                  implemented_one_shot_upper=str(common_upper), implemented_finish_us=finish,
                  implemented_wire_bytes=implemented[0]["bytes"], implemented_energy_uj=implemented[0]["energy_uj"],
                  deadline_slack_us=DEADLINE-finish, atomic_launch_and_cross_model_hold_checked=True)
    if publish:
        evidence = {**result, "local_margin": 128, "local_correct": False,
                    "observed_margins": {"needs_refinement": MARGIN_HARD, "correct": MARGIN_EASY},
                    "setup_us": setup, "deadline_us": DEADLINE, "worlds": implemented}
        (ROOT/"results/rescue_witness.json").write_text(json.dumps(evidence, separators=(",", ":"))+"\n")
    return result


if __name__ == "__main__":
    print(json.dumps(verify(publish=True)))
