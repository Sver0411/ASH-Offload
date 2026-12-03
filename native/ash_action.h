#ifndef ASH_ACTION_H
#define ASH_ACTION_H

#include <stdint.h>

/* Small fixed action menu. Bound costs so all supported price products and
 * their sum fit int64_t, including signed utility (negative penalty). */
#define ASH_MAX_OPTIONS 8u
#define ASH_MAX_COST 1000000
typedef struct {
    int32_t penalty;
    uint32_t radio;
    uint32_t gpu;
    uint32_t energy;
} ash_option;

static inline int ash_valid_option(const ash_option *option)
{
    return option->penalty >= -ASH_MAX_COST && option->penalty <= ASH_MAX_COST &&
           option->radio <= ASH_MAX_COST && option->gpu <= ASH_MAX_COST &&
           option->energy <= ASH_MAX_COST;
}

static inline int64_t ash_score(const ash_option *option, uint32_t radio_price,
                                uint32_t gpu_price, uint32_t energy_price, uint32_t v)
{
    return (int64_t)v * option->penalty + (int64_t)radio_price * option->radio +
           (int64_t)gpu_price * option->gpu + (int64_t)energy_price * option->energy;
}

#endif
