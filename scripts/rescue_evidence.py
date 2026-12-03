"""Independent reconstruction of replay escrow, service and cohort accounting."""
from collections import Counter
from itertools import accumulate

from experiments import charges, rescue
from experiments.baselines import FEEDBACK_US
from experiments.profiles import DEADLINE_US, LOCAL_UJ, SLOT_US


def certificate(work, trace, begin, end):
    """Bound errors in an immutable offer-time cohort through final drain."""
    member = {f.index for f in work.frames if begin <= f.arrival < end}
    grouped = {}
    for t, ix, branch, action, _ in trace["bank_events"]:
        key = work.frames[ix].device, branch
        grouped.setdefault(key, []).append((t, ix, action))
    result = []
    pending = set(map(tuple, trace["unresolved"]))
    for node, branch, alpha, initial, *_ in trace["ledgers"]:
        cash = initial
        inherited = set()
        external_correct = external_cancel = 0
        for t, ix, action in grouped.get((node, branch), ()):
            change = (alpha-1000, 1000-alpha, 1000, 0)[action]
            if t < begin:
                cash += change
                if action == 0:
                    inherited.add(ix)
                else:
                    inherited.remove(ix)
            elif ix not in member:
                external_correct += 1000*(action == 2)
                external_cancel += (1000-alpha)*(action == 1)
        accepted = [r for r in trace["terminal"] if r[0] in member and r[1] == node and r[4] == branch]
        target_open = len(inherited & member)
        unresolved = sum((r[0], branch) in pending for r in accepted)
        known_wrong = sum(not r[7] and (r[0], branch) not in pending for r in accepted)
        credits = cash+(1000-alpha)*target_open+external_correct+external_cancel
        bound = min(len(accepted), (credits+alpha*len(accepted))//1000)
        if accepted and initial:
            assert known_wrong+unresolved <= bound
        result.append(dict(device=node, branch=branch, alpha=alpha, initial_cash=cash,
                           inherited_target_reserves=target_open, inherited_external_reserves=len(inherited)-target_open,
                           external_correct_credit=external_correct, external_cancel_credit=external_cancel,
                           accepted=len(accepted), known_wrong=known_wrong, unresolved=unresolved,
                           error_bound=bound))
    return result


def independent(work, trace, policy=rescue.FINAL, feedback=None):
    rows = trace["terminal"]
    assert len(rows) == len(work.frames)
    prefix = tuple(accumulate(work.capacity, initial=0))
    end_window = len(work.capacity)*SLOT_US
    tail = sorted(work.capacity)[len(work.capacity)//2] if work.capacity[-1] else 0

    def integrated(t):
        slot, elapsed = divmod(t, SLOT_US)
        if slot >= len(work.capacity):
            return prefix[-1]*SLOT_US+(t-end_window)*tail
        return prefix[slot]*SLOT_US+elapsed*work.capacity[slot]

    debits, charges_by_frame, energy_by_frame, window_by_frame, gpu = (Counter() for _ in range(5))
    caps, beacons = {}, []
    for expected_epoch, E in enumerate(trace["epochs"]):
        epoch, live, grant, wire, *_ = E
        assert epoch == expected_epoch and live == work.capacity[epoch]
        assert grant == (live-charges.BEACON_WIRE if wire else 0)
        if wire:
            assert len(bytes.fromhex(wire)) == 16 and int(wire[-8:], 16) == epoch
            beacons.append(epoch)
        caps[epoch] = grant
    assert len(caps) == len(work.capacity)
    received, arrivals, used = {}, {}, set()
    radio_free = 0
    for p in trace["packets"]:
        ix, device, epoch, before, after, model, issued, start, done, size, inside, paid, left, lo, hi, delivered = p
        frame = work.frames[ix]
        assert frame.device == device and epoch == min(issued//SLOT_US, len(work.capacity)-1)
        assert (epoch, device) not in used
        used.add((epoch, device))
        rotation = min(work.devices, max(1, caps[epoch]//charges.MIN_SLICE))
        assert caps[epoch] and (device-epoch%work.devices)%work.devices < rotation
        assert 0 <= before < after <= 3 and before == received.get(ix, 0)
        assert max(radio_free, issued+charges.TX_SETUP) <= start < done <= frame.arrival+DEADLINE_US
        expected = (frame.elements*(rescue.DEPTHS[after]-rescue.DEPTHS[before])+7)//8+32+24
        assert size == expected and 0 <= inside <= delivered <= size <= rescue.SLOT_NODE_CAP
        assert delivered == min(size, (integrated(done)-integrated(start))//SLOT_US)
        assert inside == min(size, (integrated(min(done, end_window))-integrated(min(start, end_window)))//SLOT_US)
        if delivered == size:
            assert integrated(done-1)-integrated(start) < size*SLOT_US
            received[ix] = after
            arrivals[ix, after] = done
        else:
            assert done == frame.arrival+DEADLINE_US
        assert paid == 300+(3-after)*90+(delivered*(4488 if work.faded[epoch] else 1122)+999)//1000
        assert hi-lo == paid
        debits[epoch] += size
        assert left == caps[epoch]-debits[epoch] >= 0
        charges_by_frame[ix] += delivered
        energy_by_frame[ix] += paid
        window_by_frame[ix] += inside
        radio_free = done
    physical_end = 0
    counters = trace["counters"]
    assert sum(p[9] for p in trace["packets"]) == sum(g[4] for g in trace["grants"])
    assert len({(g[1], g[2], g[3]) for g in trace["grants"]}) == len(trace["grants"])
    for _, _, model, _, _, credit, fast, heavy in trace["grants"]:
        assert model in (1, 2) and credit >= 0 and 0 <= fast <= 16*work.fast_ms*1000 and 0 <= heavy <= 4*work.heavy_ms*1000
    for begin, end, model, depth, ids, promised, occupied, heads, incoming in trace["launches"]:
        assert begin >= physical_end and 1 <= len(ids) <= 4 and len(set(ids)) == len(ids)
        solo = (work.fast_ms if model == 1 else work.heavy_ms)*1000
        expected_keys = {(work.frames[i].elements, model, depth) for i in ids}
        assert len(expected_keys) == 1
        key = next(iter(expected_keys))
        for i in ids:
            assert dict(heads)[i][1:] == ((key[0] << 4)|(model << 2)|depth, solo)
            assert begin >= arrivals[i, depth] and end <= work.frames[i].arrival+DEADLINE_US
        assert promised == len(ids)*solo and end-begin == occupied == solo+(len(ids)-1)*((solo+3)//4)
        clock_before, clock_after = begin, end
        for i, (due, _, service) in heads:
            clock_before += service
            if i not in ids:
                clock_after += service
                assert clock_before > due or clock_after <= due
        physical_end = end
        for place, i in enumerate(ids):
            gpu[i] += occupied//len(ids)+(place < occupied % len(ids))
    assert counters.get("reserved_gpu_us", 0) == sum(gpu.values())+counters.get("gpu_batch_savings_us", 0)+counters.get("canceled_gpu_us", 0)
    assert sum((work.fast_ms if g[2] == 1 else work.heavy_ms)*1000 for g in trace["grants"]) == counters.get("reserved_gpu_us", 0)

    guarded, alphas, initial = rescue.bank_config(policy)
    keys = {(d,b): (alphas[i], initial) for d in range(work.devices) for i,b in enumerate(rescue.BRANCHES)}
    assert len(trace["ledgers"]) == len(keys) == len({tuple(r[:2]) for r in trace["ledgers"]})
    assert {tuple(r[:2]) for r in trace["ledgers"]} == keys.keys()
    expected_audits, unresolved, withheld = {}, set(), []
    for row, frame in zip(rows, work.frames, strict=True):
        ix, device, arrival, done, branch, model, depth, ok, local, energy, wire, inside, gpu_us, _ = row
        assert (ix, device, arrival, local) == (frame.index, frame.device, frame.arrival, frame.local_ok)
        assert arrival <= done <= arrival+DEADLINE_US and inside <= wire and gpu_us == gpu[ix]
        assert branch in (*rescue.BRANCHES, "abstain")
        expected_model = {"abstain":-1, "early_draft":0, "deadline_draft":0, "fast_prefix":1, "heavy":2}[branch]
        assert model == expected_model and (1 <= depth <= 3 if model > 0 else depth == 0)
        expected = (False, frame.local_ok, frame.tier1_ok[depth-1], frame.tier2_ok[depth-1])[model+1]
        assert ok == expected
        if guarded and model >= 0:
            times = (FEEDBACK_US,) if feedback is None else feedback(ix, branch)
            if times:
                expected_audits[ix, branch] = (done+min(times), 2 if ok else 3, len(times))
            else:
                unresolved.add((ix, branch))
        if model == -1 and rescue.sample_withheld(work, frame):
            withheld.append((ix, device, int(frame.local_ok), tuple(map(int, frame.tier1_ok)),
                             tuple(map(int, frame.tier2_ok))))
    assert list(trace["withheld"]) == withheld
    assert sorted(unresolved) == list(trace["unresolved"])
    assert trace["feedback_bytes"] == charges.LABEL_BACKHAUL_BYTES*sum(a[2] for a in expected_audits.values())

    cash = {key: amount for key, (_, amount) in keys.items()}
    live = {key: set() for key in keys}
    peak, canceled, accepted, errors = (Counter() for _ in range(4))
    resolved, ever = set(), set()
    last = -1
    for t, ix, branch, action, reported in trace["bank_events"]:
        assert guarded and t >= last and action in range(4)
        last = t
        row = rows[ix]
        key = row[1], branch
        pair = ix, branch
        alpha, _ = keys[key]
        open_ids = live[key]
        if action == 0:
            assert row[2] <= t <= row[3] and pair not in ever
            ever.add(pair)
            open_ids.add(ix)
            peak[key] = max(peak[key], len(open_ids))
        else:
            assert ix in open_ids
            open_ids.remove(ix)
            if action == 1:
                assert t == row[3] and branch != row[4]
                canceled[key] += 1
            else:
                assert expected_audits[pair][:2] == (t, action)
                resolved.add(pair)
                accepted[key] += 1
                errors[key] += action == 3
        cash[key] += (alpha-1000, 1000-alpha, 1000, 0)[action]
        assert cash[key] == reported >= 0 and len(open_ids) <= rescue.PENDING_LIMIT
    assert resolved == expected_audits.keys()
    assert {(ix, b) for (_, b), ids in live.items() for ix in ids} == unresolved
    for device, branch, alpha, start_cash, n, wrong, max_pending, denied, canceled_n, balance, pending in trace["ledgers"]:
        key = device, branch
        assert (alpha, start_cash) == keys[key] and denied >= 0
        assert (n, wrong, max_pending, canceled_n, balance, pending) == (
            accepted[key]+len(live[key]), errors[key], peak[key], canceled[key], cash[key], len(live[key]))

    frame_cursor = 0
    for epoch in beacons:
        while frame_cursor+1 < len(rows) and rows[frame_cursor][2] < epoch*SLOT_US:
            frame_cursor += 1
        energy_by_frame[frame_cursor] += work.devices*charges.CONTROL_RX_UJ
        charges_by_frame[frame_cursor] += charges.BEACON_WIRE
        window_by_frame[frame_cursor] += charges.BEACON_WIRE
    assert trace["control_bytes"] == len(beacons)*charges.BEACON_WIRE
    assert trace["control_energy"] == len(beacons)*work.devices*charges.CONTROL_RX_UJ
    for ix, row in enumerate(rows):
        assert row[9:12] == (LOCAL_UJ+energy_by_frame[ix], charges_by_frame[ix], window_by_frame[ix])
    for device, journal in enumerate(trace["devices"]):
        own = [r for r in rows if r[1] == device]
        assert journal.get("offers", 0) == len(own) == journal.get("terminals", 0)
        assert journal.get("predictions", 0) == sum(r[4] != "abstain" for r in own)
        assert journal.get("timely_correct", 0) == sum(r[7] for r in own)
        assert journal.get("gpu_occupied_us", 0) == sum(r[12] for r in own)
        assert journal.get("granted_bytes", 0) == sum(p[9] for p in trace["packets"] if p[1] == device)
        assert journal.get("transmitted_bytes", 0) == sum(p[-1] for p in trace["packets"] if p[1] == device)
    return True
