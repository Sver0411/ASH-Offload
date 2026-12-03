"""Integer evaluation controller and ctypes adapter to the same deployment ABI.

Prices, forecasts and reservations are integer work/energy units chosen by the
caller. The caller supplies feasible actions and delivers delayed adjudications
only to the gate that accepted a prediction.
"""
import ctypes as C
from functools import lru_cache
from pathlib import Path

from .controller import (Gateway, McuGate, MAX_COST, MAX_OPTIONS, PPM, U32, U64,
                         _affine_inputs, _i8, _integer, _menu, _u32)


class _State(C.Structure):
    _fields_ = [("risk_debt_ppm", C.c_uint64), ("debt", C.c_uint32),
                ("energy_budget", C.c_uint32), ("risk_ppm", C.c_uint32),
                ("rate_q", C.c_uint16), ("floor_q", C.c_uint8)]


class _Option(C.Structure):
    _fields_ = [("penalty", C.c_int32), ("radio", C.c_uint32),
                ("gpu", C.c_uint32), ("energy", C.c_uint32)]


class _Node(C.Structure):
    _fields_ = [("options", C.POINTER(_Option)), ("count", C.c_uint32), ("energy_debt", C.c_uint32)]


@lru_cache(maxsize=1)
def _lib():
    path = Path(__file__).resolve().parents[1] / "native/build/libash.so"
    if not path.exists():
        raise FileNotFoundError(f"Build {path} with make -C native")
    lib = C.CDLL(str(path))
    ps, po, pn = C.POINTER(_State), C.POINTER(_Option), C.POINTER(_Node)
    i8, u8, u16, u32, size = C.c_int8, C.c_uint8, C.c_uint16, C.c_uint32, C.c_size_t
    pu8, pi8 = C.POINTER(u8), C.POINTER(i8)
    signatures = {
        "ash_mcu_init": [ps, u32, u16, u8, u32],
        "ash_mcu_gate": [ps, pi8, size, pu8],
        "ash_mcu_feedback": [ps, u8], "ash_mcu_charge": [ps, u32],
        "ash_select_compression": [ps, po, size, u32, u32, u32],
        "ash_pack_i8": [pi8, size, u8, pu8, size, C.POINTER(size)],
        "ash_affine_i8": [pi8, size, pi8, C.POINTER(C.c_int32), size, u8, pi8],
        "ash_schedule": [pn, size, u32, u32, u32, pu8],
        "ash_workload_next": [u32, u32, u32, C.POINTER(u32)],
    }
    for name, args in signatures.items():
        func = getattr(lib, name)
        func.argtypes = args
        func.restype = C.c_int
    return lib


def _success(ret):
    if ret < 0:
        raise ValueError("native controller rejected arguments or state overflow")
    return ret


def _native_menu(rows):
    return (_Option * len(rows))(*(_Option(*row) for row in rows))


class NativeMcuGate:
    def __init__(self, risk_ppm=100000, rate_q=32, floor_q=0, energy_budget=20):
        self._s = _State()
        _success(_lib().ash_mcu_init(C.byref(self._s), _integer(risk_ppm, 0, PPM),
                                     _integer(rate_q, 1, 255), _integer(floor_q, 0, 255),
                                     _u32(energy_budget)))

    def __getattr__(self, name):
        if name in ("debt", "risk_debt_ppm", "risk_ppm", "rate_q", "floor_q", "energy_budget"):
            return getattr(self._s, name)
        raise AttributeError(name)

    def observe(self, logits):
        values = _i8(logits)
        array = (C.c_int8 * len(values))(*values)
        confidence = C.c_uint8()
        accepted = _success(_lib().ash_mcu_gate(C.byref(self._s), array, len(array),
                                                C.byref(confidence)))
        return bool(accepted), confidence.value

    def feedback(self, error):
        _success(_lib().ash_mcu_feedback(C.byref(self._s), _integer(error, 0, 1)))

    def charge(self, energy):
        _success(_lib().ash_mcu_charge(C.byref(self._s), _u32(energy)))

    def select_compression(self, options, radio_q, v, gpu_q=0):
        menu = _native_menu(_menu(options))
        return _success(_lib().ash_select_compression(C.byref(self._s), menu, len(menu),
                                                      _u32(radio_q), _u32(gpu_q), _u32(v)))

    @staticmethod
    def compress(features, mode):
        if mode not in (2, 4, 8):
            raise ValueError("mode must be 2, 4 or 8")
        values = _i8(features)
        array = (C.c_int8 * len(values))(*values)
        payload = (C.c_uint8 * ((len(values) * mode + 7) // 8))()
        written = C.c_size_t()
        _success(_lib().ash_pack_i8(array, len(array), mode, payload, len(payload), C.byref(written)))
        return bytes(payload[:written.value])

    @staticmethod
    def affine(features, weights, bias, shift):
        features, weights, bias, shift = _affine_inputs(features, weights, bias, shift)
        flat = [w for row in weights for w in row]
        logits = (C.c_int8 * len(bias))()
        _success(_lib().ash_affine_i8((C.c_int8 * len(features))(*features), len(features),
                                      (C.c_int8 * len(flat))(*flat), (C.c_int32 * len(bias))(*bias),
                                      len(bias), shift, logits))
        return tuple(logits)


class NativeGateway:
    @staticmethod
    def schedule(rows, radio_q, gpu_q, energy_debts, v):
        menus = [_native_menu(_menu(row)) for row in rows]
        nodes = (_Node * len(menus))(*(_Node(m, len(m), _u32(z))
                                       for m, z in zip(menus, energy_debts, strict=True)))
        choices = (C.c_uint8 * len(nodes))()
        _success(_lib().ash_schedule(nodes, len(nodes), _u32(radio_q), _u32(gpu_q), _u32(v), choices))
        return list(choices)

    @classmethod
    def choose(cls, options, radio_q, gpu_q, energy_debt, v):
        return cls.schedule([options], radio_q, gpu_q, [energy_debt], v)[0]

    @staticmethod
    def advance(q, arrivals, capacity):
        value = C.c_uint32()
        _success(_lib().ash_workload_next(_u32(q), _u32(arrivals), _u32(capacity), C.byref(value)))
        return value.value

class _Arm(C.Structure):
    _fields_ = [("gain", C.c_int64), ("airtime", C.c_uint32), ("ready_order", C.c_uint64),
                ("arm_id", C.c_uint64)]


class _Offer(C.Structure):
    _fields_ = [(name, C.c_uint32) for name in ("p_stop", "p_slice", "p_heavy", "fast_ms",
                                                "heavy_ms", "energy", "debt", "airtime")]
    _fields_ += [("ready_order", C.c_uint64), ("arm_id", C.c_uint64),
                 ("heavy_feasible", C.c_uint8)]


@lru_cache(maxsize=1)
def _progressive():
    lib = _lib()
    u8, u16, u32, u64, i64, size = (C.c_uint8, C.c_uint16, C.c_uint32,
                                        C.c_uint64, C.c_int64, C.c_size_t)
    signatures = {
        "pw_gain": [u32, u32, u32, u32, u32, u32, u32, C.POINTER(i64)],
        "pw_project_margin": [u8, u8], "pw_heavy_forecast": [u8, u8, u32, u32],
        "pw_forecast": [u8, u8, u8, u32, u32, u8, C.POINTER(u16), C.POINTER(u16)],
        "pw_eligible": [u8, u8, u16, u64], "pw_activate": [i64, u32, u32],
        "pw_pack_slice": [C.POINTER(C.c_int8), size, u8, u8, C.POINTER(u8),
                          size, C.POINTER(size)],
        "pw_best_arm": [C.POINTER(_Arm), size, u32, C.POINTER(size)],
        "pw_schedule": [C.POINTER(_Offer), size, u32, u32, u32, C.POINTER(size)],
    }
    for name, args in signatures.items():
        function = getattr(lib, name)
        function.argtypes = args
        function.restype = C.c_int
    return lib


def gate_eligible(margin, floor, gain, debt_ppm):
    return bool(_success(_progressive().pw_eligible(_integer(margin, 0, 255),
                _integer(floor, 0, 255), _integer(gain, 1, 255), _integer(debt_ppm, 0, U64))))


def update_risk(debt, wrong, alpha_ppm):
    state = _State(risk_debt_ppm=_integer(debt, 0, U64), risk_ppm=_integer(alpha_ppm, 0, PPM))
    _success(_lib().ash_mcu_feedback(C.byref(state), _integer(wrong, 0, 1)))
    return state.risk_debt_ppm


def gain(v, p_stop, p_next, h, g, z, e):
    output = C.c_int64()
    _success(_progressive().pw_gain(_u32(v), _integer(p_stop, 0, 1000),
             _integer(p_next, 0, 1000), _u32(h), _integer(g, 0, MAX_COST),
             _u32(z), _integer(e, 0, MAX_COST), C.byref(output)))
    return output.value


def activate(d, a, q):
    return bool(_progressive().pw_activate(_integer(d, -(1 << 63), (1 << 63) - 1),
                                           _u32(a), _u32(q)))


def best_arm(arms, q):
    array = (_Arm * len(arms))(*(_Arm(_integer(d, -(1 << 63), (1 << 63) - 1),
                _integer(a, 1, U32), _integer(ready, 0, U64), _integer(arm_id, 0, U64))
                for d, a, ready, arm_id in arms))
    winner = C.c_size_t()
    _success(_progressive().pw_best_arm(array, len(array), _u32(q), C.byref(winner)))
    return -1 if winner.value == C.c_size_t(-1).value else winner.value


def pack_slice(features, before, after):
    values = _i8(features)
    if (before, after) not in ((0, 2), (2, 4), (4, 8)):
        raise ValueError("expected a 2, 2, or 4 bit increment")
    array = (C.c_int8 * len(values))(*values)
    output = (C.c_uint8 * ((len(values) * (after - before) + 7) // 8))()
    written = C.c_size_t()
    _success(_progressive().pw_pack_slice(array, len(array), before, after, output,
                                          len(output), C.byref(written)))
    return bytes(output[:written.value])


def schedule(offers, q, h, v):
    """Batch raw offer quotes for one gateway grant. See native/progressive.h."""
    rows = []
    for stop, prefix, heavy, fast_ms, heavy_ms, energy, z, air, ready, fid, feasible in offers:
        rows.append(_Offer(_integer(stop, 0, 1000), _integer(prefix, 0, 1000),
                           _integer(heavy, 0, 1000), _integer(fast_ms, 0, MAX_COST),
                           _integer(heavy_ms, 0, MAX_COST), _integer(energy, 0, MAX_COST),
                           _u32(z), _integer(air, 1, U32), _integer(ready, 0, U64),
                           _integer(fid, 0, U64), _integer(feasible, 0, 1)))
    array = (_Offer * len(rows))(*rows)
    winner = C.c_size_t()
    _success(_progressive().pw_schedule(array, len(rows), _u32(q), _u32(h), _u32(v),
                                        C.byref(winner)))
    return -1 if winner.value == C.c_size_t(-1).value else winner.value


def project_margin(depth, margin):
    return _success(_progressive().pw_project_margin(_integer(depth, 0, 2), _integer(margin, 0, 255)))


def forecast(depth, margin, eligible, service_ms, late_ms, likely_rejection=False):
    stop, nxt = C.c_uint16(), C.c_uint16()
    _success(_progressive().pw_forecast(_integer(depth, 0, 3), _integer(margin, 0, 255),
             _integer(eligible, 0, 1), _u32(service_ms), _u32(late_ms),
             _integer(likely_rejection, 0, 1), C.byref(stop), C.byref(nxt)))
    return stop.value, nxt.value


def heavy_forecast(depth, margin, service_ms, late_ms):
    return _success(_progressive().pw_heavy_forecast(_integer(depth, 1, 3), _integer(margin, 0, 255),
                                                     _u32(service_ms), _u32(late_ms)))
