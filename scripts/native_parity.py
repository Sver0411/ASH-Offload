"""Bit-for-bit deployed ABI checks against the evaluation implementation."""
import ctypes as C
from hashlib import sha256
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments import native_abi as ctl


def parity():
    seed = 733107
    rng = random.Random(seed)
    digest = sha256()
    counts = {}
    accepted_count = rejected_count = 0

    def same(key, expected, actual):
        if expected != actual:
            raise AssertionError((key, expected, actual))
        counts[key] = counts.get(key, 0) + 1
        digest.update(f"{key} {expected!r}\n".encode())

    for risk, rate, floor in [(0, 255, 255), (1_000_000, 1, 0), (100000, 32, 143),
                               (500000, 128, 64), (35000, 9, 0)]:
        reference = ctl.McuGate(risk, rate, floor, 20)
        native = ctl.NativeMcuGate(risk, rate, floor, 20)
        pending = []
        for step in range(1200):
            classes = rng.choice([2, 3, 8, 32, 256])
            logits = [rng.randint(-128, 127) for _ in range(classes)]
            if step % 19 == 0:
                logits = [127, -128]
            if step % 23 == 0:
                logits = [-128] * classes
            for due, error in sorted(pending):
                if due > step:
                    break
                reference.feedback(error)
                native.feedback(error)
                same("feedback_state", reference.risk_debt_ppm, native.risk_debt_ppm)
                pending.remove((due, error))
            outcome = reference.observe(logits)
            same("gate_and_margin", outcome, native.observe(logits))
            if outcome[0]:
                accepted_count += 1
                pending.append((step + rng.randint(1, 8), rng.random() < .13))
            else:
                rejected_count += 1
            energy = rng.randint(0, 40)
            reference.charge(energy)
            native.charge(energy)
            same("energy_debt", reference.debt, native.debt)
            options = [(rng.randint(-9, 30), rng.randint(1, 100), rng.randrange(220), rng.randint(0, 24))
                       for _ in range(3)]
            q, v, g = rng.randrange(100), rng.randrange(100), rng.randrange(100)
            same("compression_choice", reference.select_compression(options, q, v, g),
                 native.select_compression(options, q, v, g))
        for _, error in sorted(pending):
            reference.feedback(error)
            native.feedback(error)
            same("feedback_state", reference.risk_debt_ppm, native.risk_debt_ppm)
    assert accepted_count and rejected_count

    for n in [0, 1, 2, 3, 4, 5, 8, 31, 255, 256, 257, 4096, 6144, 8192]:
        features = [rng.randint(-128, 127) for _ in range(n)]
        for mode in (2, 4, 8):
            expected = ctl.McuGate.compress(features, mode)
            actual = ctl.NativeMcuGate.compress(features, mode)
            same("packed_payload", expected, actual)
            assert len(actual) == (mode * n + 7) // 8
            if n >= 256:
                chunks = (features[i:i+256] for i in range(0, n, 256))
                same("streamed_payload", expected, b"".join(ctl.NativeMcuGate.compress(c, mode)
                                                             for c in chunks))

    for _ in range(300):
        width, classes = rng.randint(1, 256), rng.randint(2, 15)
        features = [rng.randint(-128, 127) for _ in range(width)]
        weights = [[rng.randint(-128, 127) for _ in range(width)] for _ in range(classes)]
        bias = [rng.choice([-(1 << 31), (1 << 31) - 1, rng.randint(-100, 100)]) for _ in weights]
        shift = rng.randint(0, 31)
        same("affine_logits", ctl.McuGate.affine(features, weights, bias, shift),
             ctl.NativeMcuGate.affine(features, weights, bias, shift))

    for n in [0, 1, 8, 32, 128, 512]:
        for episode in range(30):
            rows, debts = [], []
            for _ in range(n):
                limits = (0, ctl.U32, rng.randrange(1000))
                debts.append(rng.choice(limits))
                opts = [(rng.randint(-ctl.MAX_COST, ctl.MAX_COST), rng.randint(0, ctl.MAX_COST),
                         rng.randint(0, ctl.MAX_COST), rng.randint(0, ctl.MAX_COST))
                        for _ in range(rng.randint(1, 8))]
                if episode % 4 == 0:
                    opts = [opts[0]] * len(opts)
                rows.append(opts)
            q = [rng.choice([0, ctl.U32, rng.randrange(10000)]) for _ in range(3)]
            args = (rows, q[0], q[1], debts, q[2])
            expected, actual = ctl.Gateway.schedule(*args), ctl.NativeGateway.schedule(*args)
            same("scheduler_slots", expected, actual)
            counts["node_decisions"] = counts.get("node_decisions", 0) + len(actual)
            if episode % 4 == 0:
                assert actual == [0] * n

    for args in [(0, 0, 0), (0, 3, 8), (15, 5, 4), (ctl.U32, 5, ctl.U32)]:
        same("queue_update", ctl.Gateway.advance(*args), ctl.NativeGateway.advance(*args))
    for _ in range(1000):
        args = [rng.randrange(65535) for _ in range(3)]
        same("queue_update", ctl.Gateway.advance(*args), ctl.NativeGateway.advance(*args))

    # Known wire examples, ties, saturation and threshold equality have
    # hand-computed answers independent of both implementations.
    for api in (ctl.McuGate, ctl.NativeMcuGate):
        gate = api(500000, 128, 0, 0)
        assert gate.observe([0, 0]) == (True, 0)
        gate.feedback(True)
        assert gate.observe([63, 0]) == (False, 63)
        assert gate.observe([64, 0]) == (True, 64)
        assert gate.observe([127, -128]) == (True, 255)
        assert gate.compress([-128, -1, 0, 127, 64], 2) == bytes.fromhex("b140")
        assert gate.compress([-128, 127, -1], 4) == bytes.fromhex("87f0")
        assert gate.affine([1, -1], [[-5, 0], [127, -128]], [0, 2**31-1], 1) == (-2, 127)
        gate.charge(ctl.U32)
        try:
            gate.charge(1)
        except ValueError:
            assert gate.debt == ctl.U32
        else:
            raise AssertionError("energy overflow not rejected")

    # Exercise C argument checks directly, bypassing Python input validation.
    lib = ctl._lib()
    reference = ctl.NativeMcuGate()
    storage = (C.c_uint8 * 1)(123)
    written = C.c_size_t(91)
    features = (C.c_int8 * 2)(1, -1)
    assert lib.ash_pack_i8(features, 2, 8, storage, 1, C.byref(written)) == -1
    assert (storage[0], written.value) == (123, 91)
    assert lib.ash_mcu_feedback(C.byref(reference._s), 2) == -1
    assert reference.risk_debt_ppm == 0
    reference._s.risk_debt_ppm = ctl.U64
    assert lib.ash_mcu_feedback(C.byref(reference._s), 1) == -1
    assert reference.risk_debt_ppm == ctl.U64
    assert reference.observe([127, -128]) == (False, 255)
    rows = (ctl._Option * 2)(ctl._Option(0, 0, 0, 0), ctl._Option(0, 1_000_001, 0, 0))
    nodes = (ctl._Node * 2)(ctl._Node(rows, 1, 0), ctl._Node(rows, 2, 0))
    choices = (C.c_uint8 * 2)(23, 35)
    assert lib.ash_schedule(nodes, 2, 0, 0, 0, choices) == -1
    assert list(choices) == [23, 35]
    queue = C.c_uint32(91)
    assert lib.ash_workload_next(ctl.U32, 1, 0, C.byref(queue)) == -1 and queue.value == 91
    return {"seed": seed, "passed": True, "counts": counts, "accepted": accepted_count,
            "escalated": rejected_count, "matched_output_sha256": digest.hexdigest()}


def reference_slice(values, before, after):
    """Independent bitstring concatenation, independent of firmware byte packing."""
    bits = "".join(f"{x & 255:08b}"[before:after] for x in values)
    bits += "0" * (-len(bits) % 8)
    return bytes(int(bits[i:i+8], 2) for i in range(0, len(bits), 8))


def progressive_parity():
    from experiments import index
    seed = 84513
    rng = random.Random(seed)
    digest = sha256()
    counts = {}

    def same(name, native, expected):
        if native != expected:
            raise AssertionError((name, native, expected))
        counts[name] = counts.get(name, 0) + 1
        digest.update(f"{name} {expected!r}\n".encode())

    for depth in range(4):
        for margin in range(256):
            if depth < 3:
                same("projected_margin", ctl.project_margin(depth, margin),
                     index.project_margin(depth, margin))
            for service, late in ((0,0), (1,1), (36,0), (182,23), (1537,249), (ctl.U32,ctl.U32)):
                if depth:
                    args = depth, margin, service, late
                    same("heavy_forecast", ctl.heavy_forecast(*args), index.heavy_forecast(*args))
                for eligible, predicted_reject in ((False,True),(True,False),(True,True)):
                    args = depth, margin, eligible, service, late, predicted_reject
                    same("forecast", ctl.forecast(*args), index.forecast(*args))

    debt = 0
    for i in range(5000):
        alpha = rng.choice(index.ALPHA)
        error = rng.randrange(10) == 0
        same("risk", ctl.update_risk(debt, error, alpha), index.update_risk(debt, error, alpha))
        debt = index.update_risk(debt, error, alpha)
        args = (rng.randrange(256), rng.choice(index.FLOOR), index.GAIN_Q, debt)
        same("gate", ctl.gate_eligible(*args), index.gate_eligible(*args))
        prices = [rng.choice((0, ctl.U32, rng.randrange(2000))) for _ in range(3)]
        args = [prices[0], rng.randrange(1001), rng.randrange(1001),
                prices[1], rng.randint(0, ctl.MAX_COST), prices[2], rng.randint(0, ctl.MAX_COST)]
        d = index.gain(*args)
        same("gain", ctl.gain(*args), d)
        a, q = rng.randrange(ctl.U32+1), rng.randrange(ctl.U32+1)
        same("admission", ctl.activate(d, a, q), d > q*a)
    for n in (0, 1, 8, 32, 128, 512):
        for j in range(120):
            q = rng.choice((0, 3, 321, ctl.U32))
            arms = []
            for i in range(n):
                a = rng.choice((1, 3, 16, ctl.U32))
                d = rng.choice((2**63-1, -2**63, -1, 0, 3*a + j%3 - 1, 7))
                arms.append((d, a, rng.randrange(4), rng.choice((1, 2, i))))
            same("radio_grant", ctl.best_arm(arms, q), index.best_arm(arms, q))
    for n in (0, 1, 8, 32, 128, 512):
        for episode in range(20):
            offers, arms = [], []
            q, h, v = [rng.choice((0, rng.randrange(640), ctl.U32)) for _ in range(3)]
            for i in range(n):
                stop, prefix, heavy = [rng.randrange(1001) for _ in range(3)]
                fast_ms, heavy_ms, energy = [rng.randint(0, ctl.MAX_COST) for _ in range(3)]
                z, air, ready, feasible = rng.randrange(4000), rng.randint(1, 65535), i // 3, i % 2
                row = (stop, prefix, heavy, fast_ms, heavy_ms, energy, z, air, ready, i, feasible)
                offers.append(row)
                baseline = max(0, index.gain(v, stop, heavy, h, heavy_ms, 0, 0)) if feasible else 0
                d = index.gain(v, stop, prefix, h, fast_ms, z, energy) - baseline
                arms.append((d, air, ready, i))
            same("price_and_schedule", ctl.schedule(offers, q, h, v), index.best_arm(arms, q))
    for args, value in [(([(11, 1, 0, 0), (110, 10, 1, 1)], 1), 1),
                        (([(10, 5, 0, 0)], 2), -1),
                        (([(9, 2, 17, 9), (7, 1, 17, 5)], 2), 1),
                        (([(9, 2, 15, 7), (9, 2, 15, 7)], 0), 0)]:
        same("boundary", ctl.best_arm(*args), value)
        same("boundary", index.best_arm(*args), value)
    for n in (0, 1, 3, 4, 5, 31, 255, 256, 257, 4096, 6144, 8192):
        features = [rng.randrange(-128, 128) for _ in range(n)]
        for before, after in ((0, 2), (2, 4), (4, 8)):
            expected = reference_slice(features, before, after)
            same("incremental_wire", ctl.pack_slice(features, before, after), expected)
            blocks = [ctl.pack_slice(features[i:i+256], before, after) for i in range(0,n,256)]
            same("streamed_wire", b"".join(blocks), expected)
    lib = ctl._progressive()
    untouched = C.c_size_t(77)
    arms = (ctl._Arm * 2)(ctl._Arm(20, 1, 0, 1), ctl._Arm(20, 0, 0, 2))
    assert lib.pw_best_arm(arms, 2, 1, C.byref(untouched)) == -1 and untouched.value == 77
    storage = (C.c_uint8 * 1)(123)
    features = (C.c_int8 * 5)(1,2,3,4,5)
    assert lib.pw_pack_slice(features, 5, 2, 4, storage, 1, C.byref(untouched)) == -1
    assert (storage[0], untouched.value) == (123, 77)
    return {"passed": True, "seed": seed, "counts": counts,
            "matched_output_sha256": digest.hexdigest()}


if __name__ == "__main__":
    print(json.dumps({"progressive": progressive_parity(), "shared_abi": parity()}, indent=2))
