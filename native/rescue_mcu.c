#include "rescue.h"

void ash_epoch_pack(const uint32_t words[4], uint8_t wire[ASH_EPOCH_BYTES])
{
    for (size_t i = 0; i < 16; ++i)
        wire[i] = (uint8_t)(words[i/4] >> (24u-8u*(i%4)));
}

static uint32_t word(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

int ash_epoch_read(const uint8_t wire[ASH_EPOCH_BYTES], uint32_t current, uint32_t out[4])
{
    if (word(wire+12) != current) return 0;
    for (size_t i = 0; i < 4; ++i) out[i] = word(wire+4*i);
    return 1;
}

int ash_epoch_apply(ash_rescue_state *state, const uint8_t wire[ASH_EPOCH_BYTES],
                    uint32_t current, uint32_t credit)
{
    /* The caller supplies its synchronized current epoch and assigned byte cap.
       A repeated or reordered broadcast cannot restore a consumed grant. */
    if (state->active && (current-state->epoch[3] == 0u ||
                          current-state->epoch[3] >= 0x80000000u)) return 0;
    if (credit > 12288u || !ash_epoch_read(wire, current, state->epoch)) return 0;
    for (size_t i = 0; i < 16; ++i) state->wire[i] = wire[i];
    state->credit = credit;
    state->active = 1;
    return 1;
}

int ash_ticket(uint32_t node, uint32_t nodes, uint32_t epoch, uint32_t capacity, uint32_t live)
{
    if (node >= nodes || nodes > 512u || capacity != live || live <= ASH_BEACON_WIRE) return 0;
    const uint32_t slots = (live - ASH_BEACON_WIRE)/ASH_MIN_SLICE;
    return (node+nodes-epoch%nodes)%nodes < (slots ? slots : 1u);
}

int32_t ash_spend(uint32_t credit, uint32_t size)
{
    return size && size <= credit && credit <= 12288u ? (int32_t)(credit-size) : -1;
}

int32_t ash_escrow(int32_t balance, uint32_t alpha, uint32_t action)
{
    if (balance < 0 || balance > INT32_MAX-1000 || alpha > 1000u || action > 3) return -1;
    const int32_t charge = (int32_t)(1000u-alpha);
    switch (action) {
        case 0: return balance >= charge ? balance-charge : -1;
        case 1: return balance+charge;
        case 2: return balance+1000;
        default: return balance;
    }
}

static uint32_t cap(uint32_t n, uint32_t limit)
{
    return n < limit ? n : limit;
}

int32_t ash_rescue_value(int32_t gain, uint32_t energy, uint32_t airtime, uint32_t service,
                         uint32_t radio, uint32_t gpu, uint32_t debt)
{
    if (gain < -1000 || gain > 1000 || energy > 100000u ||
        airtime > 1000000u || service > 1000000u) return INT32_MIN;
    return gain*1000 - (int32_t)(energy*(16u+cap(debt/250u, 55u))/2u)
        - (int32_t)((airtime*(30u+cap(radio, 100u))+service*(250u+cap(gpu, 200u)))/1000u);
}

uint32_t ash_dual_choose(uint32_t q, uint32_t elements, uint32_t faded, uint32_t capacity,
                        uint32_t credit, uint32_t age, uint32_t elapsed, uint32_t radio,
                        uint32_t gpu, uint32_t fast, uint32_t heavy)
{
    uint64_t best = q >= 162u ? 360u*(18u+(590u*(255u-q)+127u)/255u) : UINT64_MAX;
    uint32_t choice = 0;
    if (!capacity || !credit) return choice;
    const uint32_t difficulty = 255u-q, distortion[] = {85, 25, 0};
    const uint32_t reserved[] = {fast, fast+heavy, heavy};
    const uint32_t wait = gpu*1000u > elapsed ? gpu*1000u-elapsed : 0;
    for (uint32_t codec = 0; codec < 3u; ++codec) {
        const uint32_t size = (elements*(2u << codec)+7u)/8u+56u;
        if (size > credit) continue;
        const uint32_t quanta = (size+255u)/256u, noise = distortion[codec];
        const uint32_t energy = 300u+(2u-codec)*90u+(size*(faded ? 4488u : 1122u)+999u)/1000u;
        const uint32_t reject = 55u+(500u*difficulty+127u)/255u+noise;
        const uint32_t fast_error = 18u+(120u*difficulty+127u)/255u+noise;
        const uint32_t heavy_error = 12u+(58u*difficulty+127u)/255u+noise/4u;
        const uint32_t fast_bad = (1000u-reject)*fast_error/1000u;
        const uint32_t loss[] = {fast_bad+reject, fast_bad+reject*heavy_error/1000u, heavy_error};
        const uint32_t expected[] = {fast, fast+reject*heavy/1000u, heavy};
        /* The shared profile caps trace capacity and backlog well below this limit. */
        if (radio > 100u || size+256u*radio > 42949u) continue;
        const uint32_t airtime = ((size+256u*radio)*100000u+capacity-1u)/capacity;
        for (uint32_t route = 0; route < 3u; ++route) {
            if (age+400u+airtime+wait+1000u*reserved[route] > 300000u) continue;
            const uint32_t cost = loss[route]+expected[route]/2u+quanta/2u+energy/180u;
            const uint64_t score = 360u*cost+(uint64_t)radio*quanta+(uint64_t)gpu*reserved[route];
            if (score < best) {
                best = score;
                choice = 1u+3u*codec+route;
            }
        }
    }
    return choice;
}
