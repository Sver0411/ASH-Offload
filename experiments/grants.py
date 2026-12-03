"""Host reference for epoch-scoped grants on one shared link."""
from .charges import BEACON_WIRE, MIN_SLICE
from .rescue_kernel import spend

NODE_CAP = 12_288


def ticket(node, devices, epoch, capacity, live_capacity):
    if not (0 <= node < devices <= 512 and capacity == live_capacity > BEACON_WIRE):
        return False
    count = min(devices, max(1, (capacity - BEACON_WIRE) // MIN_SLICE))
    return (node - epoch % devices) % devices < count


class Grants:
    def __init__(self, devices, epoch, capacity, broadcast, spend_credit=spend):
        self.devices = devices
        self.epoch = epoch
        self.capacity = capacity
        self.remaining = max(0, capacity - BEACON_WIRE) if broadcast else 0
        self.used = set()
        self.spend_credit = spend_credit

    def credit(self, node, capacity):
        if node in self.used or not ticket(node, self.devices, self.epoch, self.capacity, capacity):
            return 0
        return min(self.remaining, NODE_CAP)

    def consume(self, node, epoch, size, capacity):
        if epoch != self.epoch or self.spend_credit(self.credit(node, capacity), size) < 0:
            return False
        self.remaining -= size
        self.used.add(node)
        return True
