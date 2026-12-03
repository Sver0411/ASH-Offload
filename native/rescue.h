#ifndef ASH_RESCUE_H
#define ASH_RESCUE_H

#include <stddef.h>
#include <stdint.h>

#define ASH_EPOCH_BYTES 16u
#define ASH_READY_MAX 16u
#define ASH_BEACON_WIRE 48u
#define ASH_MIN_SLICE 1080u

typedef struct {
    uint64_t deadline;
    uint32_t model, service;
} ash_ready;

typedef struct {
    uint64_t arrival, deadline;
    uint32_t model;
} ash_incoming;

/* One live remote refinement per MCU. Workspace is embedded in the profile. */
typedef struct {
    uint32_t epoch[4];
    uint32_t frame_id, deadline, credit;
    int32_t balance[4];
    uint8_t pending[4];
    uint8_t wire[ASH_EPOCH_BYTES];
    uint8_t draft, prefix, depth, active;
} ash_rescue_state;

#ifdef __cplusplus
extern "C" {
#endif
void ash_epoch_pack(const uint32_t words[4], uint8_t wire[ASH_EPOCH_BYTES]);
int ash_epoch_read(const uint8_t wire[ASH_EPOCH_BYTES], uint32_t current, uint32_t out[4]);
int ash_epoch_apply(ash_rescue_state *state, const uint8_t wire[ASH_EPOCH_BYTES],
                    uint32_t current, uint32_t credit);
int ash_ticket(uint32_t node, uint32_t nodes, uint32_t epoch, uint32_t capacity, uint32_t live);
uint32_t ash_dual_choose(uint32_t q, uint32_t elements, uint32_t faded, uint32_t capacity,
                        uint32_t credit, uint32_t age, uint32_t elapsed, uint32_t radio,
                        uint32_t gpu, uint32_t fast, uint32_t heavy);
int32_t ash_spend(uint32_t credit, uint32_t size);
int32_t ash_escrow(int32_t balance, uint32_t alpha, uint32_t action);
int32_t ash_rescue_value(int32_t gain, uint32_t energy, uint32_t airtime, uint32_t service,
                         uint32_t radio, uint32_t gpu, uint32_t debt);
uint32_t ash_batch_time(uint32_t service, uint32_t count);
int32_t ash_dispatch(uint64_t now, const ash_ready *jobs, size_t count,
                     const ash_incoming *incoming, int batching);
#ifdef __cplusplus
}
#endif
#endif
