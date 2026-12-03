"""Reconstruct progressive physical service and per-frame costs from the published journals."""
from collections import Counter, defaultdict
import csv
import gzip
from itertools import accumulate, groupby
import json
import sys

from check_release import CANDIDATE, ROOT, SCENARIOS

sys.path.insert(0, str(ROOT))
from experiments.profiles import workload


def groups(stream):
    selected = (r for r in csv.DictReader(stream) if r["policy"] == CANDIDATE)
    return groupby(selected, key=lambda r: (r["scenario"],int(r["seed"])))


def check_cell(work, frames, slices):
    stages = defaultdict(list)
    for r in slices:
        stages[int(r["frame_id"])].append({k:int(v) for k,v in r.items()
                                           if k not in ("scenario","policy")})
    prefix = tuple(accumulate(work.capacity, initial=0))
    tail = sorted(work.capacity)[len(work.capacity)//2]
    def volume(t):
        slot, rem = divmod(t,100_000)
        if slot>=len(work.capacity):
            return prefix[-1]*100_000 + (t-100_000*len(work.capacity))*tail
        return prefix[slot]*100_000 + rem*work.capacity[slot]
    radio, gpu = [], []
    mcu = [0]*work.devices
    levels = Counter()
    for e,f in zip(frames,work.frames,strict=True):
        i=f.index
        assert int(e["frame_id"]) == i and int(e["arrival_us"]) == f.arrival
        mcu[f.device] = max(mcu[f.device],f.arrival)+33_000
        done = mcu[f.device]
        assert done == int(e["mcu_done_us"])
        payload,energy,in_window,gpu_ms = 0,8712,0,0
        chain=stages.pop(i,[])
        for depth,s in enumerate(chain,start=1):
            assert s["depth"] == depth and s["device"] == f.device
            assert s["margin_seen"] == (f.local_q if depth==1 else f.tier1_q[depth-2])
            assert done == s["offer_us"] <= s["select_us"] and s["tx_start_us"] == s["select_us"]+400
            assert s["positive_heads"] >= 1 and s["surplus"] >= s["runner_up_surplus"] >= 0
            assert s["surplus"] > 0 and s["surplus"] == s["d"]-s["Q"]*s["air"]
            assert s["d"] == (480*(s["p_stop"]-s["p_next"])-s["H"]*work.fast_ms
                               -s["Z"]*((s["energy_uj"]+99)//100)-s["d_heavy"])
            bits=(2,2,4)[depth-1]
            packet=32+(f.elements*bits+7)//8
            assert s["bytes"] == packet and s["air"] == (packet+255)//256
            start,end=s["tx_start_us"],s["radio_done_us"]
            radio.append((start,end))
            target=volume(start)+packet*100_000
            assert volume(end-1) < target <= volume(end)
            obs=len(work.capacity)*100_000
            served=min(packet,(volume(min(obs,end))-volume(min(obs,start)))//100_000)
            assert served == s["window_bytes"]
            speed=2 if work.faded[min(s["select_us"]//100_000,len(work.faded)-1)] else 8
            active_us=(packet*8+speed-1)//speed
            price=300+(180 if bits==2 else 90)+(active_us*1122+999)//1000
            assert s["energy_uj"] == price
            done=s["gpu_done_us"]
            assert s["gpu_start_us"]>=end and done-s["gpu_start_us"]==1000*work.fast_ms
            gpu.append((s["gpu_start_us"],done))
            payload+=packet
            energy+=price
            in_window+=served
            gpu_ms+=work.fast_ms
            levels[depth]+=1
        depth=len(chain)
        assert int(e["codec"]) == (0,2,4,8)[depth]
        outcome=e["outcome"]
        if outcome=="tier2":
            start=int(e["heavy_start_us"])
            assert depth and start>=int(e["heavy_ready_us"])>=done
            done=int(e["heavy_done_us"])
            assert done-start == 1000*work.heavy_ms
            gpu.append((start,done))
            gpu_ms+=work.heavy_ms
        assert int(e["finish_us"]) >= done
        actual=(f.local_ok if outcome=="local" else f.tier1_ok[depth-1] if outcome=="tier1"
                else f.tier2_ok[depth-1] if outcome=="tier2" else False)
        assert int(e["correct"]) == actual
        cert={"local":0,"tier1":1}.get(outcome,-1)
        assert int(e["cert_tier"])==cert
        assert (int(e["total_uplink_bytes"]),int(e["uplink_bytes"]),int(e["energy_uj"]),
                int(e["gpu_used_ms"]),int(e["gpu_reserved_ms"])) == (payload,in_window,energy,gpu_ms,gpu_ms)
    assert not stages
    for server in (radio,gpu):
        server.sort()
        assert all(a[1]<=b[0] for a,b in zip(server,server[1:])), "physical service overlap"
    return levels


def run():
    out=ROOT/"results"
    cells=set()
    count=0
    levels=Counter()
    with gzip.open(out/"evidence.csv.gz","rt",newline="") as ff, gzip.open(out/"slices.csv.gz","rt",newline="") as fs:
        for (fk,fi),(sk,si) in zip(groups(ff),groups(fs),strict=True):
            assert fk==sk and fk not in cells
            cells.add(fk)
            frames,slices=list(fi),list(si)
            w=workload(*fk,450)
            levels.update(check_cell(w,frames,slices))
            count+=len(frames)
    assert cells == {(s,i) for s in SCENARIOS for i in range(24)}
    assert all(levels[d]>0 for d in (1,2,3))
    result={"validated_cells":len(cells),"validated_frames":count,
            "independently_verified_slices":dict(levels)}
    (out/"progressive_checks.json").write_text(json.dumps(result,indent=2)+"\n")
    print(result)


if __name__=="__main__":
    run()
