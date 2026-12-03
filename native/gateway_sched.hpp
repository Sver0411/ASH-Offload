#ifndef ASH_GATEWAY_SCHED_HPP
#define ASH_GATEWAY_SCHED_HPP

#include <stddef.h>
#include <stdint.h>
#include "ash_action.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    const ash_option *options;
    uint32_t count;
    uint32_t energy_debt;
} ash_node;

/* Select one feasible action per node using the same pre-slot radio/GPU
 * reservation prices. First minimum wins. This is a work-admission decision;
 * radio and GPU servers enforce their own per-slot service limits. No heap or
 * mutable globals. Caller retains all input and output buffers. Returns zero
 * on success; on invalid input the output is unchanged. */
int ash_schedule(const ash_node *nodes, size_t count, uint32_t radio_price,
                 uint32_t gpu_price, uint32_t v, uint8_t *choices);

/* One service-then-admit update. Reject an unrepresentable next queue. */
int ash_workload_next(uint32_t current, uint32_t arrivals, uint32_t capacity,
                      uint32_t *next);

#ifdef __cplusplus
}
#endif
#endif
