"""Deadline-shielded, one-shot dual prices under the common charge schema."""
from .charges import TX_SETUP, one_shot
from .profiles import DEADLINE_US, LOCAL_UJ, RADIO_UNIT_BYTES, SLOT_US


def choose(q, elements, faded, capacity, credit, age, elapsed, radio, gpu, fast, heavy):
    best = (360*(18+(590*(255-q)+127)//255), 0) if q >= 162 else (2**63, 0)
    if not capacity or not credit or radio > 100:
        return 0
    difficulty = 255-q
    for codec, distortion in enumerate((85, 25, 0)):
        size, energy = one_shot(elements, codec, faded)
        if size > credit:
            continue
        quanta = (size+RADIO_UNIT_BYTES-1)//RADIO_UNIT_BYTES
        reject = 55+(500*difficulty+127)//255+distortion
        fast_error = 18+(120*difficulty+127)//255+distortion
        heavy_error = 12+(58*difficulty+127)//255+distortion//4
        fast_bad = (1000-reject)*fast_error//1000
        losses = (fast_bad+reject, fast_bad+reject*heavy_error//1000, heavy_error)
        expected = (fast, fast+reject*heavy//1000, heavy)
        airtime = ((size+RADIO_UNIT_BYTES*radio)*SLOT_US+capacity-1)//capacity
        for route, reserved in enumerate((fast, fast+heavy, heavy)):
            if age+TX_SETUP+airtime+max(0, 1000*gpu-elapsed)+1000*reserved > DEADLINE_US:
                continue
            cost = losses[route]+expected[route]//2+quanta//2+(energy-LOCAL_UJ)//180
            best = min(best, (360*cost+radio*quanta+gpu*reserved, 1+3*codec+route))
    return best[1]
