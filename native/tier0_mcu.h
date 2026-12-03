#ifndef ASH_TIER0_MCU_H
#define ASH_TIER0_MCU_H

#include <stddef.h>
#include <stdint.h>
#include "ash_action.h"

#ifdef __cplusplus
extern "C" {
#endif

#define ASH_PPM 1000000u

/* One instance per independent selective-risk stream and energy ledger.
 * The caller owns model weights, features, logits and all payload storage. */
typedef struct {
    uint64_t risk_debt_ppm;
    uint32_t debt;
    uint32_t energy_budget;
    uint32_t risk_ppm;
    uint16_t rate_q;
    uint8_t floor_q;
} ash_mcu;

int ash_mcu_init(ash_mcu *state, uint32_t risk_ppm, uint16_t rate_q,
                 uint8_t floor_q, uint32_t energy_budget);

/* Row-major affine head; signed division by 2^shift truncates toward zero,
 * followed by signed INT8 saturation. Weights and buffers must not overlap.
 * The implementation uses one accumulator independent of feature count. */
int ash_affine_i8(const int8_t *features, size_t width, const int8_t *weights,
                  const int32_t *bias, size_t classes, uint8_t shift, int8_t *logits);

/* Returns 1 to exit, 0 to escalate, -1 for invalid input. The nonconformity
 * score is 255 - (top logit - runner-up). On each resolved selective exit,
 * ash_mcu_feedback adjusts the margin threshold through the risk ledger. */
int ash_mcu_gate(const ash_mcu *state, const int8_t *logits, size_t classes,
                 uint8_t *confidence_q);
int ash_mcu_feedback(ash_mcu *state, uint8_t error);
int ash_mcu_charge(ash_mcu *state, uint32_t energy);

/* Return best index in a compression menu, or -1. Caller maps each entry
 * to its codec and predicted distortion, airtime, and energy costs.
 * A gateway may quote a downstream plan and GPU price per candidate. The
 * menu may also include a certified local prediction or an explicit decline. */
int ash_select_compression(const ash_mcu *state, const ash_option *options,
                           size_t count, uint32_t radio_price, uint32_t gpu_price, uint32_t v);

/* Retain the high bits of two's-complement features, MSB-first within a
 * byte; low pad bits are zero. At 8 bits the wire payload is raw INT8.
 * Return -1 on invalid arguments or capacity, before writing any bytes. */
int ash_pack_i8(const int8_t *features, size_t count, uint8_t bits,
                uint8_t *output, size_t capacity, size_t *written);

#ifdef __cplusplus
}
#endif
#endif
