#include "gateway_sched.hpp"
#include "progressive.h"
#include <limits>

extern "C" int ash_schedule(const ash_node *nodes, size_t count, uint32_t radio_price,
                            uint32_t gpu_price, uint32_t v, uint8_t *choices)
{
    if (count && (!nodes || !choices)) return -1;
    for (size_t i = 0; i < count; ++i) {
        const auto &node = nodes[i];
        if (!node.options || !node.count || node.count > ASH_MAX_OPTIONS) return -1;
        for (uint32_t k = 0; k < node.count; ++k)
            if (!ash_valid_option(&node.options[k])) return -1;
    }
    for (size_t i = 0; i < count; ++i) {
        const auto &node = nodes[i];
        int64_t lowest = std::numeric_limits<int64_t>::max();
        uint8_t best = 0;
        for (uint32_t k = 0; k < node.count; ++k) {
            const auto score = ash_score(&node.options[k], radio_price, gpu_price,
                                         node.energy_debt, v);
            if (score < lowest) {
                lowest = score;
                best = static_cast<uint8_t>(k);
            }
        }
        choices[i] = best;
    }
    return 0;
}

extern "C" int ash_workload_next(uint32_t current, uint32_t arrivals, uint32_t capacity,
                                 uint32_t *next)
{
    if (!next) return -1;
    const uint32_t residual = current > capacity ? current - capacity : 0;
    if (std::numeric_limits<uint32_t>::max() - residual < arrivals) return -1;
    *next = residual + arrivals;
    return 0;
}

namespace {
struct Selection {
    size_t winner = SIZE_MAX;
    uint64_t maximum = 0, ready_order = 0, arm_id = 0;

    void consider(const pw_arm &arm, size_t pos, uint32_t radio_price)
    {
        if (arm.gain <= 0) return;
        const uint64_t d = static_cast<uint64_t>(arm.gain);
        const uint64_t price = static_cast<uint64_t>(radio_price) * arm.airtime;
        if (d <= price) return;
        const uint64_t surplus = d - price;
        if (surplus > maximum ||
            (surplus == maximum &&
             (arm.ready_order < ready_order ||
              (arm.ready_order == ready_order && arm.arm_id < arm_id)))) {
            winner = pos;
            maximum = surplus;
            ready_order = arm.ready_order;
            arm_id = arm.arm_id;
        }
    }
};
}

extern "C" int pw_best_arm(const pw_arm *arms, size_t count, uint32_t radio_price,
                           size_t *winner)
{
    if (!winner || (count && !arms)) return -1;
    Selection selection;
    for (size_t i = 0; i < count; ++i) {
        if (!arms[i].airtime) return -1;
        selection.consider(arms[i], i, radio_price);
    }
    *winner = selection.winner;
    return 0;
}

extern "C" int pw_schedule(const pw_offer *offers, size_t count, uint32_t radio_price,
                           uint32_t gpu_price, uint32_t v, size_t *winner)
{
    if (!winner || (count && !offers)) return -1;
    Selection selection;
    for (size_t i = 0; i < count; ++i) {
        const pw_offer &row = offers[i];
        if (!row.airtime || row.heavy_feasible > 1u) return -1;
        int64_t d, heavy = 0;
        if (pw_gain(v, row.p_stop, row.p_slice, gpu_price, row.fast_ms,
                    row.energy_debt, row.energy, &d)) return -1;
        if (row.heavy_feasible &&
            pw_gain(v, row.p_stop, row.p_heavy, gpu_price, row.heavy_ms, 0, 0, &heavy)) return -1;
        // pw_gain bounds each term within +/- 9e15. Subtracting the positive
        // heavy benefit is representable, including maximum supported prices.
        const pw_arm arm = {d - (heavy > 0 ? heavy : 0), row.airtime, row.ready_order, row.arm_id};
        selection.consider(arm, i, radio_price);
    }
    *winner = selection.winner;
    return 0;
}
