#ifndef ASH_MCU_PROFILE_H
#define ASH_MCU_PROFILE_H
#include "progressive.h"
#include "rescue.h"

#define ASH_PROFILE_CHUNK 256u
#define ASH_PROFILE_CLASSES 8u
typedef struct {
    ash_mcu gate;
    ash_rescue_state rescue;
    int8_t features[ASH_PROFILE_CHUNK];
    int8_t logits[ASH_PROFILE_CLASSES];
    uint8_t payload[ASH_PROFILE_CHUNK / 2u];
} ash_profile_arena;

#ifdef __cplusplus
extern "C" {
#endif
extern ash_profile_arena ash_profile;
/* Return 0 for a transmitted slice, 1 for certified retirement, 2 for
 * abstention. p_stop when certified and p_next are calibrated penalty quotes;
 * an uncertified exit uses abstention penalty 1000. */
int pw_profile_process(const int8_t *weights, const int32_t *bias, uint8_t before,
                       uint32_t p_stop, uint32_t p_next, uint32_t radio_price,
                       uint32_t gpu_price, size_t *payload_size);
#ifdef __cplusplus
}
#endif
#endif
