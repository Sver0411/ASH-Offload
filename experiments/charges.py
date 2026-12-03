"""Common synthetic transport and device-energy accounting."""
from .profiles import CODECS, LOCAL_UJ

DEPTHS = (0, *CODECS)
HEADER = 32
REQUEST = GRANT = RECEIPT = 8
HANDSHAKE = REQUEST + GRANT + RECEIPT
BEACON = 16
BEACON_WIRE = BEACON + HEADER
MIN_SLICE = 1024 + HEADER + HANDSHAKE
CONTROL_RX_UJ = 18
LABEL_BACKHAUL_BYTES = 16
TX_SETUP = 400


def activation_bytes(elements, before, after):
    return (elements * (DEPTHS[after] - DEPTHS[before]) + 7) // 8


def transmission_energy(size, faded):
    return (size * (4488 if faded else 1122) + 999) // 1000


def slice_charge(elements, before, after, faded):
    if before == after:
        return 0, 0
    size = activation_bytes(elements, before, after) + HEADER + HANDSHAKE
    return size, 300 + (3 - after) * 90 + transmission_energy(size, faded)


def packet_energy(delivered, size, planned, faded):
    """Fixed setup/packing plus modeled active energy for service consumed."""
    return planned - transmission_energy(size, faded) + transmission_energy(delivered, faded)


def one_shot(elements, codec, faded):
    size, energy = slice_charge(elements, 0, codec + 1, faded)
    return size, LOCAL_UJ + energy
