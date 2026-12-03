"""Run the candidate in closed loop across independent processes on real UNIX sockets."""
import argparse
from collections import Counter
from contextlib import ExitStack
import csv
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments import index
from experiments.baselines import EVIDENCE_FIELDS
from experiments.native_abi import NativeMcuGate, pack_slice
from experiments.profiles import Frame, Workload, SLOT_US, workload
from experiments.progressive import simulate, SLICE_FIELDS
from native_parity import reference_slice

LENGTH = struct.Struct("!I")
PACKET = struct.Struct("!4s7I")
DEPTH = (0, 2, 4, 8)
ELEMENTS = 4096
NODES = 8


def exact(sock, n):
    data = bytearray()
    while len(data) < n:
        block = sock.recv(n - len(data))
        if not block:
            raise EOFError("connection closed before message finished")
        data.extend(block)
    return bytes(data)


def send(sock, values):
    data = json.dumps(values, separators=(",", ":")).encode()
    sock.sendall(LENGTH.pack(len(data)) + data)


def recv(sock):
    size, = LENGTH.unpack(exact(sock, LENGTH.size))
    if size > 32768:
        raise ValueError("oversized control message")
    return json.loads(exact(sock, size))


def images():
    with gzip.open(ROOT/"data/digits.csv.gz", "rt") as source:
        return [list(map(int, row)) for row in csv.reader(source)]


def model():
    return json.loads((ROOT/"data/digit_heads.json").read_text())


def pool(pixels):
    return [(2 + sum(pixels[(2*r + dy)*8 + 2*c + dx] for dy in (0,1) for dx in (0,1))) // 4
            for r in range(4) for c in range(4)]


def distance(x, y):
    return sum((a-b)**2 for a,b in zip(x,y))


def classify(x, bank, per_class, scale):
    scores = [min(distance(x,c) for c in bank[i:i+per_class]) for i in range(0,len(bank),per_class)]
    best = min(scores)
    return tuple(127 - min(255, (s-best)*128//scale) for s in scores)


def heavy_predict(x, training):
    variants = []
    for dy, dx in ((0,0), (1,0), (-1,0), (0,1), (0,-1)):
        variants.append([x[(r-dy)*8+c-dx] if 0 <= r-dy < 8 and 0 <= c-dx < 8 else 0
                         for r in range(8) for c in range(8)])
    return min(training, key=lambda row: min(distance(v,row) for v in variants))[64]


def symbols(x):
    return [(v*255 + 8)//16 - 128 for v in x]


def worker(fd, device):
    pixels, heads = [row[:64] for row in images()], model()
    gate = NativeMcuGate(index.ALPHA[0], index.GAIN_Q, index.FLOOR[0])
    active, pending = {}, set()
    with socket.socket(fileno=fd) as link:
        send(link, ["ready", device, os.getpid()])
        while True:
            op, *args = recv(link)
            if op == "start":
                frame_id, sample = args
                assert frame_id not in active and sample % 3 == 0
                x = pixels[sample]
                head = classify(pool(x), heads["local"], 1, heads["local_scale"])
                active[frame_id] = [head, symbols(x), 0]
                _, margin = gate.observe(head)
                send(link, [frame_id, margin, head.index(max(head))])
            elif op == "gate":
                frame_id, = args
                accepted, margin = gate.observe(active[frame_id][0])
                send(link, [frame_id, margin, accepted])
            elif op == "grant":
                frame_id, depth = args
                state = active[frame_id]
                assert state[2] == depth
                before, after = DEPTH[depth:depth+2]
                # Tile the image, stream one aligned scratch chunk at a time.
                chunk = state[1] * 4
                payload = b"".join(pack_slice(chunk,before,after) for _ in range(ELEMENTS//256))
                link.sendall(PACKET.pack(b"PWH1", frame_id, device, before, after, ELEMENTS,
                                         len(payload), zlib.crc32(payload)) + payload)
                state[2] += 1
            elif op == "result":
                frame_id, outcome, label, finish = args
                head = active.pop(frame_id)[0]
                if outcome == "local":
                    assert label == head.index(max(head))
                    pending.add(frame_id)
                assert label is None if outcome == "abstain" else 0 <= label < 10
                send(link, [frame_id, finish])
            elif op == "audit":
                frame_id, error = args
                pending.remove(frame_id)
                gate.feedback(error)
                send(link, [frame_id, gate.risk_debt_ppm])
            elif op == "stop":
                assert not (active or pending)
                send(link, ["stopped", device, gate.risk_debt_ppm])
                return
            else:
                raise ValueError(op)


def make_work():
    with (ROOT/"data/digits_replay.csv").open() as f:
        cases = [r for r in csv.DictReader(f) if r["hard"] == "0"]
    frames, samples = [], []
    # Include isolated arrivals and synchronous groups so both complex refinements
    # and competition for one grant can be observed on the same transport.
    for wave in range(64):
        devices = range(NODES) if wave % 4 == 0 else (wave % NODES,)
        for dev in devices:
            i = len(frames)
            row = cases[(i*37 + 19) % len(cases)]
            sample_id = int(row["sample_id"])
            samples.append(sample_id)
            frames.append(Frame(i,dev,wave*5*SLOT_US,False,int(row["local_q"]),
                          bool(int(row["local_correct"])),tuple(int(row[f"t1_q{k}"]) for k in DEPTH[1:]),
                          tuple(bool(int(row[f"t1_correct{k}"])) for k in DEPTH[1:]),
                          tuple(bool(int(row[f"t2_correct{k}"])) for k in DEPTH[1:]),ELEMENTS,False))
    air = workload("fade", 7, 326, NODES)
    return Workload("socket",7,NODES,air.capacity,air.faded,tuple(frames),36,182), samples


class Transport:
    """Inference and wire adapter. Predictions originate from pixels or received bytes."""
    def __init__(self, links, samples):
        self.links, self.samples = links, samples
        self.rows, self.heads = images(), model()
        self.training = [r for i,r in enumerate(self.rows) if i%3]
        self.latest, self.prefixes = {}, {}
        self.counts = Counter()

    def image(self,f):
        return self.rows[self.samples[f.index]]

    def local(self,f):
        link = self.links[f.device]
        send(link, ["start", f.index, self.samples[f.index]])
        fid, margin, prediction = recv(link)
        assert fid == f.index
        self.latest[f.index] = prediction
        self.counts["node_heads"] += 1
        return margin, prediction == self.image(f)[64]

    def local_eligible(self, f, wanted_margin):
        link = self.links[f.device]
        send(link, ["gate", f.index])
        fid, margin, accepted = recv(link)
        assert fid == f.index and margin == wanted_margin
        self.counts["native_node_gate_checks"] += 1
        return accepted

    def transmit(self, f, depth, footprint):
        link = self.links[f.device]
        send(link, ["grant",f.index,depth])
        header = PACKET.unpack(exact(link, PACKET.size))
        magic, fid, dev, before, after, elements, length, crc = header
        assert (magic,fid,dev,before,after,elements,length+PACKET.size) == (
            b"PWH1",f.index,f.device,DEPTH[depth],DEPTH[depth+1],ELEMENTS,footprint)
        payload = exact(link, length)
        original = symbols(self.image(f)[:64])
        assert zlib.crc32(payload) == crc
        assert payload == reference_slice(original,before,after)*(elements//64)
        prefix = self.prefixes.setdefault(f.index, bytearray(elements))
        width = after-before
        mask = (1 << width)-1
        i = 0
        for byte in payload:
            for shift in range(8-width,-1,-width):
                prefix[i] |= ((byte >> shift) & mask) << (8-after)
                i += 1
        assert i == elements
        self.counts[f"packets_{before}_to_{after}"] += 1
        self.counts["header_bytes"] += PACKET.size
        self.counts["payload_bytes"] += length

    def decoded(self, f, depth):
        width = 1 << (8-DEPTH[depth])
        prefix = self.prefixes[f.index]
        # Pixels use centered two's-complement bytes on the wire. Average every
        # received tile after midpoint reconstruction for the classifier input.
        sensor = [(((q ^ 128) + width//2)*16 + 127)//255 for q in prefix]
        return [sum(sensor[j::64])//(ELEMENTS//64) for j in range(64)]

    def fast(self, f, depth):
        x = self.decoded(f,depth)
        logits = classify(x,self.heads["small"],4,self.heads["small_scale"])
        top, runner = sorted(logits,reverse=True)[:2]
        prediction = self.latest[f.index] = logits.index(top)
        return top - runner, prediction == self.image(f)[64]

    def heavy(self, f, depth):
        prediction = self.latest[f.index] = heavy_predict(self.decoded(f,depth),self.training)
        self.counts[f"heavy_at_{DEPTH[depth]}_bits"] += 1
        return prediction == self.image(f)[64]

    def finish(self, f, outcome, t):
        link = self.links[f.device]
        label = self.latest.pop(f.index)
        send(link, ["result",f.index,outcome,None if outcome=="abstain" else label,t])
        assert recv(link) == [f.index,t]
        self.prefixes.pop(f.index,None)
        self.counts[outcome] += 1
        self.counts["terminal_replies"] += 1

    def local_audit(self, f, wrong, debt):
        link = self.links[f.device]
        send(link, ["audit",f.index,int(wrong)])
        assert recv(link) == [f.index,debt]
        self.counts["local_audits"] += 1


def simulate_traces(work, transport=None):
    frames, slices = io.StringIO(), io.StringIO()
    result = simulate(work,evidence_writer=csv.writer(frames),native=transport is not None,
                      slice_writer=csv.DictWriter(slices,SLICE_FIELDS),inference=transport)
    return result, frames.getvalue(), slices.getvalue()


def stop(proc):
    if proc.poll() is None:
        proc.kill()
        proc.wait()


def run(output):
    work, samples = make_work()
    ref = simulate_traces(work)
    with ExitStack() as close:
        links, workers = [], []
        for dev in range(NODES):
            parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
            links.append(close.enter_context(parent))
            parent.settimeout(20)
            with child:
                worker_process = subprocess.Popen([sys.executable,__file__,"--fd",str(child.fileno()),
                                                  "--device",str(dev)],pass_fds=(child.fileno(),))
            workers.append(worker_process)
            close.callback(stop,worker_process)
        ready = [recv(link) for link in links]
        assert [r[:2] for r in ready] == [["ready",i] for i in range(NODES)]
        assert len({r[2] for r in ready} | {os.getpid()}) == NODES+1
        transport = Transport(links,samples)
        deployed = simulate_traces(work,transport)
        assert ref == deployed, "socket inference changed a frame, slice, metric or ledger"
        assert not transport.latest and not transport.prefixes
        m, _, ledgers = deployed[0]
        for dev,link in enumerate(links):
            send(link,["stop"])
            assert recv(link) == ["stopped",dev,ledgers[dev*2]["final_debt_ppm"]]
        assert all(p.wait(timeout=15)==0 for p in workers)
    counts = transport.counts
    assert counts["terminal_replies"] == len(work.frames)
    assert counts["payload_bytes"] + counts["header_bytes"] == m["total_uplink_bytes"]
    assert counts["local_audits"] == m["local_n"]
    assert all(counts[f"packets_{a}_to_{b}"] for a,b in zip(DEPTH,DEPTH[1:]))
    stages = list(csv.DictReader(io.StringIO(deployed[2]),fieldnames=SLICE_FIELDS))
    contested = sum(int(s["positive_heads"])>1 for s in stages)
    assert contested
    result = dict(nodes=NODES, gateway_processes=1, slots=len(work.capacity), frames=len(work.frames),
             transport="AF_UNIX/SOCK_STREAM socketpair across spawned processes",
             model="held-out digits; pooled local prototype, four-prototype fast, aligned nearest neighbour heavy",
             fixture="64 repeats of one 8x8 image in each 4096-symbol tensor",
             timing="logical radio/GPU service time; real process, classifier and payload execution",
             full_frame_parity=len(work.frames), full_slice_parity=len(stages), contested_grants=contested,
             frame_sha256=hashlib.sha256(deployed[1].encode()).hexdigest(),
             slice_sha256=hashlib.sha256(deployed[2].encode()).hexdigest(), **counts)
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fd",type=int)
    parser.add_argument("--device",type=int)
    parser.add_argument("--output",type=Path,default=ROOT/"results/socket.json")
    args = parser.parse_args()
    if args.fd is None:
        run(args.output)
    else:
        worker(args.fd,args.device)
