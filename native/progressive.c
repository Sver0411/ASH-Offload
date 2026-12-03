#include "progressive.h"

int pw_gain(uint32_t v, uint32_t p_stop, uint32_t p_next, uint32_t h,
            uint32_t g, uint32_t z, uint32_t e, int64_t *gain)
{
    if (!gain || p_stop > 1000u || p_next > 1000u ||
        g > ASH_MAX_COST || e > ASH_MAX_COST) return -1;
    *gain = (int64_t)v * ((int64_t)p_stop - p_next) -
            (int64_t)h * g - (int64_t)z * e;
    return 0;
}

int pw_eligible(uint8_t margin, uint8_t floor_q, uint16_t gain_q, uint64_t debt_ppm)
{
    if (!gain_q || gain_q > 255u) return -1;
    return margin >= floor_q && debt_ppm <= (uint32_t)margin * ASH_PPM / gain_q;
}

int pw_activate(int64_t gain, uint32_t airtime, uint32_t radio_price)
{
    return gain > 0 && (uint64_t)gain > (uint64_t)radio_price * airtime;
}

int pw_pack_slice(const int8_t *features, size_t count, uint8_t before,
                  uint8_t after, uint8_t *output, size_t capacity, size_t *written)
{
    if (!written || (count && (!features || !output))) return -1;
    if (!((before == 0 && after == 2) || (before == 2 && after == 4) ||
          (before == 4 && after == 8))) return -1;

    const unsigned bits = after - before;
    const unsigned per_byte = 8u / bits;
    const size_t length = count / per_byte + (count % per_byte != 0);
    if (length > capacity) return -1;
    const unsigned mask = (1u << bits) - 1u;
    for (size_t j = 0; j < length; ++j) {
        unsigned byte = 0;
        const size_t base = j * per_byte;
        const size_t remaining = count - base;
        const size_t take = remaining < per_byte ? remaining : per_byte;
        for (size_t k = 0; k < take; ++k) {
            const unsigned value = (uint8_t)features[base + k];
            const unsigned digit = (value >> (8u - after)) & mask;
            byte |= digit << (8u - ((unsigned)k + 1u) * bits);
        }
        output[j] = (uint8_t)byte;
    }
    *written = length;
    return 0;
}

int pw_project_margin(uint8_t depth, uint8_t margin)
{
    if (depth == 0) return (3 * (int)margin + 185) / 4;
    if (depth > 2u) return -1;
    const unsigned projected = (unsigned)margin + (depth == 1u ? 10u : 4u);
    return projected > 255u ? 255 : (int)projected;
}

static uint16_t bounded_forecast(unsigned loss, uint32_t service_ms, uint32_t late_ms)
{
    /* Above either bound the saturated result is already known. Keeping
     * products in range also avoids 64-bit compiler helpers on Xtensa. */
    if (service_ms >= 2000u || late_ms >= 250u) return 1000u;
    const uint32_t result = loss + (65u * service_ms + 99u) / 100u + 4u * late_ms;
    return (uint16_t)(result > 1000u ? 1000u : result);
}

int pw_forecast(uint8_t depth, uint8_t margin, uint8_t eligible,
                uint32_t service_ms, uint32_t late_ms, uint8_t likely_reject,
                uint16_t *p_stop, uint16_t *p_next)
{
    static const uint8_t stop_base[4] = {18, 85, 25, 5};
    static const uint8_t next_base[4] = {105, 35, 15, 12};
    if (depth > 3u || eligible > 1u || likely_reject > 1u || !p_stop || !p_next) return -1;
    const unsigned deficit = 255u - margin;
    const unsigned stop = stop_base[depth] + (depth == 0u ? 590u : 320u) * deficit / 255u;
    const unsigned next = next_base[depth] + (depth == 3u ? 55u : 170u) * deficit / 255u;
    *p_stop = eligible ? (uint16_t)stop : 1000u;
    *p_next = bounded_forecast(next + 220u * likely_reject, service_ms, late_ms);
    return 0;
}

int pw_heavy_forecast(uint8_t depth, uint8_t margin, uint32_t service_ms, uint32_t late_ms)
{
    static const uint8_t error_base[3] = {34, 18, 12};
    if (!depth || depth > 3u) return -1;
    const unsigned error = error_base[depth - 1u] + 55u * (255u - margin) / 255u;
    return (int)bounded_forecast(error, service_ms, late_ms);
}
