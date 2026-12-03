"""Integer, causal one-opportunity rollout for progressive feature slices."""

V = 480
ALPHA = (100_000, 80_000)
FLOOR = (162, 176)
GAIN_Q = 80
ENERGY_ALLOWANCE = 110


def gate_eligible(margin, floor, gain_q, debt_ppm):
    return margin >= floor and gain_q * debt_ppm <= 1_000_000 * margin


def update_risk(debt, wrong, alpha_ppm):
    return max(0, debt + int(wrong) * 1_000_000 - alpha_ppm)


def gain(v, p_stop, p_next, h, g, z, e):
    return v * (p_stop - p_next) - h * g - z * e


def best_arm(arms, q):
    """Return the index of the largest strictly positive net gain, tie oldest/ID."""
    best, winner = (0, 0, 0), -1
    for i, (d, a, ready_order, arm_id) in enumerate(arms):
        surplus = d - q * a
        if surplus > 0:
            key = (surplus, -ready_order, -arm_id)
            if winner < 0 or key > best:
                best, winner = key, i
    return winner


def activate(d, air, radio_price):
    return d > radio_price * air


def project_margin(depth, margin):
    if depth == 0:
        return (3 * margin + 185) // 4
    return min(255, margin + (10, 4)[depth - 1])


def forecast(depth, margin, eligible, service_ms, late_ms, likely_rejection=False):
    """Per-mille structural costs. Current margin only, observed backlog for lateness."""
    deficit = 255 - margin
    stop = (18, 85, 25, 5)[depth] + (590 if depth == 0 else 320) * deficit // 255
    next_loss = (105, 35, 15, 12)[depth] + (55 if depth == 3 else 170) * deficit // 255
    service_cost = (65 * service_ms + 99) // 100
    return stop if eligible else 1000, min(1000, next_loss + service_cost + 4 * late_ms + 220 * likely_rejection)


def heavy_forecast(depth, margin, service_ms, late_ms):
    """Heavy prediction on the received prefix, priced in per-mille units."""
    error = (34, 18, 12)[depth-1] + 55*(255-margin)//255
    return min(1000, error + (65*service_ms+99)//100 + 4*late_ms)
