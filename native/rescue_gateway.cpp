#include "rescue.h"

uint32_t ash_batch_time(uint32_t service, uint32_t count)
{
    return service+(count-1u)*((service+3u)/4u);
}

static bool protects(const ash_ready *jobs, const bool *feasible, size_t count,
                     uint32_t mask, uint64_t clock)
{
    for (size_t i = 0; i < count; ++i) {
        if ((mask >> i) & 1u) continue;
        clock += jobs[i].service;
        if (clock > jobs[i].deadline && feasible[i]) return false;
    }
    return true;
}

int32_t ash_dispatch(uint64_t now, const ash_ready *jobs, size_t count,
                     const ash_incoming *incoming, int batching)
{
    if (!count) return 0;
    if (!jobs || count > ASH_READY_MAX) return -1;
    const auto head = jobs[0];
    if (uint64_t(now)+head.service > head.deadline) return -1;
    if (!batching) return 1;

    bool feasible[ASH_READY_MAX];
    uint64_t clock = now;
    for (size_t i = 0; i < count; ++i) {
        clock += jobs[i].service;
        feasible[i] = clock <= jobs[i].deadline;
    }
    uint32_t mask = 1, members = 1;
    for (size_t i = 1; i < count && members < 4u; ++i) {
        if (jobs[i].model != head.model || jobs[i].service != head.service) continue;
        const auto done = uint64_t(now)+ash_batch_time(head.service, members+1u);
        const auto proposed = mask | (1u << i);
        if (done <= head.deadline && done <= jobs[i].deadline &&
            protects(jobs, feasible, count, proposed, done)) {
            mask = proposed;
            ++members;
        }
    }
    if (members == 1 && incoming && incoming->model == head.model && incoming->arrival > now &&
        incoming->arrival-now <= 8000u) {
        const auto done = uint64_t(incoming->arrival)+ash_batch_time(head.service, 2);
        if (done <= head.deadline && done <= incoming->deadline &&
            done < uint64_t(now)+2u*head.service && protects(jobs, feasible, count, 1, done))
            return 0;
    }
    return static_cast<int32_t>(mask);
}
