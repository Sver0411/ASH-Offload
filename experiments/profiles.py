"""Paired exogenous workloads. See docs/CALIBRATION.md and docs/BENCHMARK.md."""
from __future__ import annotations

import csv
import random
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

SCENARIOS = ("nominal", "surge", "fade", "high_fanin", "all_heavy_overload",
             "zero_bandwidth", "pi5_sensitivity", "digits_replay",
             "permanent_isolation", "confident_label_shift")
POLICIES = ("ASH-Offload-B", "Always-Local-MCU", "Always-Edge-Heavy",
            "Static-Confidence-Exit", "Online-Conformal-NoQueue",
            "Lyapunov-NoConformal", "Greedy-Energy-Min", "Static-Split-50",
            "Hindsight-Oracle")
SLOT_US = 100_000
DEADLINE_US = 300_000
MCU_US = 33_000
LOCAL_UJ = 8_712  # assumed 80 mA compute at 3.3 V for 33 ms
RADIO_UNIT_BYTES = 256
CODECS = (2, 4, 8)
ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True, slots=True)
class Frame:
    index: int
    device: int
    arrival: int
    hard: bool
    local_q: int
    local_ok: bool
    tier1_q: tuple[int, ...]
    tier1_ok: tuple[bool, ...]
    tier2_ok: tuple[bool, ...]
    elements: int
    split_local: bool


@dataclass(frozen=True, slots=True)
class Workload:
    scenario: str
    seed: int
    devices: int
    capacity: tuple[int, ...]   # bytes per slot, multiples of RADIO_UNIT_BYTES
    faded: tuple[bool, ...]
    frames: tuple[Frame, ...]
    fast_ms: int
    heavy_ms: int


@lru_cache(maxsize=1)
def replay_pools():
    path = ROOT / "data/digits_replay.csv"
    pools = {False: [], True: []}
    with path.open(newline="") as source:
        for row in csv.DictReader(source):
            numeric = {key: int(row[key]) for key in row if key != "sample_id"}
            pools[bool(numeric["hard"])].append(numeric)
    if not all(pools.values()):
        raise ValueError("digits_replay requires easy and hard examples")
    return pools


def _clip(value):
    return max(0., min(1., value))


def _predictions(rng, hard, overload):
    # Shared image residuals correlate correctness across codecs and tiers.
    # Different residuals for each tier allow a small model to correct a heavy error.
    x = rng.betavariate(4, 2) if hard else rng.betavariate(2, 5)
    local_residual, fast_residual, heavy_residual = (rng.random() for _ in range(3))
    common = rng.gauss(0, 0.09)
    fast_noise = rng.gauss(0, 0.045)
    if overload:
        return (12, False, (16, 20, 23), (False,) * 3, (heavy_residual > .04,) * 3)
    local_prob = _clip(1. - x * .48 - (.15 if hard else 0))
    # The shift also introduces overconfident errors, not revealed to the controller.
    local_conf = _clip(.99 - .62 * x + common + (.12 if hard else 0))
    fast_q, fast_ok, heavy_ok = [], [], []
    for distortion in (.085, .025, 0.):
        fast_prob = _clip(1. - .15*x - (.09 if hard else 0) - distortion)
        fast_conf = _clip(.98 - .37*x - distortion + common*.45 + fast_noise)
        heavy_prob = _clip(.995 - .048*x - (.022 if hard else 0) - distortion*.25)
        fast_q.append(round(255*fast_conf))
        fast_ok.append(fast_residual < fast_prob)
        heavy_ok.append(heavy_residual < heavy_prob)
    return round(255*local_conf), local_residual < local_prob, tuple(fast_q), tuple(fast_ok), tuple(heavy_ok)


def workload(scenario, seed, slots, nodes=None):
    if scenario not in SCENARIOS or slots < 3:
        raise ValueError("unknown scenario or fewer than three observation slots")
    # Stable named scenario IDs and independent random streams for radio / frames.
    scenario_id = SCENARIOS.index(scenario)
    base = seed * 1_000_003 + scenario_id * 49_979
    radio = random.Random(base + 73)
    devices = nodes if nodes is not None else (48 if scenario == "high_fanin" else 12)
    if devices < 1:
        raise ValueError("at least one device required")
    # Each node's exogenous stream is invariant under addition of more nodes.
    arrival_streams = [random.Random(base + 97 + i*982_451_653) for i in range(devices)]
    image_streams = [random.Random(base + 131 + i*961_748_941) for i in range(devices)]
    caps, faded, frames = [], [], []
    bad = False
    for slot in range(slots):
        middle = slots//3 <= slot < 2*slots//3
        enter, leave = (.16, .16) if scenario == "fade" else (.035, .32)
        bad = (radio.random() >= leave) if bad else (radio.random() < enter)
        units = radio.randint(8, 19) if bad else radio.randint(70, 108)
        if middle and scenario == "fade":
            units = max(2, units // 3)
        isolated = scenario == "zero_bandwidth" or (scenario == "permanent_isolation" and slot >= slots//3)
        caps.append(0 if isolated else units * RADIO_UNIT_BYTES)
        faded.append(bad)
        p_arrival = .085
        if scenario == "surge" and middle:
            p_arrival = .19
        if scenario == "all_heavy_overload":
            p_arrival = .24
        # Common-mode triggering gives the high-fan-in condition synchronized bursts.
        burst = scenario == "high_fanin" and slot % 25 in (0, 1)
        emitters = []
        for device, arrivals in enumerate(arrival_streams):
            if arrivals.random() < (.45 if burst else p_arrival):
                emitters.append((slot*SLOT_US + arrivals.randrange(10_000 if burst else SLOT_US), device))
        for arrival, device in sorted(emitters):
            images = image_streams[device]
            shifted = middle and scenario in ("surge", "fade", "high_fanin", "digits_replay")
            hard = images.random() < (.83 if shifted else .14)
            if scenario == "all_heavy_overload":
                hard = True
            if scenario == "digits_replay":
                row = images.choice(replay_pools()[hard])
                predictions = (row["local_q"], bool(row["local_correct"]),
                               tuple(row[f"t1_q{b}"] for b in CODECS),
                               tuple(bool(row[f"t1_correct{b}"]) for b in CODECS),
                               tuple(bool(row[f"t2_correct{b}"]) for b in CODECS))
            else:
                predictions = _predictions(images, hard, scenario == "all_heavy_overload")
            if scenario == "confident_label_shift" and middle:
                local_q, local_ok, fast_q, fast_ok, heavy_ok = predictions
                predictions = (max(220, local_q), not local_ok, tuple(max(220, q) for q in fast_q),
                               tuple(not ok for ok in fast_ok), tuple(not ok for ok in heavy_ok))
            elements = images.choice((4096, 6144, 8192))
            frames.append(Frame(len(frames), device, arrival, hard, *predictions,
                                elements, bool(images.getrandbits(1))))
    # Pi 5 fast rate is a throughput proxy, heavy slowdown is an explicit sensitivity assumption.
    fast_ms, heavy_ms = (83, 728) if scenario == "pi5_sensitivity" else (36, 182)
    return Workload(scenario, seed, devices, tuple(caps), tuple(faded), tuple(frames),
                    fast_ms, heavy_ms)
