#include "tier0_mcu.h"

int ash_mcu_init(ash_mcu *state, uint32_t risk_ppm, uint16_t rate_q,
                 uint8_t floor_q, uint32_t energy_budget)
{
    if (!state || risk_ppm > ASH_PPM || !rate_q || rate_q > 255u) return -1;
    state->risk_debt_ppm = 0;
    state->debt = 0;
    state->energy_budget = energy_budget;
    state->risk_ppm = risk_ppm;
    state->rate_q = rate_q;
    state->floor_q = floor_q;
    return 0;
}

int ash_affine_i8(const int8_t *features, size_t width, const int8_t *weights,
                  const int32_t *bias, size_t classes, uint8_t shift, int8_t *logits)
{
    if (!features || !weights || !bias || !logits || !width || width > 65535u ||
        classes < 2u || classes > 256u || shift > 31u || width > SIZE_MAX / classes)
        return -1;

    for (size_t row = 0; row < classes; ++row) {
        int64_t sum = bias[row];
        for (size_t col = 0; col < width; ++col)
            sum += (int32_t)weights[row * width + col] * features[col];
        /* The bounded dot product cannot reach INT64_MIN. Shift a
         * nonnegative magnitude to keep truncation portable on C11. */
        sum = sum < 0 ? -((-sum) >> shift) : sum >> shift;
        if (sum > INT8_MAX) sum = INT8_MAX;
        if (sum < INT8_MIN) sum = INT8_MIN;
        logits[row] = (int8_t)sum;
    }
    return 0;
}

int ash_mcu_gate(const ash_mcu *state, const int8_t *logits, size_t classes,
                 uint8_t *confidence_q)
{
    if (!state || !state->rate_q || !logits || !confidence_q || classes < 2u || classes > 256u)
        return -1;
    int best = -129, runner = -129;
    for (size_t i = 0; i < classes; ++i) {
        const int z = logits[i];
        if (z >= best) {
            runner = best;
            best = z;
        } else if (z > runner) {
            runner = z;
        }
    }
    *confidence_q = (uint8_t)(best - runner);
    /* Division form preserves the threshold even for very large debt. */
    return *confidence_q >= state->floor_q &&
           state->risk_debt_ppm <= (uint32_t)*confidence_q * ASH_PPM / state->rate_q;
}

int ash_mcu_feedback(ash_mcu *state, uint8_t error)
{
    if (!state || error > 1u) return -1;
    if (error) {
        const uint32_t added = ASH_PPM - state->risk_ppm;
        if (state->risk_debt_ppm > UINT64_MAX - added) return -1;
        state->risk_debt_ppm += added;
    } else {
        state->risk_debt_ppm = state->risk_debt_ppm > state->risk_ppm ?
            state->risk_debt_ppm - state->risk_ppm : 0u;
    }
    return 0;
}

int ash_mcu_charge(ash_mcu *state, uint32_t energy)
{
    if (!state) return -1;
    const uint64_t total = (uint64_t)state->debt + energy;
    const uint64_t next = total > state->energy_budget ? total - state->energy_budget : 0u;
    if (next > UINT32_MAX) return -1;
    state->debt = (uint32_t)next;
    return 0;
}

int ash_select_compression(const ash_mcu *state, const ash_option *options,
                           size_t count, uint32_t radio_price, uint32_t gpu_price, uint32_t v)
{
    if (!state || !options || !count || count > ASH_MAX_OPTIONS) return -1;
    int best = 0;
    int64_t lowest = INT64_MAX;
    for (size_t k = 0; k < count; ++k) {
        if (!ash_valid_option(&options[k])) return -1;
        const int64_t score = ash_score(&options[k], radio_price, gpu_price, state->debt, v);
        if (score < lowest) {
            lowest = score;
            best = (int)k;
        }
    }
    return best;
}

int ash_pack_i8(const int8_t *features, size_t count, uint8_t bits,
                uint8_t *output, size_t capacity, size_t *written)
{
    if (!written || (bits != 8u && bits != 4u && bits != 2u) ||
        (count && (!features || !output))) return -1;
    const size_t per_byte = 8u / bits;
    const size_t required = count / per_byte + (count % per_byte != 0);
    if (capacity < required) return -1;
    for (size_t j = 0; j < required; ++j) {
        unsigned byte = 0;
        const size_t base = j * per_byte;
        const size_t valid = count - base < per_byte ? count - base : per_byte;
        for (size_t k = 0; k < valid; ++k) {
            const unsigned quantized = (uint8_t)features[base + k] >> (8u - bits);
            byte |= quantized << (8u - (unsigned)(k + 1u) * bits);
        }
        output[j] = (uint8_t)byte;
    }
    *written = required;
    return 0;
}
