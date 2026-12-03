"""Deadline-protected progressive rescue on the shared radio/GPU trace."""
from collections import Counter
from dataclasses import dataclass, field
from heapq import heappop, heappush
from itertools import count
from hashlib import blake2b
from struct import pack

from . import rescue_kernel, charges
from .grants import Grants, NODE_CAP as SLOT_NODE_CAP
from .baselines import FEEDBACK_US, Radio, ceil_div
from .profiles import CODECS, DEADLINE_US, LOCAL_UJ, MCU_US, SLOT_US
from .rescue_calibration import FAST, HEAVY, LOCAL

FINAL = "ASH-Offload-B-Rescue"
BYPASS = "Rescue-RiskBypass"
STRICT = "Rescue-Risk10"
DRAFT = "Certified-Local-Only"
SINGLETON = "Rescue-Singleton"
ONESHOT = "Rescue-OneShot"
PROGRESSIVE = "Progressive-Only"
BATCH = "Batching-Only"
JOINT = "Progressive+Batch"
SWITCH = "Online-Policy-Switch"
ADAPTIVE_ONESHOT = "Draft-AdaptiveOneShot"
FIXED_PRICE = "Draft-FixedPrice"
NO_RISK = "Draft-Progressive-NoRisk"
DRAFT_SINGLETON = "Draft-Progressive-Singleton"
POLICIES = (FINAL, BYPASS, STRICT, DRAFT, SINGLETON, ONESHOT, PROGRESSIVE, BATCH, JOINT,
            SWITCH, ADAPTIVE_ONESHOT, FIXED_PRICE, NO_RISK, DRAFT_SINGLETON)
IMPORTED_DRAFT = (ADAPTIVE_ONESHOT, FIXED_PRICE, NO_RISK, DRAFT_SINGLETON)
WITHHELD_SAMPLE_DENOMINATOR = 8
WITHHELD_SAMPLE_KEY = b"ash-withheld-v1"

PENDING_LIMIT = 8
READY_LIMIT = 16
BEACON = charges.BEACON_WIRE
OFFER_ENERGY_UJ = 10_950
OFFER_BYTES = 1_975
TX_SETUP = charges.TX_SETUP
CONTROL_RX_UJ = charges.CONTROL_RX_UJ
DEPTHS = charges.DEPTHS
BRANCHES = ("early_draft", "deadline_draft", "fast_prefix", "heavy")


@dataclass(slots=True)
class Bank:
    alpha: int
    initial: int
    balance: int = field(init=False)
    reservations: int = 0
    canceled: int = 0
    pending: int = 0
    peak_pending: int = 0
    accepted: int = 0
    wrong: int = 0
    denied: int = 0

    def __post_init__(self):
        self.balance = self.initial

    def reserve(self, kernel):
        after = kernel.escrow(self.balance, self.alpha, 0)
        if after < 0 or self.pending == PENDING_LIMIT:
            self.denied += 1
            return False
        self.balance = after
        self.reservations += 1
        self.pending += 1
        self.peak_pending = max(self.peak_pending, self.pending)
        return True

    def settle(self, kernel, action):
        assert self.pending
        self.pending -= 1
        self.balance = kernel.escrow(self.balance, self.alpha, action)
        self.canceled += action == 1
        self.wrong += action == 3


@dataclass(slots=True)
class State:
    due: int
    candidates: dict = field(default_factory=dict)
    escrow: set = field(default_factory=set)
    depth: int = 0
    observed: int = 0
    margin: int = 0
    phase: str = ""
    finish: int = -1
    branch: str = ""
    progress: int = 0
    energy: int = LOCAL_UJ
    wire: int = 0
    in_window: int = 0
    gpu_work: int = 0
    gpu_reserved: int = 0
    loss: str = ""


cost = charges.slice_charge


def bank_config(policy):
    guarded = policy not in (BYPASS, NO_RISK)
    strict = policy in (STRICT, DRAFT)
    return guarded, (100,)*4 if strict else (355, 355, 240, 100), 1000 if strict else 6400


def sample_withheld(work, f):
    key = pack(">qqq", work.seed, f.device, f.index)
    digest = blake2b(key, key=WITHHELD_SAMPLE_KEY, digest_size=8).digest()
    return int.from_bytes(digest, "big") % WITHHELD_SAMPLE_DENOMINATOR == 0


def compatibility(frame, model, depth):
    # A fixed model version and contiguous rank-one tensor per profile.
    return (frame.elements << 4) | (model << 2) | depth


def simulate(work, calibration, policy=FINAL, native=False, transport=None, feedback=None):
    kernel = rescue_kernel
    if native:
        from . import rescue_native as kernel
    guarded, alphas, allowance = bank_config(policy)
    batched = policy not in (SINGLETON, ONESHOT, PROGRESSIVE, DRAFT, DRAFT_SINGLETON)
    progressive = policy not in (ONESHOT, ADAPTIVE_ONESHOT, BATCH)
    retain = policy not in (PROGRESSIVE, BATCH, JOINT)
    banks = [[Bank(alpha, allowance) for alpha in alphas] for _ in range(work.devices)]
    states = [State(f.arrival + DEADLINE_US) for f in work.frames]
    radio = Radio(work.capacity)
    duration = radio.end
    counters = Counter()
    events = []
    sequence = count()
    packets, launches, terminal, epochs, bank_events = [], [], [], [], []
    ready, eligible = {}, set()
    in_air = None
    gpu_done, reserved, used, refunded, offers = 0, 0, 0, 0, 0
    energy_spent, wire_spent = 0, 0
    slot = 0
    grants = Grants(work.devices, 0, 0, False, kernel.spend)
    active_work = Counter()
    node_journal = [Counter() for _ in range(work.devices)]
    audit_pending, audit_settled = {}, {}
    withheld = []
    feedback_bytes = 0
    grant_events = []
    device_debt = [0]*work.devices
    device_active = [None]*work.devices
    advertised = (0, 0, 0, 0)
    control_bytes = control_energy = 0
    frame_control_energy = [0]*len(states)
    dispatch_wait = -1
    held_until = -1
    running = []

    def enqueue(t, event, payload=None):
        heappush(events, (t, event == "deadline", next(sequence), event, payload))

    for t in range(0, duration, SLOT_US):
        enqueue(t, "epoch")
    local_free = [0]*work.devices
    for f, state in zip(work.frames, states, strict=True):
        enqueue(f.arrival, "offer", f.index)
        local_free[f.device] = max(f.arrival, local_free[f.device])+MCU_US
        enqueue(local_free[f.device], "local", f.index)
        enqueue(state.due, "deadline", f.index)

    def ledger(ix, branch):
        return banks[work.frames[ix].device][BRANCHES.index(branch)]

    def reserve(t, ix, branch):
        state = states[ix]
        if guarded and branch not in state.escrow:
            if not ledger(ix, branch).reserve(kernel):
                counters["blocked_"+branch] += 1
                return False
            state.escrow.add(branch)
            bank_events.append((t, ix, branch, 0, ledger(ix, branch).balance))

        return True

    def release_reserve(ix, model):
        nonlocal refunded, reserved
        state = states[ix]
        amount = service(model)
        assert state.gpu_reserved >= amount and active_work[model] >= amount
        active_work[model] -= amount
        state.gpu_reserved -= amount
        reserved -= amount
        refunded += amount

    def commit(t, ix, preferred=None):
        state, f = states[ix], work.frames[ix]
        if state.finish >= 0:
            return
        assert t <= state.due
        chosen = preferred or max(state.candidates, key=lambda key: state.candidates[key][0],
                                  default="")
        state.finish, state.branch = t, chosen
        for branch in sorted(state.escrow):
            if branch == chosen:
                bank = ledger(ix, branch)
                bank.accepted += 1
                audit_pending[ix, branch] = state.candidates[branch]
                delays = (FEEDBACK_US,) if feedback is None else feedback(ix, branch)
                for delay in delays:
                    assert delay >= 0
                    enqueue(t+delay, "audit", (ix, branch))
            else:
                bank = ledger(ix, branch)
                bank.settle(kernel, 1)
                bank_events.append((t, ix, branch, 1, bank.balance))
        state.escrow.clear()
        if ix in ready:
            model, _ = ready.pop(ix)
            release_reserve(ix, model)
            counters["canceled_gpu_queue"] += 1
            counters["canceled_gpu_us"] += service(model)
        eligible.discard(ix)
        if device_active[f.device] == ix:
            device_active[f.device] = None
        if chosen:
            _, model, depth = state.candidates[chosen]
            correct = f.local_ok if model == LOCAL else (f.tier1_ok if model == FAST else f.tier2_ok)[depth-1]
        else:
            model, depth, correct = -1, 0, False
        if transport is not None:
            transport.terminal(ix, chosen, guarded, t, model, depth,
                               [(b, ledger(ix, b).balance) for b in BRANCHES])
        if not chosen and sample_withheld(work, f):
            withheld.append((ix, f.device, int(f.local_ok), tuple(map(int, f.tier1_ok)),
                             tuple(map(int, f.tier2_ok))))
        node_journal[f.device].update(terminals=1, predictions=bool(chosen), timely_correct=correct)
        if not correct:
            node_journal[f.device]["loss_"+(state.loss or chosen or "abstain")] += 1
        counters["terminal_"+(chosen or "abstain")] += 1
        state.loss = "" if correct else state.loss
        terminal.append((ix, f.device, f.arrival, t, chosen or "abstain", model, depth, int(correct),
                         int(f.local_ok), state.energy, state.wire, state.in_window, state.gpu_work, state.loss))

    def service(model):
        # Shared singleton service bounds, including full time for each fast revisit.
        return (work.fast_ms if model == FAST else work.heavy_ms)*1000

    def pool_limit(model):
        return service(model)*(READY_LIMIT if model == FAST else 4)

    def score(model, depth, f, state):
        return calibration.probability(model, depth, f.local_q, state.observed, state.margin)

    def stop_score(state):
        return max((p for p, _, _ in state.candidates.values()), default=0)

    def reserve_candidate(t, ix, branch, p, model, depth):
        state = states[ix]
        if p <= stop_score(state) and state.candidates:
            return
        if reserve(t, ix, branch):
            state.candidates[branch] = p, model, depth
            if transport is not None:
                transport.reserve(ix, branch, p, model, depth, ledger(ix, branch).balance)
        elif not state.candidates:
            state.loss = "escrow"

    def plans(t, ix):
        f, state = work.frames[ix], states[ix]
        cap, faded = work.capacity[slot], work.faded[slot]
        if policy == DRAFT or not cap:
            return ()
        if device_active[f.device] not in (None, ix):
            return ()
        radio_price, gpu_price, _, _ = advertised
        if policy == FIXED_PRICE:
            radio_price = gpu_price = 0
        credit = grants.credit(f.device, cap)
        if credit:
            node_journal[f.device]["quotes_with_ticket"] += 1
        start = max(t+TX_SETUP, radio.free)
        backlog = max(0, gpu_done-t)+sum(service(m) for m, _ in ready.values())
        av_energy = offers*(OFFER_ENERGY_UJ-LOCAL_UJ)-energy_spent-control_energy
        av_wire = offers*OFFER_BYTES-wire_spent-control_bytes
        p0 = stop_score(state)
        # A draft-free diagnostic still prices the quality of the same local alternative.
        reference = p0 or score(LOCAL, 0, f, state)
        if policy == STRICT and not p0:
            reference = 0
        depths = (tuple(range(state.depth+1, 4)) if not state.depth
                  else ((state.depth+1,) if progressive and state.depth < 3 else ()))
        if (not state.depth and policy in IMPORTED_DRAFT and policy != ADAPTIVE_ONESHOT):
            depths = (1, 2) if cap >= 14_000 and device_debt[f.device] < 5000 else (1,)
        options = []
        for model, target in [(FAST, d) for d in depths] + [(HEAVY, d) for d in ((state.depth,) if state.depth else (1,))]:
            size, energy = cost(f.elements, state.depth, target, faded)
            if size and (energy > av_energy or size > av_wire or kernel.spend(credit, size) < 0):
                continue
            air = ceil_div(size*SLOT_US, cap)
            ready_at = start+air if size else t
            done = max(ready_at, t+backlog)+service(model)
            if (done > state.due or active_work[model] + service(model) > pool_limit(model)
                    or (size and in_air is not None)
                    or sum(active_work[m] // service(m) for m in (FAST, HEAVY)) >= READY_LIMIT):
                continue
            p = score(model, target, f, state)
            gain = kernel.value(p-reference, energy, air, service(model), radio_price,
                                gpu_price, device_debt[f.device])
            if model == FAST and progressive and target < 3:
                # One bounded backward pass: integrate positive net value over
                # possible observed margins and the remaining deadline at each depth.
                def continuation(depth, at, seen_depth, seen, protected, spent, drawn):
                    if depth == 3:
                        return 0
                    extra, joules = cost(f.elements, depth, depth+1, faded)
                    span = ceil_div(extra*SLOT_US, cap)
                    finish = at+TX_SETUP+span+service(FAST)
                    if finish > state.due or spent+extra > av_wire or drawn+joules > av_energy:
                        return 0
                    total, n = 0, 0
                    for margin, frequency in calibration.margins(f.local_q, depth+1, seen_depth, seen):
                        next_p = calibration.probability(FAST, depth+1, f.local_q, depth+1, margin)
                        k = kernel.value(next_p-protected, joules, span, service(FAST), radio_price,
                                         gpu_price, device_debt[f.device])
                        k += continuation(depth+1, finish, depth+1, margin, max(protected, next_p), spent+extra, drawn+joules)
                        total += frequency*max(0, k)
                        n += frequency
                    return total//(2*n)
                total, n = 0, 0
                for margin, frequency in calibration.margins(f.local_q, target, state.observed, state.margin):
                    prefix = calibration.probability(FAST, target, f.local_q, target, margin)
                    total += frequency*continuation(target, done, target, margin, max(reference, prefix), size, energy)
                    n += frequency
                gain += total//n
            if policy == SWITCH and (size and (f.local_q >= 160 or cap < 8_192)):
                continue
            if gain > 0:
                options.append((gain, model, target, size, energy, air))
        return options

    def submit(t, ix, option):
        nonlocal energy_spent, wire_spent, reserved, in_air
        _, model, after, size, energy, air = option
        state, f = states[ix], work.frames[ix]
        assert not state.phase and state.finish < 0
        device_active[f.device] = ix
        state.phase = "packet" if size else "ready"
        active_work[model] += service(model)
        state.gpu_reserved += service(model)
        node_journal[f.device]["gpu_reserved_us"] += service(model)
        grant_events.append((t, ix, model, after, size, grants.remaining-size,
                             active_work[FAST], active_work[HEAVY]))
        reserved += service(model)
        counters["reserved_gpu_us"] += service(model)
        state.progress += 1
        eligible.remove(ix)
        if not size:
            ready[ix] = model, after
            return
        assert in_air is None
        before, ready_at = state.depth, t+TX_SETUP
        assert grants.consume(f.device, slot, size, work.capacity[slot])
        debt = device_debt[f.device]
        start = max(ready_at, radio.free)
        done, inside, delivered = radio.send(ready_at, size, state.due)
        paid = charges.packet_energy(delivered, size, energy, work.faded[slot])
        device_debt[f.device] += energy
        state.energy += paid
        state.wire += delivered
        energy_spent += energy
        wire_spent += size
        state.in_window += inside
        node_journal[f.device].update(granted_packets=1, granted_bytes=size)
        packets.append((ix, f.device, slot, before, after, model, t, start, done, size, inside, paid,
                        grants.remaining, debt, debt+paid, delivered))
        counters["packet_"+str(DEPTHS[before])+"_to_"+str(DEPTHS[after])] += 1
        if transport is not None:
            transport.packet(ix, before, after, slot, size, delivered == size)
        in_air = (ix, model, after, start+air)
        enqueue(done, "receive", (ix, model, after, delivered == size, size-delivered, energy-paid))

    def dispatch(t):
        nonlocal dispatch_wait, gpu_done, reserved, used, held_until
        if gpu_done > t or not ready:
            return
        while ready:
            ids = sorted(ready, key=lambda ix: (states[ix].due, ix))
            assert len(ids) <= READY_LIMIT
            jobs = [(states[ix].due, compatibility(work.frames[ix], *ready[ix]), service(ready[ix][0])) for ix in ids]
            incoming = None
            if in_air is not None and held_until <= t and dispatch_wait != t:
                ix, model, depth, projected = in_air
                if states[ix].finish < 0:
                    incoming = projected, states[ix].due, compatibility(work.frames[ix], model, depth)
            mask = kernel.dispatch(t, jobs, incoming, batched)
            if transport is not None:
                transport.launch(t, jobs, incoming, batched, mask)
            if mask < 0:
                ix = ids[0]
                state = states[ix]
                model, _ = ready.pop(ix)
                release_reserve(ix, model)
                state.phase = ""
                state.loss = "gpu_start"
                counters["canceled_gpu_start"] += 1
                counters["canceled_gpu_us"] += service(model)
                continue
            if not mask:
                held_until = incoming[0]
                counters["batch_holds"] += 1
                enqueue(held_until, "wake")
                return
            chosen = tuple(ix for i, ix in enumerate(ids) if mask >> i & 1)
            model, depth = ready[chosen[0]]
            solo = service(model)
            occupied = kernel.batch_time(solo, len(chosen))
            gpu_done = t+occupied
            assert all(gpu_done <= states[ix].due for ix in chosen)
            for ix in chosen:
                del ready[ix]
                release_reserve(ix, model)
                states[ix].phase = "running"
            # Work is counted once globally and split exactly across co-batched frames.
            refunded_work = len(chosen)*solo - occupied
            counters["gpu_batch_savings_us"] += refunded_work
            for j, ix in enumerate(chosen):
                share = occupied//len(chosen)+(j < occupied % len(chosen))
                states[ix].gpu_work += share
                node_journal[work.frames[ix].device]["gpu_occupied_us"] += share
            used += occupied
            running[:] = chosen
            launches.append((t, gpu_done, model, depth, chosen, len(chosen)*solo, occupied,
                             tuple(zip(ids, jobs)), incoming))
            enqueue(gpu_done, "complete", (model, depth, chosen))
            return

    while events:
        t, _, _, event, data = heappop(events)
        if event == "epoch":
            slot = t//SLOT_US
            cap = work.capacity[slot]

            physical_radio, physical_gpu = max(0, radio.free-t), max(0, gpu_done-t)
            estimate = max(0, in_air[3]-t) if in_air else 0
            radio_price = min(100, estimate//1000 + (40 if work.faded[slot] else 0))
            gpu_price = min(200, (physical_gpu+reserved)//1000)
            if (cap >= BEACON and in_air is None and radio.free <= t and offers*OFFER_BYTES >= wire_spent+control_bytes+BEACON
                    and offers*(OFFER_ENERGY_UJ-LOCAL_UJ) >= energy_spent+control_energy+work.devices*CONTROL_RX_UJ):
                done, _ = radio.send(t, BEACON)
                control_bytes += BEACON
                control_energy += work.devices*CONTROL_RX_UJ
                wire = kernel.epoch_wire(radio_price, gpu_price, physical_radio, slot)
                advertised = kernel.epoch_read(wire, slot)
                if transport is not None:
                    transport.epoch(slot, wire, cap)
            else:
                wire = b""
                advertised = radio_price, gpu_price, estimate, slot
            grants = Grants(work.devices, slot, cap, bool(wire), kernel.spend)
            for node in range(work.devices):
                node_journal[node]["ticket_epochs"] += bool(grants.credit(node, cap))
            epochs.append((slot, cap, grants.remaining, wire.hex(), physical_radio, physical_gpu,
                           reserved, counters["reserved_gpu_us"], used, refunded))
        elif event == "offer":
            offers += 1
            node_journal[work.frames[data].device]["offers"] += 1
        elif event == "audit":
            ix, branch = data
            key = ix, branch
            f = work.frames[ix]
            feedback_bytes += charges.LABEL_BACKHAUL_BYTES
            if key in audit_settled:
                counters["duplicate_audits"] += 1
                if transport is not None:
                    transport.audit(ix, branch, *audit_settled[key])
            else:
                _, model, depth = audit_pending.pop(key)
                ok = f.local_ok if model == LOCAL else (f.tier1_ok if model == FAST else f.tier2_ok)[depth-1]
                bank = ledger(ix, branch)
                action = 2 if ok else 3
                bank.settle(kernel, action)
                audit_settled[key] = action, bank.balance
                if transport is not None:
                    transport.audit(ix, branch, action, bank.balance)
                bank_events.append((t, ix, branch, action, bank.balance))
        elif event == "local":
            ix = data
            f, state = work.frames[ix], states[ix]
            if state.finish < 0:
                if transport is not None:
                    transport.start(ix)
                device_debt[f.device] = max(0, device_debt[f.device]+LOCAL_UJ-OFFER_ENERGY_UJ)
                p = score(LOCAL, 0, f, state)
                if policy in IMPORTED_DRAFT and f.local_q >= 250:
                    reserve_candidate(t, ix, "early_draft", p, LOCAL, 0)
                if state.candidates and policy in IMPORTED_DRAFT and f.local_q >= 250:
                    commit(t, ix)
                elif retain and (policy not in (STRICT, DRAFT) or p >= 850):
                    branch = "early_draft" if (p >= 815 or policy == DRAFT) else "deadline_draft"
                    reserve_candidate(t, ix, branch, p, LOCAL, 0)
                elif not retain and p >= 815:
                    reserve_candidate(t, ix, "early_draft", p, LOCAL, 0)
                if state.finish < 0:
                    state.loss = "no_remote" if state.candidates else state.loss or "local_eligibility"
                    eligible.add(ix)
        elif event == "receive":
            ix, model, depth, received, bytes_refund, energy_refund = data
            in_air = None
            wire_spent -= bytes_refund
            energy_spent -= energy_refund
            device_debt[work.frames[ix].device] = max(0, device_debt[work.frames[ix].device]-energy_refund)
            node_journal[work.frames[ix].device]["transmitted_bytes"] += packets[-1][-1]
            state = states[ix]
            if state.finish >= 0 or not received:
                state.phase = ""
                release_reserve(ix, model)
                counters["canceled_after_radio"] += 1
                if not received:
                    state.loss = "radio_deadline"
                counters["canceled_gpu_us"] += service(model)
            else:
                state.depth, state.phase = depth, "ready"
                ready[ix] = model, depth
        elif event == "complete":
            model, depth, ids = data
            running.clear()
            for ix in ids:
                f, state = work.frames[ix], states[ix]
                assert state.finish < 0 and state.phase == "running"
                state.phase = ""
                if model == FAST:
                    state.observed, state.margin = depth, f.tier1_q[depth-1]
                p = score(model, depth, f, state)
                floor = 850 if policy == STRICT else 0
                if p >= floor:
                    reserve_candidate(t, ix, "fast_prefix" if model == FAST else "heavy", p, model, depth)
                state.loss = "remote_label" if state.candidates else state.loss or "remote_eligibility"
                if model == FAST and (progressive or policy not in (ONESHOT, ADAPTIVE_ONESHOT)):
                    eligible.add(ix)
                else:
                    commit(t, ix)
        elif event == "deadline":
            if states[data].finish < 0:
                states[data].loss = "radio_deadline" if states[data].phase == "packet" else states[data].loss
                commit(t, data)
        elif event == "wake":
            dispatch_wait = t

        # Process simultaneous exogenous arrivals and completions before granting.
        if events and events[0][0] == t:
            continue
        if eligible:
            offers_now = []
            for ix in sorted(eligible):
                state, f = states[ix], work.frames[ix]
                options = plans(t, ix)
                if options:
                    best = max(options, key=lambda x: (x[0], -x[3], -x[1], -x[2]))
                    order = (f.device-slot) % work.devices
                    offers_now.append((best[0], -state.due, -order, ix, best))
                    continue
                if (in_air is None or policy == DRAFT or not work.capacity[slot]
                        or t+service(FAST)+2000 > state.due):
                    commit(t, ix)
            if offers_now:
                *_, ix, best = max(offers_now)
                submit(t, ix, best)
        dispatch(t)
    assert reserved == 0 and not running and len(terminal) == len(states)
    assert counters["reserved_gpu_us"] == refunded and refunded == used+counters["gpu_batch_savings_us"]+counters["canceled_gpu_us"]
    assert len({row[0] for row in terminal}) == len(states)
    ledgers = []
    for device, pair in enumerate(banks):
        for branch, bank in zip(BRANCHES, pair, strict=True):
            unsettled = sum(1 for ix, b in audit_pending if b == branch and work.frames[ix].device == device)
            assert bank.pending == unsettled
            assert bank.balance == bank.initial+bank.alpha*bank.accepted-1000*(bank.wrong+bank.pending)
            ledgers.append((device, branch, bank.alpha, bank.initial, bank.accepted, bank.wrong,
                            bank.peak_pending, bank.denied, bank.canceled, bank.balance, bank.pending))
    # Shared beacon cost is allocated by epoch to the next available offer for
    # pooled/cropped comparison. All beacons including the tail remain charged.
    if states:
        frame_cursor = 0
        for epoch, _, _, wire, *_ in epochs:
            if wire:
                t = epoch*SLOT_US
                while frame_cursor+1 < len(states) and work.frames[frame_cursor].arrival < t:
                    frame_cursor += 1
                frame_control_energy[frame_cursor] += work.devices*CONTROL_RX_UJ
        extra = [0]*len(states)
        frame_cursor = 0
        for epoch, _, _, wire, *_ in epochs:
            if wire:
                while frame_cursor+1 < len(states) and work.frames[frame_cursor].arrival < epoch*SLOT_US:
                    frame_cursor += 1
                extra[frame_cursor] += BEACON
        terminal.sort()
        terminal = [(*row[:9], row[9]+frame_control_energy[ix], row[10]+extra[ix],
                     row[11]+extra[ix], *row[12:]) for ix, row in enumerate(terminal)]
    assert sum(r[9] for r in terminal) == len(states)*LOCAL_UJ+energy_spent+control_energy
    assert sum(r[10] for r in terminal) == wire_spent+control_bytes
    return dict(terminal=terminal, packets=packets, launches=launches, epochs=epochs, ledgers=ledgers,
                bank_events=bank_events, counters=dict(counters), control_bytes=control_bytes,
                control_energy=control_energy, feedback_bytes=feedback_bytes, grants=grant_events,
                devices=[dict(row) for row in node_journal], withheld=sorted(withheld),
                unresolved=sorted(audit_pending))
