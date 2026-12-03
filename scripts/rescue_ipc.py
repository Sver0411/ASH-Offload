"""Exercise compiled node and gateway processes over fragmented Unix sockets."""
from collections import Counter, defaultdict
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
from time import perf_counter_ns
import socket
from struct import pack, unpack
import subprocess
from tempfile import TemporaryDirectory
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments import rescue, rescue_kernel as kernel, charges
from experiments.grants import ticket
from experiments.profiles import workload
from experiments.rescue_calibration import fit
from socket_integration import classify, distance, exact, images, model, stop

EPOCH, SLICE, PREFIX, SCHEDULE, TERMINAL, AUDIT, CONFIG, STOP, START, RESERVE = range(1, 11)
OPERATIONS = ("epoch", "slice", "prefix", "dispatch", "terminal", "audit", "configure", "stop", "start", "reserve")
TIMINGS = defaultdict(list)


def percentiles(values):
    ordered = sorted(values)
    return {"samples":len(ordered), **{f"p{q}_us":ordered[(q*len(ordered)+99)//100-1]/1000
                                       for q in (50,95,99)}}


def words(*items):
    return pack("!"+"I"*len(items), *items)


def quad(value):
    return pack("!Q", value)


def request(link, op, data=b""):
    wire = words(len(data)+1)+bytes((op,))+data
    t = perf_counter_ns()
    # Fragment the length prefix and body on every transaction.
    link.sendall(wire[:2])
    link.sendall(wire[2:5])
    link.sendall(wire[5:])
    n, = unpack("!I", exact(link, 4))
    result = exact(link, n)
    TIMINGS[OPERATIONS[op-1]].append(perf_counter_ns()-t)
    return result


def signed(link, op, data=b""):
    return unpack("!i", request(link, op, data))[0]


class Transport:
    def __init__(self, links, gateway, nodes):
        self.links, self.gateway, self.nodes = links, gateway, nodes
        self.x = images()
        self.bank = model()
        self.counts = Counter()
        self.active = set()
        self.retired = set()
        self.pending = set()
        self.capacity = 0
        self.last_epoch_start = None
        bank = bytes(p for row in self.bank["small"] for p in row)
        assert signed(gateway, CONFIG, words(self.bank["small_scale"])+bank) == 0

    def epoch(self, slot, wire, capacity):
        self.capacity = capacity
        start = perf_counter_ns()
        if self.last_epoch_start is not None:
            TIMINGS["whole_replay_epoch"].append(start-self.last_epoch_start)
        self.last_epoch_start = start
        for link in self.links:
            msg = words(slot, capacity, capacity)+wire
            assert signed(link, EPOCH, words(slot, capacity, capacity+1)+wire) == 0
            assert signed(link, EPOCH, msg) == 1
            assert signed(link, EPOCH, msg) == 0
            assert signed(link, EPOCH, words(slot+1, capacity, capacity)+wire) == 0
            self.counts.update(epoch_receipts=1, rejected_duplicate_epochs=1,
                               rejected_stale_epochs=1, rejected_capacity_mismatches=1)

    def start(self, ix):
        assert ix not in self.active and ix not in self.retired
        for link in (self.links[self.nodes[ix]], self.gateway):
            assert signed(link, START, quad(ix)+words(self.nodes[ix])) == 0
        self.active.add(ix)

    def reserve(self, ix, branch, score, model, depth, value):
        data = quad(ix)+words(self.nodes[ix], rescue.BRANCHES.index(branch), score, model, depth)
        for link in (self.links[self.nodes[ix]], self.gateway):
            assert signed(link, RESERVE, data) == value
            assert signed(link, RESERVE, data) == value
        self.counts["reserve"] += 1

    def packet(self, ix, before, after, slot, size, complete=True):
        before, after = rescue.DEPTHS[before], rescue.DEPTHS[after]
        image = self.x[(ix*37+19) % len(self.x)][:64]
        symbols = bytes((v*255+8)//16 for v in image)
        link = self.links[self.nodes[ix]]
        elements = (size-56)*8//(after-before)
        suffix = bytes((before, after))+symbols
        data = quad(ix)+words(slot, size, self.capacity, elements, slot)+suffix
        assert signed(link, SLICE, quad(ix)+words(slot, size, self.capacity, elements, (slot+1)&0xffffffff)+suffix) == -1
        assert signed(link, SLICE, quad(ix)+words(slot, size+1, self.capacity, elements, slot)+suffix) == -1
        assert signed(link, SLICE, quad(ix)+words(slot, size, self.capacity+1, elements, slot)+suffix) == -1
        reply = request(link, SLICE, data)
        assert signed(link, SLICE, data) == -1
        remaining, = unpack("!i", reply[:4])
        assert remaining == min(12288, self.capacity-charges.BEACON_WIRE)-size
        assert len(reply[4:]) == size-56
        width = after-before
        sign_mapped = [((v^128) >> (8-after)) & ((1 << width)-1) for v in symbols]
        integer = 0
        for v in sign_mapped:
            integer = (integer << width) | v
        expected = integer.to_bytes(64*width//8, "big")
        assert reply[4:] == expected*((size-56)//len(expected))
        if not complete:
            self.counts["expired_slices"] += 1
            return
        received = request(self.gateway, PREFIX, quad(ix)+words(self.nodes[ix])+bytes((before, after))+reply[4:])
        width = 1 << (8-after)
        decoded = [((v//width*width + width//2)*16+127)//255 for v in symbols]
        logits = classify(decoded, self.bank["small"], 4, self.bank["small_scale"])
        label, *seen_logits = unpack("!I10i", received)
        oracle_label = min(range(10), key=lambda digit: min(distance(decoded, prototype)
                           for prototype in self.bank["small"][4*digit:4*digit+4]))
        assert seen_logits == list(logits) and label == oracle_label
        self.counts.update(slices=1, packed_bytes=len(reply)-4, cached_tensor_comparisons=1)
        self.counts[f"slices_{before}_to_{after}"] += 1

    def launch(self, t, jobs, incoming, batched, mask):
        arrival, deadline, key = incoming or (0, 0, 0)
        message = quad(t)+words(int(batched), len(jobs))+quad(arrival)+quad(deadline)+words(key)
        for due, model, solo in jobs:
            message += quad(due)+words(model, solo)
        assert signed(self.gateway, SCHEDULE, message) == mask
        self.counts["dispatches"] += 1
        self.counts["holds" if mask == 0 else "cancellations" if mask < 0 else "launches"] += 1

    def terminal(self, ix, branch, guarded, clock, model, depth, balances):
        assert ix in self.active and ix not in self.retired
        b = rescue.BRANCHES.index(branch) if branch else 4
        data = quad(ix)+words(self.nodes[ix])+quad(clock)
        for link in (self.links[self.nodes[ix]], self.gateway):
            expected = pack("!IiiIQQ4iI", 0, b, model, depth, ix, clock, *(v for _, v in balances), self.nodes[ix])
            assert request(link, TERMINAL, data) == expected
            assert request(link, TERMINAL, data) == expected
            assert signed(link, TERMINAL, quad(ix)+words(self.nodes[ix])+quad(clock+1)) == -1
        self.active.remove(ix)
        self.retired.add(ix)
        if guarded and branch:
            self.pending.add((ix, branch))
        self.counts["terminal"] += 1

    def audit(self, ix, branch, action, balance):
        b = rescue.BRANCHES.index(branch)
        data = quad(ix)+words(self.nodes[ix], b, action)
        for link in (self.links[self.nodes[ix]], self.gateway):
            assert signed(link, AUDIT, quad(ix)+words(self.nodes[ix], b, 1)) == -1
            assert signed(link, AUDIT, quad(ix)+words(self.nodes[ix], (b+1)%4, action)) == -1
            assert signed(link, AUDIT, data) == balance
            assert signed(link, AUDIT, data) == balance
            assert signed(link, AUDIT, quad(ix)+words(self.nodes[ix], b, 5-action)) == -1
        self.pending.discard((ix, branch))
        self.counts["delayed_receipts"] += 1


def process(close, role, node, devices, state, session):
    parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    close.enter_context(parent)
    parent.settimeout(10)
    with child:
        proc = subprocess.Popen([str(ROOT/"native/build/rescue_ipc"), str(child.fileno()), role,
                                 str(node), str(devices), str(state), str(session)],
                                pass_fds=(child.fileno(),))
    close.callback(stop, proc)
    return parent, proc


def restart_probe(folder):
    path = folder/"restart"
    frame = 0xffffffff
    orig = quad(frame)
    serials = (0xfffffffe, 0xffffffff, 0)
    with ExitStack() as close:
        link, proc = process(close, "node", 0, 1, path, 29)
        assert signed(link, START, orig+words(0)) == 0
        assert signed(link, RESERVE, orig+words(0, 0, 900, 0, 0)) == 5755
        terminal = request(link, TERMINAL, orig+words(0)+quad(33000))
        for i in range(1, 70):
            ident = quad(frame+i)
            assert signed(link, START, ident+words(0)) == 0
            assert len(request(link, TERMINAL, ident+words(0)+quad(33000))) == 52
        for epoch in serials:
            assert signed(link, EPOCH, words(epoch, 12000, 12000)+kernel.epoch_wire(0, 0, 0, epoch)) == 1
        assert signed(link, EPOCH, words(0x80000000, 12000, 12000)+kernel.epoch_wire(0, 0, 0, 0x80000000)) == 0
        assert signed(link, START, orig+words(0)) == -1
        assert not request(link, STOP)
        assert proc.wait(timeout=5) == 0
        # Simulate an interrupted append after the last durable record.
        with path.open("ab") as log:
            log.write(b"partial")
        link, proc = process(close, "node", 0, 1, path, 29)
        assert signed(link, START, orig+words(0)) == -1
        assert request(link, TERMINAL, orig+words(0)+quad(33000)) == terminal
        assert signed(link, AUDIT, orig+words(0, 0, 1)) == -1
        assert signed(link, AUDIT, orig+words(0, 0, 2)) == 6755
        assert signed(link, AUDIT, orig+words(0, 0, 2)) == 6755
        assert signed(link, EPOCH, words(0, 12000, 12000)+kernel.epoch_wire(0, 0, 0, 0)) == 0
        # Two messages in one write, parsed independently.
        start = words(13)+bytes((START,))+orig+words(0)
        link.sendall(start+start)
        assert exact(link, 16) == (words(4, 0xffffffff)*2)
        assert not request(link, STOP)
        assert proc.wait(timeout=5) == 0

    with ExitStack() as close:
        link, proc = process(close, "gateway", 2, 2, folder/"composite", 29)
        for device in (0, 1):
            assert signed(link, START, orig+words(device)) == 0
            assert signed(link, RESERVE, orig+words(device, 0, 900, 0, 0)) == 5755
            assert len(request(link, TERMINAL, orig+words(device)+quad(33000))) == 52
        assert signed(link, AUDIT, orig+words(1, 0, 3)) == 5755
        assert signed(link, AUDIT, orig+words(0, 0, 2)) == 6755
        assert not request(link, STOP)
        assert proc.wait(timeout=5) == 0



def main():
    work = workload("surge", 5017, 90, 16)
    with TemporaryDirectory(dir=ROOT/".build") as directory, ExitStack() as close:
        folder = Path(directory)
        peers = [process(close, "node" if i < work.devices else "gateway", i, work.devices,
                         folder/str(i), 31) for i in range(work.devices+1)]
        links, processes = zip(*peers, strict=True)
        fixture = 10_000
        transport = Transport(links[:-1], links[-1], {f.index:f.device for f in work.frames} | {fixture:0})
        reference = rescue.simulate(work, fit("surge"))
        trace = rescue.simulate(work, fit("surge"), native=True, transport=transport)
        assert reference == trace and len(transport.retired) == len(work.frames)
        whole_episode = dict(transport.counts)
        live_timings = {key:percentiles(values) for key,values in TIMINGS.items()}
        clock = []
        for _ in range(12_000):
            start = perf_counter_ns()
            clock.append(perf_counter_ns()-start)
        live_timings.update(clock_overhead=percentiles(clock))
        transport.start(fixture)
        for slot, (before, after) in enumerate(((0,1),(1,2),(2,3)), 100):
            size = 56+64*(rescue.DEPTHS[after]-rescue.DEPTHS[before])//8
            assert ticket(0, work.devices, slot, 24000, 24000)
            transport.epoch(slot, kernel.epoch_wire(0, 0, 0, slot), 24000)
            transport.packet(fixture, before, after, slot, size)
        transport.launch(2**32+1000, [(2**32+2000, 5, 3000)], None, True, -1)
        transport.launch(2**32-1000, [(2**32+2000, 5, 3000)], None, True, 1)
        balances = []
        # The node and gateway have identical prior balances for device zero.
        for b, branch in enumerate(rescue.BRANCHES):
            balance = next(row[9] for row in trace["ledgers"] if row[:2] == (0, branch))
            balances.append((branch, balance))
        transport.terminal(fixture, "", False, 10_300_000, -1, 0, balances)
        assert not transport.active and not transport.pending
        for link in links:
            assert not request(link, STOP)
        assert all(proc.wait(timeout=5) == 0 for proc in processes)
        restart_probe(folder)
        # Expired delivery stays local even after both grant and packing succeed.
        from dataclasses import replace
        from experiments.profiles import Frame, Workload
        from rescue_faults import Decisions
        draft = Frame(0, 0, 1000, False, 230, True, (224,)*3, (True,)*3, (True,)*3, 4096, False)
        outage = Workload("outage_after_grant", 1, 2, (0,8192,0,0,0), (False,)*5,
                          (draft, replace(draft,index=1,device=1,arrival=155000)), 36, 182)
        expiry_peers = [process(close, "node" if i < 2 else "gateway", i, 2, folder/f"expiry{i}", 32)
                        for i in range(3)]
        expiry = Transport([p[0] for p in expiry_peers[:2]], expiry_peers[2][0], {0:0,1:1})
        assert rescue.simulate(outage, Decisions(), native=True, transport=expiry) == rescue.simulate(outage, Decisions())
        assert expiry.counts["expired_slices"] == 1
        for link, proc in expiry_peers:
            assert not request(link, STOP)
            assert proc.wait(timeout=5) == 0
    with (ROOT/"native/build/rescue_ipc").open("rb") as binary:
        digest = hashlib.file_digest(binary, "sha256").hexdigest()
    result = dict(node_processes=work.devices, gateway_processes=1, episode_frames=len(work.frames),
                  full_parity=True, mismatches=0, durable_restart=True, partial_reads=True, partial_upload_fallback=True, missed_beacon_rejected=True, fixture_stage_counts=dict(transport.counts),
                  full_episode_counts=whole_episode,
                  executable_sha256=digest)
    (ROOT/"results/rescue_socket.json").write_text(json.dumps(result,indent=2)+"\n")
    (ROOT/"results/rescue_socket_timing.json").write_text(json.dumps(dict(
        clock="time.perf_counter_ns, latency includes clock overhead",
        scope="Unix-stream round trips include framing, worker and custody sync. Replay epoch includes Python event processing and repeated-receipt probes.",
        percentiles=live_timings), indent=2)+"\n")
    print(f"Rescue IPC: {len(processes)} compiled processes, {len(work.frames)} paired terminal records")


if __name__ == "__main__":
    main()
