#ifndef PROGRESSIVE_H
#define PROGRESSIVE_H

#include "tier0_mcu.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Firmware API. Prices and penalties are supplied at the decision epoch.
 * A penalty is per mille. GPU and energy increments are at most ASH_MAX_COST.
 * All result pointers are left unchanged on invalid input. */
int pw_gain(uint32_t v, uint32_t p_stop, uint32_t p_next, uint32_t h,
            uint32_t g, uint32_t z, uint32_t e, int64_t *gain);
int pw_eligible(uint8_t margin, uint8_t floor_q, uint16_t gain_q,
                uint64_t debt_ppm);
int pw_activate(int64_t gain, uint32_t airtime, uint32_t radio_price);

/* depth 0 denotes the MCU; depths 1, 2, 3 denote 2, 4, 8 received bits.
 * Return the causal projected fast margin (depth 0..2), or the bounded
 * per-mille rollout and retirement penalties. Late/service times in ms. */
int pw_project_margin(uint8_t depth, uint8_t margin);
int pw_forecast(uint8_t depth, uint8_t margin, uint8_t eligible,
                uint32_t service_ms, uint32_t late_ms, uint8_t likely_reject,
                uint16_t *p_stop, uint16_t *p_next);
int pw_heavy_forecast(uint8_t depth, uint8_t margin, uint32_t service_ms, uint32_t late_ms);

/* Incremental high-bit layers 0->2, 2->4, 4->8. Nonterminal chunks should
 * contain a multiple of four symbols. Tail padding is zero on the wire. */
int pw_pack_slice(const int8_t *features, size_t count, uint8_t before,
                  uint8_t after, uint8_t *output, size_t capacity, size_t *written);

typedef struct {
    int64_t gain;
    uint32_t airtime;
    uint64_t ready_order;
    uint64_t arm_id;
} pw_arm;

/* Return the input position of one radio grant in *winner, or SIZE_MAX to idle.
 * A zero airtime arm is invalid here: CPU/GPU-only continuation is admitted
 * on pw_activate(gain, 0, radio_price) before accessing the radio scheduler. */
int pw_best_arm(const pw_arm *arms, size_t count, uint32_t radio_price, size_t *winner);

typedef struct {
    uint32_t p_stop, p_slice, p_heavy;
    uint32_t fast_ms, heavy_ms, energy, energy_debt, airtime;
    uint64_t ready_order, arm_id;
    uint8_t heavy_feasible;
} pw_offer;

/* Price one pending slice per head relative to its best currently feasible
 * no-radio exit/heavy fallback, then return one grant. All penalties are
 * per mille; caller supplies calibration, service and forecast costs. */
int pw_schedule(const pw_offer *offers, size_t count, uint32_t radio_price,
                uint32_t gpu_price, uint32_t v, size_t *winner);

#ifdef __cplusplus
}
#endif
#endif
