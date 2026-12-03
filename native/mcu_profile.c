#include "mcu_profile.h"

ash_profile_arena ash_profile;
_Static_assert(sizeof(ash_profile) < 4096u, "MCU profile must fit the RAM budget");

int pw_profile_process(const int8_t *weights, const int32_t *bias, uint8_t before,
                       uint32_t p_stop, uint32_t p_next, uint32_t radio_price,
                       uint32_t gpu_price, size_t *payload_size)
{
    if (!payload_size || p_stop > 1000u ||
        (before != 0u && before != 2u && before != 4u)) return -1;
    if (ash_affine_i8(ash_profile.features, ASH_PROFILE_CHUNK, weights, bias,
                      ASH_PROFILE_CLASSES, 6, ash_profile.logits)) return -1;
    uint8_t confidence;
    const int allowed = ash_mcu_gate(&ash_profile.gate, ash_profile.logits,
                                     ASH_PROFILE_CLASSES, &confidence);
    if (allowed < 0) return -1;
    const uint8_t after = before == 0u ? 2u : (uint8_t)(before * 2u);
    int64_t gain;
    /* Per-round service quotes for this timed 256-feature profile. */
    if (pw_gain(480, allowed ? p_stop : 1000u, p_next, gpu_price, 36,
                ash_profile.gate.debt, before == 4u ? 7u : 5u, &gain)) return -1;
    if (!pw_activate(gain, 1u, radio_price)) {
        *payload_size = 0;
        return allowed ? 1 : 2;
    }
    return pw_pack_slice(ash_profile.features, ASH_PROFILE_CHUNK, before, after,
                         ash_profile.payload, sizeof ash_profile.payload, payload_size);
}
