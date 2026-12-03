"""Progressive, event-driven replay sharing the reference arrivals, heads and servers."""
from collections import defaultdict, deque
from dataclasses import dataclass, field
from heapq import heappop, heappush
from itertools import count

from . import index, charges
from .baselines import EVIDENCE_FIELDS, FEEDBACK_US, Job, Radio, WINDOW, ceil_div
from .profiles import DEADLINE_US, LOCAL_UJ, MCU_US, RADIO_UNIT_BYTES, SLOT_US


@dataclass(slots=True)
class Progress(Job):
    depth: int = 0
    margin: int = 0
    stage_ok: bool = False
    ready: int = -1
    order: int = -1
    slices: list = field(default_factory=list)


@dataclass(slots=True)
class Ledger:
    debt: int = 0
    peak: int = 0
    accepted: int = 0
    errors: int = 0
    pending: int = 0
    max_pending: int = 0


SLICE_FIELDS = ('scenario','seed','policy','frame_id','device','depth','offer_us','select_us',
                'tx_start_us','radio_done_us','gpu_start_us','gpu_done_us','bytes','window_bytes',
                'energy_uj','margin_seen','Q','H','Z','p_stop','p_next','d','air','surplus',
                'positive_heads','runner_up_surplus','gate_eligible','d_heavy')
POLICY = 'ASH-Offload-B'
NO_REFINEMENT = 'Coarse-Only-B'


def simulate(work, policy=POLICY, evidence_writer=None, native=False, slice_writer=None,
             inference=None, common=False):
    if policy not in (POLICY, NO_REFINEMENT):
        raise ValueError(policy)
    if native:
        from . import native_abi as kernel
    else:
        kernel = index
    nslots = len(work.capacity)
    duration = nslots * SLOT_US
    radio = Radio(work.capacity)
    jobs = [Progress(route='progressive') for _ in work.frames]
    waiting = [deque() for _ in range(work.devices)]
    ledger = [[Ledger(), Ledger()] for _ in waiting]
    energy_price = [0]*work.devices
    energy_arrivals = [0]*work.devices
    frame_allowance = [0]*work.devices
    windows = [defaultdict(int) for _ in range(ceil_div(nslots, WINDOW))]
    events, serial = [], count()

    def put(t, event, frame_id=-1):
        # A grant at t sees all simultaneous readiness, price and feedback events.
        heappush(events, (t, 1 if event == 'grant' else 0, next(serial), event, frame_id))

    for tick in range(nslots+1):
        put(tick*SLOT_US, 'tick')
    mcu_free = [0]*work.devices
    for f in work.frames:
        mcu_free[f.device] = max(f.arrival, mcu_free[f.device]) + MCU_US
        put(mcu_free[f.device], 'mcu', f.index)

    q = h = reserved_air = reserved_gpu = gpu_free = peak_q = peak_h = peak_z = 0
    radio_busy = False
    grant_at = None
    slot = 0
    refills = count()

    def request_grant(t):
        nonlocal grant_at
        if not radio_busy and grant_at is None:
            grant_at = t
            put(t, 'grant')

    def eligible(f, j):
        tier = int(j.depth > 0)
        if inference is not None and tier == 0:
            return inference.local_eligible(f, j.margin)
        return kernel.gate_eligible(j.margin, index.FLOOR[tier], index.GAIN_Q,
                                    ledger[f.device][tier].debt)

    def finish(f, j, t, outcome, correct=False, cert=-1):
        if j.finish >= 0:
            raise AssertionError('duplicate terminal decision')
        j.finish, j.outcome, j.correct, j.certificate = t, outcome, bool(correct), cert
        if inference is not None:
            inference.finish(f, outcome, t)
        if cert >= 0:
            l = ledger[f.device][cert]
            l.accepted += 1
            l.pending += 1
            l.max_pending = max(l.pending, l.max_pending)
            put(t+FEEDBACK_US, 'feedback', f.index)

    def retirement(f, j, t):
        """Calculate the best currently available no-radio terminal contract."""
        accepts = eligible(f, j)
        stop, _ = kernel.forecast(j.depth, j.margin, accepts, 0, 0)
        if j.depth == 0:
            return stop, 0, accepts
        predicted = max(t, gpu_free) + 1000*work.heavy_ms
        late = ceil_div(max(0, predicted-f.arrival-DEADLINE_US), 1000)
        heavy = kernel.heavy_forecast(j.depth, j.margin, work.heavy_ms, late)
        benefit = kernel.gain(index.V, stop, heavy, h, work.heavy_ms, 0, 0)
        return stop, max(0, benefit), accepts

    def retire(f, j, t, fallback):
        nonlocal gpu_free, reserved_gpu
        _, heavy_gain, accepts = fallback
        if heavy_gain:
            j.heavy_ready_us, j.heavy_start_us = t, max(t, gpu_free)
            gpu_free = j.heavy_done_us = j.heavy_start_us + 1000*work.heavy_ms
            j.gpu_ms += work.heavy_ms
            j.reserve_gpu += work.heavy_ms
            reserved_gpu += work.heavy_ms
            put(gpu_free, 'heavy', f.index)
        elif accepts:
            label = 'tier1' if j.depth else 'local'
            # Resolve the evaluator's potential outcome only after committing the exit.
            correct = j.stage_ok if inference is not None else (
                f.tier1_ok[j.depth-1] if j.depth else f.local_ok)
            finish(f, j, t, label, correct, int(j.depth > 0))
        else:
            finish(f, j, t, 'abstain')

    def quote(f, j, t, fallback):
        if j.depth == 3 or work.capacity[slot] == 0 or (policy == NO_REFINEMENT and j.depth > 0):
            return None
        # Contiguous MSB-first slices; every request carries another header.
        bits = (2, 2, 4)[j.depth]
        payload = 32 + ceil_div(f.elements * bits, 8)
        tx_us = ceil_div(payload*8, 2 if work.faded[slot] else 8)
        energy = 300 + (180 if bits == 2 else 90) + ceil_div(tx_us*1122, 1000)
        if common:
            payload, energy = charges.slice_charge(f.elements, j.depth, j.depth+1, work.faded[slot])
        air = ceil_div(payload, RADIO_UNIT_BYTES)
        arrival_gpu = t + 400 + ceil_div(payload*SLOT_US, work.capacity[slot])
        predicted = max(arrival_gpu, gpu_free) + work.fast_ms*1000
        late = ceil_div(max(0, predicted-f.arrival-DEADLINE_US), 1000)
        stop, heavy_gain, accepts = fallback
        # A conservative margin forecast conditions the continuation cost on the
        # currently broadcast fast gate; it never reads unreached model outputs.
        projected_margin = kernel.project_margin(j.depth, j.margin)
        likely_reject = not kernel.gate_eligible(projected_margin, index.FLOOR[1],
                                                 index.GAIN_Q, ledger[f.device][1].debt)
        _, nxt = kernel.forecast(j.depth, j.margin, accepts, work.fast_ms, late, likely_reject)
        d = kernel.gain(index.V, stop, nxt, h, work.fast_ms, energy_price[f.device], ceil_div(energy,100))
        return (d-heavy_gain, air, payload, energy, stop, nxt, int(accepts), heavy_gain)

    def reconsider(f, j, t):
        j.ready, j.order = t, next(refills)
        fallback = retirement(f,j,t)
        offer = quote(f,j,t,fallback)
        if offer is None or not kernel.activate(offer[0], offer[1], q):
            retire(f,j,t,fallback)
        else:
            waiting[f.device].append(f.index)
            request_grant(t)

    while events:
        t, _, _, kind, ix = heappop(events)
        if kind == 'tick':
            s = t//SLOT_US
            if s:
                q = max(0, q - work.capacity[s-1]//RADIO_UNIT_BYTES) + reserved_air
                h = max(0, h - SLOT_US//1000) + reserved_gpu
                reserved_air = reserved_gpu = 0
                for dev in range(work.devices):
                    energy_price[dev] = max(0, energy_price[dev] + energy_arrivals[dev] - frame_allowance[dev])
                    energy_arrivals[dev] = frame_allowance[dev] = 0
                peak_q, peak_h, peak_z = max(peak_q,q), max(peak_h,h), max(peak_z,max(energy_price))
            slot = min(s,nslots-1)
            if s < nslots:
                w = windows[s//WINDOW]
                w['slots'] += 1
                w['capacity_bytes'] += work.capacity[s]
                w['bad_slots'] += work.faded[s]
                w['radio_q_sum'] += q
                w['gpu_q_sum'] += h
                for label, free in (('gpu',gpu_free),('radio',radio.free)):
                    backlog = max(0, free-t)
                    w[label+'_sum'] += backlog
                    w[label+'_peak'] = max(w[label+'_peak'], backlog)
                for l0,l1 in ledger:
                    for k,l in enumerate((l0,l1)):
                        w['threshold'+str(k)] += max(index.FLOOR[k],ceil_div(index.GAIN_Q*l.debt,1_000_000))
            continue

        if kind == 'grant':
            grant_at = None
            devices, quotes, arms, retired = [], [], [], []
            for dev, queue in enumerate(waiting):
                if not queue:
                    continue
                front = queue[0]
                f, j = work.frames[front], jobs[front]
                fallback = retirement(f,j,t)
                offer = quote(f,j,t,fallback)
                if offer is None or not kernel.activate(offer[0], offer[1], q):
                    queue.popleft()
                    retired.append((f,j,fallback))
                    continue
                devices.append(dev)
                quotes.append(offer)
                arms.append((offer[0], offer[1], j.order, f.index))
            winner = kernel.best_arm(arms, q)
            for frame, job, fallback in retired:
                retire(frame,job,t,fallback)
            if winner < 0:
                if any(waiting):
                    request_grant(t)
                continue
            dev = devices[winner]
            ix = waiting[dev].popleft()
            f, j = work.frames[ix], jobs[ix]
            d, air, payload, energy, stop, nxt, accepted, heavy_gain = quotes[winner]
            surplus = d-q*air
            runner_up = max((a[0]-q*a[1] for i,a in enumerate(arms) if i!=winner),default=0)
            radio_busy = True
            depth = j.depth
            stage = dict(zip(SLICE_FIELDS, (work.scenario,work.seed,policy,ix,dev,depth+1,
                        j.ready,t,t+400,-1,-1,-1,payload,0,energy,j.margin,q,h,energy_price[dev],
                        stop,nxt,d,air,surplus,len(arms),runner_up,accepted,heavy_gain),strict=True))
            j.slices.append(stage)
            j.bytes_total += payload
            j.energy_uj += energy
            energy_arrivals[dev] += ceil_div(energy,100)
            reserved_air += air
            reserved_gpu += work.fast_ms
            j.reserve_gpu += work.fast_ms
            put(t+400,'tx',ix)
            continue

        f, j = work.frames[ix], jobs[ix]
        if kind == 'mcu':
            j.mcu_done_us = t
            if inference is None:
                j.margin = f.local_q
            else:
                j.margin, j.stage_ok = inference.local(f)
            energy_arrivals[f.device] += ceil_div(LOCAL_UJ,100)
            frame_allowance[f.device] += index.ENERGY_ALLOWANCE
            reconsider(f,j,t)
        elif kind == 'tx':
            if inference is not None:
                inference.transmit(f, j.depth, j.slices[-1]['bytes'])
            stage = j.slices[-1]
            if common:
                expiry = max(t, f.arrival+DEADLINE_US)
                done, served, delivered = radio.send(t, stage["bytes"], expiry)
                if delivered < stage["bytes"]:
                    j.bytes_total -= stage["bytes"]-delivered
                    faded = work.faded[min(stage["select_us"]//SLOT_US, nslots-1)]
                    paid = charges.packet_energy(delivered, stage["bytes"], stage["energy_uj"], faded)
                    j.energy_uj -= stage["energy_uj"]-paid
                    j.bytes_window += served
                    j.reserve_gpu -= work.fast_ms
                    put(done, "expired", ix)
                    continue
            else:
                done, served = radio.send(t, stage["bytes"])
                assert done is not None
            stage = j.slices[-1]
            stage['radio_done_us'], stage['window_bytes'] = done, served
            j.bytes_window += served
            if j.depth == 0:
                j.tx_ready_us, j.tx_start_us = t,t
            j.radio_done_us = done
            put(done,'rx',ix)
        elif kind == 'expired':
            radio_busy = False
            request_grant(t)
            finish(f, j, t, 'abstain')
        elif kind == 'rx':
            radio_busy = False
            request_grant(t)
            start = max(t, gpu_free)
            gpu_free = start + 1000*work.fast_ms
            stage = j.slices[-1]
            stage['gpu_start_us'], stage['gpu_done_us'] = start,gpu_free
            if j.depth == 0:
                j.fast_ready_us, j.fast_start_us = t,start
            j.fast_done_us = gpu_free
            j.gpu_ms += work.fast_ms
            put(gpu_free,'fast',ix)
        elif kind == 'fast':
            j.depth += 1
            if inference is None:
                j.margin = f.tier1_q[j.depth-1]
            else:
                j.margin, j.stage_ok = inference.fast(f, j.depth)
            reconsider(f,j,t)
        elif kind == 'heavy':
            correct = f.tier2_ok[j.depth-1] if inference is None else inference.heavy(f, j.depth)
            finish(f,j,t,'tier2',correct)
        elif kind == 'feedback':
            l = ledger[f.device][j.certificate]
            wrong = not j.correct
            l.errors += wrong
            l.pending -= 1
            l.debt = kernel.update_risk(l.debt, wrong, index.ALPHA[j.certificate])
            if inference is not None and j.certificate == 0:
                inference.local_audit(f, wrong, l.debt)
            l.peak = max(l.peak,l.debt)
        else:
            raise ValueError(kind)

    key = dict(scenario=work.scenario,seed=work.seed,policy=policy)
    raw = dict.fromkeys(('frames correct timely_correct deadline_misses completed abstentions drops '
                         'local_n local_errors tier1_n tier1_errors tier2_n tier2_errors energy_uj '
                         'uplink_bytes total_uplink_bytes codec2_n codec4_n codec8_n gpu_used_ms').split(),0)
    latency = []
    for f,j in zip(work.frames,jobs,strict=True):
        response = j.finish-f.arrival
        assert response >= 0 and j.gpu_ms == j.reserve_gpu
        latency.append(response)
        w = windows[f.arrival//(SLOT_US*WINDOW)]
        pred = j.outcome != 'abstain'
        timely = pred and response <= DEADLINE_US
        for counts in (w,raw):
            for k,num in [('frames',1),('correct',int(j.correct)),('completed',int(pred)),
                          ('timely_correct',int(timely and j.correct)),('deadline_misses',int(not timely))]:
                counts[k] += num
            if pred:
                counts[j.outcome+'_n'] += 1
                counts[j.outcome+'_errors'] += not j.correct
            else:
                counts['abstentions'] += 1
        w['hard_frames'] += f.hard
        raw['energy_uj'] += j.energy_uj
        raw['uplink_bytes'] += j.bytes_window
        raw['total_uplink_bytes'] += j.bytes_total
        raw['gpu_used_ms'] += j.gpu_ms
        codec = (0,2,4,8)[j.depth]
        if codec:
            raw[f'codec{codec}_n'] += 1
        if evidence_writer is not None:
            evidence_writer.writerow((work.scenario,work.seed,policy,f.index,f.device,f.arrival,j.finish,
                j.outcome,int(j.correct),j.energy_uj,j.bytes_window,j.certificate,j.bytes_total,codec,j.route,
                j.gpu_ms,j.reserve_gpu,j.mcu_done_us,j.tx_ready_us,j.tx_start_us,j.radio_done_us,
                j.fast_ready_us,j.fast_start_us,j.fast_done_us,j.heavy_ready_us,j.heavy_start_us,j.heavy_done_us))
        if slice_writer is not None:
            slice_writer.writerows(j.slices)
    n,ms = len(latency),duration//1000
    latency.sort()
    def div(a,b):
        return a/b if b else ''
    q += reserved_air
    h += reserved_gpu
    result = {**key,**raw,'nodes':work.devices,'duration_ms':ms,
              **{f'p{x}_ms':latency[ceil_div(x*n,100)-1]/1000 if n else '' for x in (50,95,99)},
              'accuracy':div(raw['correct'],n),'risk':div(n-raw['correct'],n),'risk_sla_alpha':.10,
              'risk_sla_violation':int(n-raw['correct']>.10*n),'timely_accuracy':div(raw['timely_correct'],n),
              'deadline_miss_rate':div(raw['deadline_misses'],n),'energy_mj_frame':div(raw['energy_uj'],1000*n),
              'uplink_kbps':8*raw['uplink_bytes']/ms,'local_risk':div(raw['local_errors'],raw['local_n']),
              'tier1_risk':div(raw['tier1_errors'],raw['tier1_n']),
              **{f'mean_physical_{r}_ms':sum(w[r+'_sum'] for w in windows)/(1000*nslots) for r in ('gpu','radio')},
              **{f'peak_physical_{r}_ms':max(w[r+'_peak'] for w in windows)/1000 for r in ('gpu','radio')},
              'mean_gpu_q_ms':sum(w['gpu_q_sum'] for w in windows)/nslots,
              'mean_radio_q':sum(w['radio_q_sum'] for w in windows)/nslots,'radio_q_peak':max(peak_q,q),
              'gpu_q_peak_ms':max(peak_h,h),'energy_debt_peak':max(peak_z,max(max(0,z+a-b) for z,a,b in
              zip(energy_price,energy_arrivals,frame_allowance,strict=True))), 'radio_q_end':q,'gpu_q_end_ms':h,
              'gpu_reserved_ms':raw['gpu_used_ms']}
    audit = []
    for dev,pair in enumerate(ledger):
        for tier,l in enumerate(pair):
            alpha = index.ALPHA[tier]
            bound = 255_000_000//index.GAIN_Q + l.max_pending*(1_000_000-alpha)
            assert not l.pending and l.peak <= bound and 1_000_000*l.errors <= alpha*l.accepted+l.debt
            audit.append(dict(**key,device=dev,tier=tier,accepted=l.accepted,errors=l.errors,risk_ppm=alpha,
                        rate_q=index.GAIN_Q,outstanding_peak=l.max_pending,peak_debt_ppm=l.peak,
                        final_debt_ppm=l.debt,bound_ppm=bound))
    trajectories = []
    for i,w in enumerate(windows):
        slots = w['slots']
        trajectories.append({**key,'start_slot':i*WINDOW,'slots':slots,
              **{k:w[k] for k in ('frames','hard_frames','local_n','local_errors','tier1_n','tier1_errors',
                                   'deadline_misses','timely_correct','bad_slots','capacity_bytes')},
              'mean_physical_gpu_ms':w['gpu_sum']/(1000*slots),'mean_physical_radio_ms':w['radio_sum']/(1000*slots),
              'mean_radio_q':w['radio_q_sum']/slots,'mean_gpu_q_ms':w['gpu_q_sum']/slots,
              'mean_local_threshold':w['threshold0']/(slots*work.devices),
              'mean_tier1_threshold':w['threshold1']/(slots*work.devices)})
    return result,trajectories,audit
