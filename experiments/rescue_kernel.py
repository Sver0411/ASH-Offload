"""Integer decision kernels shared with the freestanding rescue controller."""
from struct import Struct

WIRE = Struct(">IIII")
SCALE = 1000


def epoch_wire(radio, gpu, delay, epoch):
    return WIRE.pack(radio, gpu, delay, epoch)


def epoch_read(message, current):
    words = WIRE.unpack(message)
    return words if words[3] == current else None


def spend(credit, size):
    return credit - size if 0 < size <= credit else -1


def escrow(balance, alpha, action):
    if action == 0:  # reserve the worst-case excess error
        return balance - (SCALE - alpha) if balance >= SCALE - alpha else -1
    if action == 1:  # cancel without a public result
        return balance + SCALE - alpha
    return balance + (SCALE if action == 2 else 0)  # correct or wrong audit


def value(gain, energy, airtime, service, radio, gpu, debt):
    return gain * 1000 - energy * (16 + min(debt // 250, 55)) // 2 - (
        airtime * (30 + min(radio, 100)) + service * (250 + min(gpu, 200))) // 1000


def batch_time(service, count):
    return service + (count - 1) * ((service + 3) // 4)


def dispatch(now, jobs, incoming, batching):
    """Sorted (deadline, model, singleton_us) jobs. Return mask or zero to hold.

    Use EDF for the launch head. Other members can join only if the new
    completion preserves the singleton feasibility of every other ready job.
    """
    if not jobs:
        return 0
    due, model, service = jobs[0]
    if now + service > due:
        return -1
    if not batching:
        return 1

    def protects(mask, time):
        clock = time
        for i, (deadline, _, solo) in enumerate(jobs):
            if mask >> i & 1:
                continue
            if clock + solo > deadline and base[i]:
                return False
            clock += solo
        return True

    clock, base = now, []
    for deadline, _, solo in jobs:
        clock += solo
        base.append(clock <= deadline)
    mask, count = 1, 1
    for i, (deadline, key, solo) in enumerate(jobs[1:], 1):
        if key == model and solo == service and count < 4:
            done = now + batch_time(service, count + 1)
            proposed = mask | (1 << i)
            if done <= min(due, deadline) and protects(proposed, done):
                count += 1
                mask = proposed
    if count == 1 and incoming is not None:
        ready, deadline, key = incoming
        held_done = ready + batch_time(service, 2)
        if (key == model and 0 < ready-now <= 8000 and held_done <= min(due, deadline)
                and held_done < now + 2*service and protects(1, held_done)):
            return 0
    return mask
