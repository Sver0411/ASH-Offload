"""Typed Python calls into the C11 MCU and C++17 dispatcher."""
import ctypes as C
from pathlib import Path

LIB = C.CDLL(str(Path(__file__).resolve().parents[1] / "native/build/libash.so"))
U32 = C.c_uint32
I32 = C.c_int32
U8 = C.c_uint8
U64 = C.c_uint64
WIRE = U8 * 16
WORDS = U32 * 4


class Ready(C.Structure):
    _fields_ = [("deadline", U64), ("model", U32), ("service", U32)]


class Incoming(C.Structure):
    _fields_ = [("arrival", U64), ("deadline", U64), ("model", U32)]


class Mcu(C.Structure):
    _fields_ = [("epoch", WORDS), ("frame_id", U32), ("deadline", U32), ("credit", U32),
                ("balance", I32 * 4), ("pending", U8 * 4), ("wire", WIRE),
                ("draft", U8), ("prefix", U8), ("depth", U8), ("active", U8)]


def bind(name, result, *types):
    fn = getattr(LIB, "ash_"+name)
    fn.restype, fn.argtypes = result, types
    return fn


pack = bind("epoch_pack", None, C.POINTER(U32), C.POINTER(U8))
read = bind("epoch_read", C.c_int, C.POINTER(U8), U32, C.POINTER(U32))
apply = bind("epoch_apply", C.c_int, C.POINTER(Mcu), C.POINTER(U8), U32, U32)
dual_choose = bind("dual_choose", U32, *([U32]*11))
spend = bind("spend", I32, U32, U32)
escrow = bind("escrow", I32, I32, U32, U32)
value = bind("rescue_value", I32, I32, U32, U32, U32, U32, U32, U32)
batch_time = bind("batch_time", U32, U32, U32)
ticket = bind("ticket", C.c_int, U32, U32, U32, U32, U32)
choose = bind("dispatch", I32, U64, C.POINTER(Ready), C.c_size_t, C.POINTER(Incoming), C.c_int)


def epoch_wire(*words):
    out = WIRE()
    pack(WORDS(*words), out)
    return bytes(out)


def epoch_read(message, current):
    out = WORDS()
    return tuple(out) if read(WIRE.from_buffer_copy(message), current, out) else None


def dispatch(now, jobs, incoming, batching):
    data = (Ready * len(jobs))(*(Ready(*job) for job in jobs))
    return choose(now, data, len(jobs), C.byref(Incoming(*incoming)) if incoming else None, batching)
