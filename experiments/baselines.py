"""Causal discrete-event replay with reference-work reservations and physical FIFO service."""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import accumulate, count

from . import charges
from .controller import Gateway, McuGate
from .profiles import CODECS, DEADLINE_US, LOCAL_UJ, MCU_US, RADIO_UNIT_BYTES, SLOT_US

V = 480
ENERGY_BUDGET = 110  # 0.1 mJ per generated frame per device
FEEDBACK_US = 2 * SLOT_US
WINDOW = 10
LOCAL_CONFIG = dict(risk_ppm=100000, rate_q=80, floor_q=162)
FAST_CONFIG = dict(risk_ppm=80000, rate_q=80, floor_q=176)
CERTIFIED = {"ASH-Offload", "Online-Conformal-NoQueue"}
PRICED = {"ASH-Offload", "Online-Conformal-NoQueue", "Lyapunov-NoConformal"}


def ceil_div(a, b):
    return (a + b - 1) // b


class Radio:
    """FIFO fluid server with piecewise-constant trace service, interpolated in integer µs."""
    def __init__(self, caps):
        self.caps = caps
        self.end = len(caps)*SLOT_US
        self.prefix = tuple(accumulate(caps, initial=0))
        # Post-observation drain has the median service of the observed trace.
        self.tail = sorted(caps)[len(caps)//2] if caps[-1] else 0
        self.free = 0

    def offered(self, t):
        """Integrated capacity in byte * slot_us units, keeping fractional bytes exact."""
        slot, elapsed = divmod(t, SLOT_US)
        if slot >= len(self.caps):
            return self.prefix[-1]*SLOT_US + (t-self.end)*self.tail
        return self.prefix[slot]*SLOT_US + elapsed*self.caps[slot]

    def send(self, ready, nbytes, deadline=None):
        begin = max(ready, self.free)
        target = self.offered(begin) + nbytes*SLOT_US
        if deadline is not None and target > self.offered(deadline):
            assert begin <= deadline
            served = (self.offered(deadline) - self.offered(begin)) // SLOT_US
            inside = (self.offered(min(deadline, self.end)) - self.offered(min(begin, self.end))) // SLOT_US
            self.free = deadline
            return deadline, inside, served
        if target > self.prefix[-1]*SLOT_US:
            if not self.tail:
                return None, 0
            finish = self.end + ceil_div(target-self.prefix[-1]*SLOT_US, self.tail)
        else:
            j = bisect_left(self.prefix, ceil_div(target, SLOT_US)) - 1
            finish = j*SLOT_US + ceil_div(target-self.prefix[j]*SLOT_US, self.caps[j])
        self.free = finish
        in_window = max(0, self.offered(min(finish, self.end))-self.offered(min(begin, self.end)))
        answer = finish, min(nbytes, in_window // SLOT_US)
        return (*answer, nbytes) if deadline is not None else answer


@dataclass(slots=True)
class Job:
    codec: int = 0
    route: str = ""
    energy_uj: int = LOCAL_UJ
    bytes_total: int = 0
    bytes_window: int = 0
    finish: int = -1
    outcome: str = ""
    correct: bool = False
    certificate: int = -1
    gpu_ms: int = 0
    reserve_gpu: int = 0
    mcu_done_us: int = -1
    tx_ready_us: int = -1
    tx_start_us: int = -1
    radio_done_us: int = -1
    fast_ready_us: int = -1
    fast_start_us: int = -1
    fast_done_us: int = -1
    heavy_ready_us: int = -1
    heavy_start_us: int = -1
    heavy_done_us: int = -1


def packet_cost(elements, codec, faded, common=False):
    if common:
        return charges.one_shot(elements, codec, faded)
    payload = 32 + ceil_div(elements * CODECS[codec], 8)
    # TX active power 3.3 V x 340 mA. Effective PHY during active transmission:
    # 8 Mbit/s good, 2 Mbit/s faded. Waiting for a radio grant is uncharged.
    tx_active_us = ceil_div(payload*8, 2 if faded else 8)
    energy = LOCAL_UJ + 300 + (2-codec)*90 + ceil_div(tx_active_us*1122, 1000)
    return payload, energy


def remote_menus(q0, elements, faded, fast_ms, heavy_ms, common=False):
    """Pre-send public offers indexed by codec, then fast/cascade/heavy contract."""
    menus = []
    for codec, distortion in enumerate((.085, .025, 0.)):
        payload, energy = packet_cost(elements, codec, faded, common)
        radio = ceil_div(payload, RADIO_UNIT_BYTES)
        difficulty = 1 - q0/255
        reject = min(.85, .055 + .5*difficulty + distortion)
        fast_error = .018 + .12*difficulty + distortion
        heavy_error = .012 + .058*difficulty + distortion*.25
        failure = ((1-reject)*fast_error+reject, (1-reject)*fast_error+reject*heavy_error, heavy_error)
        gpu_expected = (fast_ms, fast_ms+reject*heavy_ms, heavy_ms)
        gpu_reserved = (fast_ms, fast_ms+heavy_ms, heavy_ms)
        # Error/abstention penalty in 1e-3 units plus 0.65 points per model ms.
        # Radio time proxy in reference milliseconds; structural model, not fitted risk.
        rows = [(round(1000*loss + .65*gpu + .25*radio), radio, reserve, ceil_div(energy, 100))
                for loss, gpu, reserve in zip(failure, gpu_expected, gpu_reserved)]
        menus.append(rows)
    return menus


def pick_admission(q0, local_allowed, per_codec_choices, menus, qr, qg, gate):
    """Reduce the gateway's three best downstream quotes on the MCU."""
    best_rows = [rows[k] for rows, k in zip(menus, per_codec_choices, strict=True)]
    routes = [("fast", "cascade", "heavy")[k] for k in per_codec_choices]
    if local_allowed:
        predicted_local_error = min(1., .018 + .59*(1 - q0/255))
        best_rows.append((round(1000*predicted_local_error), 0, 0, ceil_div(LOCAL_UJ, 100)))
    best_rows.append((1000, 0, 0, ceil_div(LOCAL_UJ, 100)))
    c = gate.select_compression(best_rows, qr, V, gpu_q=qg)
    if c == len(best_rows)-1:
        return 0, "decline"
    return (0, "local") if c == len(CODECS) else (c, routes[c])


def route_menu(q0, elements, faded, fast_ms, heavy_ms, qr, qg, gate, gateway, local_allowed=False, common=False):
    """Minimize the joint action set with the same distributed reductions as the socket path."""
    menus = remote_menus(q0, elements, faded, fast_ms, heavy_ms, common)
    choices = [gateway.choose(rows, qr, qg, gate.debt, V) for rows in menus]
    return pick_admission(q0, local_allowed, choices, menus, qr, qg, gate)


class Ledger:
    def __init__(self, gate):
        self.gate = gate
        self.accepted = self.errors = self.pending = self.max_pending = self.peak_debt = 0

    def accept(self):
        self.accepted += 1
        self.pending += 1
        self.max_pending = max(self.max_pending, self.pending)

    def feedback(self, error):
        self.gate.feedback(error)
        self.errors += error
        self.pending -= 1
        self.peak_debt = max(self.peak_debt, self.gate.risk_debt_ppm)


def _logits(q):
    # Encodes a known top-two INT8 logit gap exactly, including endpoints 0 and 255.
    return q-128, -128


def simulate(work, policy, evidence_writer=None, native=False, common=False):
    legacy_policy = policy
    dual = policy == "Dual-NoAbstain"
    if dual:
        from .grants import Grants
        from .dual import choose
        if native:
            from .rescue_native import dual_choose as choose
        grants = Grants(work.devices, 0, 0, False)
    if policy in ("Queue-Only", "Always-Local"):
        policy = {"Queue-Only": "Lyapunov-NoConformal", "Always-Local": "Always-Local-MCU"}[policy]
    if native:
        from .native_abi import NativeGateway as gateway, NativeMcuGate as gate_cls
    else:
        gateway, gate_cls = Gateway, McuGate
    radio = Radio(work.capacity)
    nslots = len(work.capacity)
    duration = nslots * SLOT_US
    windows = [defaultdict(int) for _ in range(ceil_div(nslots, WINDOW))]
    ledgers = [[Ledger(gate_cls(energy_budget=ENERGY_BUDGET, **conf))
                for conf in (LOCAL_CONFIG, FAST_CONFIG)] for _ in range(work.devices)]
    jobs = [Job() for f in work.frames]
    events = []
    order = count()

    def enqueue(t, kind, frame_id=-1, tier=-1):
        heappush(events, (t, next(order), kind, frame_id, tier))

    # All exogenous data are prepared before any policy is selected. Only each current
    # frame's observable fields enter a nonoracle routing decision.
    for s in range(nslots + 1):
        enqueue(s*SLOT_US, "tick")
    local_free = [0]*work.devices
    for frame in work.frames:
        i = frame.device
        local_free[i] = max(frame.arrival, local_free[i]) + MCU_US
        enqueue(local_free[i], "mcu", frame.index)

    qr = qg = add_r = add_g = peak_r = peak_g = gpu_free = total_reserved_gpu = 0
    peak_z = 0
    current_slot = 0
    physical_gpu_sum = physical_radio_sum = physical_gpu_peak = physical_radio_peak = 0
    certified = policy in CERTIFIED

    def finish(frame, job, t, outcome, correct=False, cert=-1):
        job.finish, job.outcome, job.correct, job.certificate = t, outcome, bool(correct), cert
        if cert >= 0:
            ledgers[frame.device][cert].accept()
            enqueue(t+FEEDBACK_US, "feedback", frame.index, cert)

    def gpu(frame, job, t, kind):
        nonlocal gpu_free
        service = work.fast_ms if kind == "fast" else work.heavy_ms
        begin = max(t, gpu_free)
        if dual and begin + 1000*service > frame.arrival+DEADLINE_US:
            cascade = kind == "heavy" and job.fast_done_us >= 0
            finish(frame, job, t, "tier1" if cascade else "local",
                   frame.tier1_ok[job.codec] if cascade else frame.local_ok)
            return
        gpu_free = begin + 1000*service
        if kind == "fast":
            job.fast_ready_us, job.fast_start_us, job.fast_done_us = t, begin, gpu_free
        else:
            job.heavy_ready_us, job.heavy_start_us, job.heavy_done_us = t, begin, gpu_free
        job.gpu_ms += service
        enqueue(gpu_free, kind, frame.index)

    if dual:
        # Periodic prices are sent only on an idle shared link.
        shared_charges = []
    while events:
        t, _, kind, ix, tier = heappop(events)
        if kind == "tick":
            s = t // SLOT_US
            if s:
                qr = gateway.advance(qr, add_r, work.capacity[s-1]//RADIO_UNIT_BYTES)
                qg = gateway.advance(qg, add_g, SLOT_US//1000)
                peak_r, peak_g = max(peak_r, qr), max(peak_g, qg)
                add_r = add_g = 0
            current_slot = s
            if dual and s < nslots:
                cap = work.capacity[s]
                broadcast = cap > charges.BEACON_WIRE and radio.free <= t
                grants = Grants(work.devices, s, cap, broadcast)
                if broadcast:
                    radio.send(t, charges.BEACON_WIRE)
                    shared_charges.append(t)
            if s < nslots:
                w = windows[s//WINDOW]
                gpu_backlog = max(0, gpu_free-t)
                radio_backlog = max(0, radio.free-t)
                physical_gpu_sum += gpu_backlog
                physical_radio_sum += radio_backlog
                physical_gpu_peak = max(physical_gpu_peak, gpu_backlog)
                physical_radio_peak = max(physical_radio_peak, radio_backlog)
                w["physical_gpu_us_sum"] += gpu_backlog
                w["physical_radio_us_sum"] += radio_backlog
                w["slots"] += 1
                w["radio_q_sum"] += qr
                w["gpu_q_sum"] += qg
                w["capacity_bytes"] += work.capacity[s]
                w["bad_slots"] += work.faded[s]
                for device in ledgers:
                    for j, label in enumerate(("local", "tier1")):
                        g = device[j].gate
                        thresh = max(g.floor_q, ceil_div(g.rate_q*g.risk_debt_ppm, 1_000_000))
                        w[label+"_threshold_sum"] += thresh
            continue

        f, job = work.frames[ix], jobs[ix]
        ledger0, ledger1 = ledgers[f.device]
        if kind == "feedback":
            ledgers[f.device][tier].feedback(not job.correct)
        elif kind == "mcu":
            job.mcu_done_us = t
            gate = ledger0.gate
            if dual:
                local = f.local_q >= 162
            elif policy == "Hindsight-Oracle":
                # Per-frame eventual correctness upper bound with reachable actions.
                # Choose local on ties, then the smallest correct fast packet, then heavy.
                local = f.local_ok or not radio.tail or not (any(f.tier1_ok) or any(f.tier2_ok))
            elif policy == "Always-Local-MCU":
                local = True
            elif policy == "Static-Split-50":
                local = f.split_local
            elif policy in ("Always-Edge-Heavy", "Always-Edge-Tier1"):
                local = False
            elif certified:
                local = gate.observe(_logits(f.local_q))[0]
            else:
                local = f.local_q >= LOCAL_CONFIG["floor_q"]
            s = min(current_slot, nslots-1)
            faded = work.faded[s]
            if dual:
                credit = grants.credit(f.device, work.capacity[s])
                answer = choose(f.local_q, f.elements, faded, work.capacity[s], credit,
                                t-f.arrival, t%SLOT_US, qr, qg, work.fast_ms, work.heavy_ms)
                local = answer == 0
                if answer:
                    codec, kind = divmod(answer-1, 3)
                    route = ("fast", "cascade", "heavy")[kind]
                    packet, _ = packet_cost(f.elements, codec, faded, common)
                    assert grants.consume(f.device, s, packet, work.capacity[s])
            if policy in PRICED and work.capacity[s] > 0:
                r, g = (0, 0) if policy == "Online-Conformal-NoQueue" else (qr, qg)
                codec, route = route_menu(f.local_q, f.elements, faded, work.fast_ms,
                                          work.heavy_ms, r, g, gate, gateway, local, common)
                local = route == "local"
            if policy in PRICED and work.capacity[s] > 0 and route == "decline":
                job.route = route
                finish(f, job, t, "abstain")
            elif local:
                finish(f, job, t, "local", f.local_ok, 0 if certified else -1)
            else:
                if certified and work.capacity[s] == 0:
                    finish(f, job, t, "abstain")
                else:
                    if policy in PRICED and work.capacity[s] == 0:
                        codec, route = 0, "fast"
                    elif policy == "Hindsight-Oracle":
                        fast = any(f.tier1_ok)
                        route = "oracle_fast" if fast else "heavy"
                        codec = (f.tier1_ok if fast else f.tier2_ok).index(True)
                    elif policy == "Static-Confidence-Exit":
                        codec, route = 1, "cascade"
                    elif policy == "Greedy-Energy-Min":
                        # Meet the static local qualification, then minimize energy on
                        # the device. A cascade protects against a rejected fast result.
                        codec = min(range(3), key=lambda c: packet_cost(f.elements, c, faded, common)[1])
                        route = "cascade"
                    elif policy not in PRICED and not dual:
                        codec, route = 2, ("always_fast" if policy == "Always-Edge-Tier1" else "heavy")
                    job.codec, job.route = codec, route
                    packet, job.energy_uj = packet_cost(f.elements, codec, faded, common)
                    if work.capacity[s] == 0:
                        job.energy_uj = LOCAL_UJ + 300
                        finish(f, job, max(t, f.arrival+DEADLINE_US), "drop")
                    else:
                        job.bytes_total = packet
                        add_r += ceil_div(packet, RADIO_UNIT_BYTES)
                        job.reserve_gpu = {"fast": work.fast_ms, "oracle_fast": work.fast_ms, "always_fast": work.fast_ms,
                                           "cascade": work.fast_ms+work.heavy_ms,
                                           "heavy": work.heavy_ms}[route]
                        add_g += job.reserve_gpu
                        total_reserved_gpu += job.reserve_gpu
                        # Fixed 0.4-ms packet construction/control overhead, same across modes.
                        enqueue(t+400, "tx", ix)
            gate.charge(ceil_div(job.energy_uj, 100))
            peak_z = max(peak_z, gate.debt)
        elif kind == "tx":
            job.tx_ready_us, job.tx_start_us = t, max(t, radio.free)
            if common:
                due = f.arrival+DEADLINE_US
                if job.tx_start_us >= due:
                    done, job.bytes_window, delivered = max(t, due), 0, 0
                else:
                    done, job.bytes_window, delivered = radio.send(t, job.bytes_total, due)
                if delivered < job.bytes_total:
                    # Preserve shared-link service already used by the attempt.
                    faded = work.faded[min((t-charges.TX_SETUP)//SLOT_US, nslots-1)]
                    job.energy_uj = charges.packet_energy(delivered, job.bytes_total, job.energy_uj, faded)
                    job.bytes_total = delivered
                    total_reserved_gpu -= job.reserve_gpu
                    job.reserve_gpu = 0
                    finish(f, job, done, "local" if dual else "drop", dual and f.local_ok)
                    continue
            else:
                done, job.bytes_window = radio.send(t, job.bytes_total)
                assert done is not None
            job.radio_done_us = done
            enqueue(done, "rx", ix)
        elif kind == "rx":
            gpu(f, job, t, "heavy" if job.route == "heavy" else "fast")
        elif kind == "fast":
            if job.route in ("oracle_fast", "always_fast"):
                accept = True
            elif certified:
                accept = ledger1.gate.observe(_logits(f.tier1_q[job.codec]))[0]
            else:
                accept = f.tier1_q[job.codec] >= FAST_CONFIG["floor_q"]
            if accept:
                finish(f, job, t, "tier1", f.tier1_ok[job.codec], 1 if certified else -1)
            elif job.route == "fast":
                finish(f, job, t, "tier1" if dual else "abstain", dual and f.tier1_ok[job.codec])
            else:
                gpu(f, job, t, "heavy")
        elif kind == "heavy":
            finish(f, job, t, "tier2", f.tier2_ok[job.codec])
        else:
            raise ValueError(kind)

    if dual and jobs:
        cursor = 0
        for t in shared_charges:
            while cursor+1 < len(jobs) and work.frames[cursor].arrival < t:
                cursor += 1
            jobs[cursor].energy_uj += work.devices*charges.CONTROL_RX_UJ
            jobs[cursor].bytes_total += charges.BEACON_WIRE
            jobs[cursor].bytes_window += charges.BEACON_WIRE

    # Near-horizon frames may finish MCU work after the last slot tick.
    qr, qg = max(0, qr)+add_r, max(0, qg)+add_g
    peak_r, peak_g = max(qr, peak_r), max(qg, peak_g)
    key = dict(scenario=work.scenario, seed=work.seed, policy=legacy_policy)
    raw = {name: 0 for name in ("frames correct timely_correct deadline_misses completed "
                                "abstentions drops local_n local_errors tier1_n tier1_errors "
                                "tier2_n tier2_errors energy_uj uplink_bytes total_uplink_bytes "
                                "codec2_n codec4_n codec8_n gpu_used_ms").split()}
    latency = []
    for frame, job in zip(work.frames, jobs):
        assert job.finish >= frame.arrival and job.gpu_ms <= job.reserve_gpu
        response = job.finish-frame.arrival
        latency.append(response)
        prediction = job.outcome in ("local", "tier1", "tier2")
        on_time = prediction and response <= DEADLINE_US
        raw["frames"] += 1
        raw["completed"] += prediction
        raw["correct"] += job.correct
        raw["timely_correct"] += job.correct and on_time
        raw["deadline_misses"] += not on_time
        raw["energy_uj"] += job.energy_uj
        raw["uplink_bytes"] += job.bytes_window
        raw["total_uplink_bytes"] += job.bytes_total
        raw["gpu_used_ms"] += job.gpu_ms
        if prediction:
            raw[job.outcome+"_n"] += 1
            raw[job.outcome+"_errors"] += not job.correct
        else:
            raw[{"abstain": "abstentions", "drop": "drops"}[job.outcome]] += 1
        if job.bytes_total:
            raw[f"codec{CODECS[job.codec]}_n"] += 1
        w = windows[frame.arrival//(SLOT_US*WINDOW)]
        w["frames"] += 1
        w["hard_frames"] += frame.hard
        w["local_n"] += job.outcome == "local"
        w["local_errors"] += job.outcome == "local" and not job.correct
        w["tier1_n"] += job.outcome == "tier1"
        w["tier1_errors"] += job.outcome == "tier1" and not job.correct
        w["deadline_misses"] += not on_time
        w["timely_correct"] += job.correct and on_time
        if evidence_writer is not None:
            evidence_writer.writerow((work.scenario, work.seed, policy, frame.index, frame.device,
                                      frame.arrival, job.finish, job.outcome, int(job.correct),
                                      job.energy_uj, job.bytes_window, job.certificate,
                                      job.bytes_total, CODECS[job.codec] if job.bytes_total else 0,
                                      job.route, job.gpu_ms, job.reserve_gpu,
                                      job.mcu_done_us, job.tx_ready_us, job.tx_start_us, job.radio_done_us,
                                      job.fast_ready_us, job.fast_start_us, job.fast_done_us,
                                      job.heavy_ready_us, job.heavy_start_us, job.heavy_done_us))

    latency.sort()
    n = raw["frames"]
    duration_ms = duration//1000
    def ratio(a, b):
        return a / b if b else ""
    result = {**key, **raw, "nodes": work.devices, "duration_ms": duration_ms,
              **{f"p{q}_ms": latency[ceil_div(q*n,100)-1]/1000 if n else "" for q in (50,95,99)},
              "accuracy": ratio(raw["correct"], n), "risk": ratio(n-raw["correct"], n),
              "risk_sla_alpha": .10, "risk_sla_violation": int(n-raw["correct"] > .10*n),
              "timely_accuracy": ratio(raw["timely_correct"], n),
              "deadline_miss_rate": ratio(raw["deadline_misses"], n),
              "energy_mj_frame": ratio(raw["energy_uj"], 1000*n),
              "uplink_kbps": 8*raw["uplink_bytes"]/duration_ms,
              "local_risk": ratio(raw["local_errors"], raw["local_n"]),
              "tier1_risk": ratio(raw["tier1_errors"], raw["tier1_n"]),
              "mean_physical_gpu_ms": physical_gpu_sum/(1000*nslots),
              "mean_physical_radio_ms": physical_radio_sum/(1000*nslots),
              "peak_physical_gpu_ms": physical_gpu_peak/1000, "peak_physical_radio_ms": physical_radio_peak/1000,
              "mean_gpu_q_ms": sum(w["gpu_q_sum"] for w in windows)/nslots,
              "mean_radio_q": sum(w["radio_q_sum"] for w in windows)/nslots,
              "radio_q_peak": peak_r, "gpu_q_peak_ms": peak_g, "energy_debt_peak": peak_z,
              "radio_q_end": qr, "gpu_q_end_ms": qg, "gpu_reserved_ms": total_reserved_gpu}
    audit = []
    if certified:
        for device, pair in enumerate(ledgers):
            for tier, ledger in enumerate(pair):
                g = ledger.gate
                assert not ledger.pending
                # Count the decision itself among outstanding, so max_pending also
                # covers updates delivered after the most recent threshold crossing.
                bound = 255_000_000 // g.rate_q + ledger.max_pending*(1_000_000-g.risk_ppm)
                assert ledger.peak_debt <= bound
                assert ledger.errors*1_000_000 <= ledger.accepted*g.risk_ppm + g.risk_debt_ppm
                audit.append({**key, "device": device, "tier": tier,
                              "accepted": ledger.accepted, "errors": ledger.errors,
                              "risk_ppm": g.risk_ppm, "rate_q": g.rate_q,
                              "outstanding_peak": ledger.max_pending,
                              "peak_debt_ppm": ledger.peak_debt, "final_debt_ppm": g.risk_debt_ppm,
                              "bound_ppm": bound})
    trajectories = []
    if policy == "ASH-Offload":
        for j, w in enumerate(windows):
            denom = w["slots"]*work.devices
            trajectories.append({**key, "start_slot": j*WINDOW, "slots": w["slots"],
                                  **{m: w[m] for m in ("frames","hard_frames","local_n","local_errors",
                                                       "tier1_n","tier1_errors","deadline_misses",
                                                       "timely_correct","bad_slots","capacity_bytes")},
                                  "mean_physical_gpu_ms": w["physical_gpu_us_sum"]/(1000*w["slots"]),
                                  "mean_physical_radio_ms": w["physical_radio_us_sum"]/(1000*w["slots"]),
                                  "mean_radio_q": w["radio_q_sum"]/w["slots"],
                                  "mean_gpu_q_ms": w["gpu_q_sum"]/w["slots"],
                                  "mean_local_threshold": w["local_threshold_sum"]/denom,
                                  "mean_tier1_threshold": w["tier1_threshold_sum"]/denom})
    return result, trajectories, audit


EVIDENCE_FIELDS = ("scenario", "seed", "policy", "frame_id", "device", "arrival_us", "finish_us",
                   "outcome", "correct", "energy_uj", "uplink_bytes", "cert_tier", "total_uplink_bytes",
                   "codec", "route", "gpu_used_ms", "gpu_reserved_ms", "mcu_done_us",
                   "tx_ready_us", "tx_start_us", "radio_done_us", "fast_ready_us",
                   "fast_start_us", "fast_done_us", "heavy_ready_us", "heavy_start_us", "heavy_done_us")
