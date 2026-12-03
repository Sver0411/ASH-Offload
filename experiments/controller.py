"""Copied ASH comparator kernel for its eight fixed baselines.

Prices, forecasts and reservations are integer work/energy units chosen by the
caller. The caller supplies feasible actions and delivers delayed adjudications
only to the gate that accepted a prediction.
"""
from operator import index

PPM = 1_000_000
U32 = (1 << 32) - 1
U64 = (1 << 64) - 1
MAX_COST = 1_000_000
MAX_OPTIONS = 8


def _integer(value, lo, hi):
    value = index(value)
    if not lo <= value <= hi:
        raise ValueError(f"integer {value} outside [{lo}, {hi}]")
    return value


def _u32(value):
    return _integer(value, 0, U32)


def _i8(values):
    return [_integer(x, -128, 127) for x in values]


def _menu(options):
    rows = []
    for penalty, radio, gpu, energy in options:
        rows.append((_integer(penalty, -MAX_COST, MAX_COST),
                     _integer(radio, 0, MAX_COST), _integer(gpu, 0, MAX_COST),
                     _integer(energy, 0, MAX_COST)))
    if not 1 <= len(rows) <= MAX_OPTIONS:
        raise ValueError("expected one to eight feasible actions")
    return rows


def _affine_inputs(features, weights, bias, shift):
    features = _i8(features)
    weights = [_i8(row) for row in weights]
    bias = [_integer(b, -(1 << 31), (1 << 31) - 1) for b in bias]
    if (not 1 <= len(features) <= 65535 or not 2 <= len(bias) <= 256
            or len(weights) != len(bias) or any(len(w) != len(features) for w in weights)):
        raise ValueError("invalid affine-head dimensions")
    return features, weights, bias, _integer(shift, 0, 31)


class McuGate:
    def __init__(self, risk_ppm=100000, rate_q=32, floor_q=0, energy_budget=20):
        self.risk_ppm = _integer(risk_ppm, 0, PPM)
        self.rate_q = _integer(rate_q, 1, 255)
        self.floor_q = _integer(floor_q, 0, 255)
        self.energy_budget = _u32(energy_budget)
        self.risk_debt_ppm = 0
        self.debt = 0

    def observe(self, logits):
        logits = _i8(logits)
        if not 2 <= len(logits) <= 256:
            raise ValueError("expected two to 256 signed INT8 logits")
        first, second = sorted(logits, reverse=True)[:2]
        margin = first - second
        return (margin >= self.floor_q and margin * PPM >= self.rate_q * self.risk_debt_ppm,
                margin)

    def feedback(self, error):
        error = _integer(error, 0, 1)
        self.risk_debt_ppm = _integer(max(0, self.risk_debt_ppm + PPM * error - self.risk_ppm),
                                      0, U64)

    def charge(self, energy):
        self.debt = _u32(max(0, self.debt + _u32(energy) - self.energy_budget))

    def select_compression(self, options, radio_q, v, gpu_q=0):
        return Gateway.choose(options, radio_q, gpu_q, self.debt, v)

    @staticmethod
    def compress(features, mode):
        if mode not in (2, 4, 8):
            raise ValueError("mode must be 2, 4 or 8")
        features = _i8(features)
        per_byte = 8 // mode
        output = bytearray((len(features) + per_byte - 1) // per_byte)
        for k, value in enumerate(features):
            symbol = (value & 255) >> (8 - mode)
            output[k // per_byte] |= symbol << (8 - mode * (1 + k % per_byte))
        return bytes(output)

    @staticmethod
    def affine(features, weights, bias, shift):
        features, weights, bias, shift = _affine_inputs(features, weights, bias, shift)
        logits = []
        for row, intercept in zip(weights, bias):
            acc = intercept + sum(f * w for f, w in zip(features, row))
            value = abs(acc) >> shift
            logits.append(min(127, max(-128, -value if acc < 0 else value)))
        return tuple(logits)


class Gateway:
    @staticmethod
    def choose(options, radio_q, gpu_q, energy_debt, v):
        options = _menu(options)
        prices = [_u32(x) for x in (v, radio_q, gpu_q, energy_debt)]
        return min(range(len(options)), key=lambda k: sum(x * p for x, p in zip(options[k], prices)))

    @classmethod
    def schedule(cls, rows, radio_q, gpu_q, energy_debts, v):
        return [cls.choose(row, radio_q, gpu_q, z, v)
                for row, z in zip(rows, energy_debts, strict=True)]

    @staticmethod
    def advance(q, arrivals, capacity):
        return _u32(max(0, _u32(q) - _u32(capacity)) + _u32(arrivals))


