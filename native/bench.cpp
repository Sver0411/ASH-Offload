#include "gateway_sched.hpp"
#include "mcu_profile.h"
#include "heap.h"
#include <new>
#include <algorithm>
#include <array>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#if defined(__APPLE__)
#include <malloc/malloc.h>
#elif defined(__GLIBC__)
#include <malloc.h>
#endif

// Route C++ allocation through the same calibrated C probe.
void *operator new(std::size_t size) {
    if (void *memory = std::malloc(size ? size : 1)) return memory;
    throw std::bad_alloc();
}
void *operator new[](std::size_t size) { return ::operator new(size); }
void operator delete(void *memory) noexcept { std::free(memory); }
void operator delete[](void *memory) noexcept { std::free(memory); }
void operator delete(void *memory, std::size_t) noexcept { std::free(memory); }
void operator delete[](void *memory, std::size_t) noexcept { std::free(memory); }
void *operator new(std::size_t size, std::align_val_t alignment) {
    void *memory = nullptr;
    if (!posix_memalign(&memory, std::size_t(alignment), size ? size : 1)) return memory;
    throw std::bad_alloc();
}
void *operator new[](std::size_t size, std::align_val_t alignment) { return ::operator new(size, alignment); }
void operator delete(void *memory, std::align_val_t) noexcept { std::free(memory); }
void operator delete[](void *memory, std::align_val_t) noexcept { std::free(memory); }
void operator delete(void *memory, std::size_t, std::align_val_t) noexcept { std::free(memory); }
void operator delete[](void *memory, std::size_t, std::align_val_t) noexcept { std::free(memory); }

namespace {
constexpr size_t max_nodes = 512, samples = 12000, warmup = 1000;
using Clock = std::chrono::steady_clock;
struct Heap { int64_t bytes, blocks; };
Heap heap_usage()
{
#if defined(__APPLE__)
    malloc_statistics_t stats{};
    malloc_zone_statistics(nullptr, &stats);
    return {static_cast<int64_t>(stats.size_in_use), static_cast<int64_t>(stats.blocks_in_use)};
#elif defined(__GLIBC__) && defined(__GLIBC_PREREQ)
#if __GLIBC_PREREQ(2, 33)
    const auto stats = mallinfo2();
    return {static_cast<int64_t>(stats.uordblks), -1};
#else
    return {-1, -1};
#endif
#else
    return {-1, -1};
#endif
}

uint32_t random_value(uint32_t &seed)
{
    seed = seed * 1664525u + 1013904223u;
    return seed;
}

void benchmark_gateway(size_t count)
{
    std::array<pw_offer, max_nodes> offers;
    std::array<int64_t, samples> latencies;
    uint32_t seed = 928726u;
    for (size_t i = 0; i < count; ++i) {
        const uint32_t stop = 20u + random_value(seed) % 980u;
        const uint32_t slice = 40u + random_value(seed) % 900u;
        const uint32_t heavy = 10u + random_value(seed) % 800u;
        const uint32_t radio = 1u + random_value(seed) % 19u;
        offers[i] = {stop, slice, heavy, 36, 182, 5u + radio, random_value(seed) % 101u,
                     radio, i / 3, i, static_cast<uint8_t>(i % 3u != 0u)};
    }
    uint64_t checksum = 0;
    size_t choice;
    heap_begin();
    for (size_t i = 0; i < warmup; ++i)
        if (pw_schedule(offers.data(), count, 54, 20, 480, &choice)) std::abort();
    const auto warm = heap_end();
    if (warm.calls || warm.bytes) std::abort();
    const auto before = heap_usage();
    heap_begin();
    for (size_t i = 0; i < samples; ++i) {
        const auto q_radio = random_value(seed) % 101u, q_gpu = random_value(seed) % 1200u;
        const auto start = Clock::now();
        const int status = pw_schedule(offers.data(), count, q_radio, q_gpu, 480, &choice);
        const auto end = Clock::now();
        if (status) std::abort();
        latencies[i] = std::chrono::duration_cast<std::chrono::nanoseconds>(end - start).count();
        checksum += choice == SIZE_MAX ? count : choice;
    }
    const auto alloc = heap_end();
    if (alloc.calls || alloc.bytes) std::abort();
    const auto after = heap_usage();
    std::sort(latencies.begin(), latencies.end());
    std::printf("{\"n\":%zu,\"grants_per_opportunity\":1,\"samples\":%zu,\"warmup\":%zu,"
                "\"p50_us\":%.3f,\"p95_us\":%.3f,\"p99_us\":%.3f,\"max_us\":%.3f,"
                "\"heap_before_bytes\":%" PRId64 ",\"heap_after_bytes\":%" PRId64
                ",\"heap_delta_bytes\":%" PRId64 ",\"checksum\":%" PRIu64 "}",
                count, samples, warmup,
                latencies[(samples - 1) / 2] * .001, latencies[(samples * 95) / 100 - 1] * .001,
                latencies[(samples * 99) / 100 - 1] * .001, latencies.back() * .001,
                before.bytes, after.bytes, after.bytes - before.bytes, checksum);
}

void benchmark_rescue(bool ticket_limited)
{
    constexpr size_t rounds = 5000;
    std::array<int64_t, rounds> latency{};
    std::array<ash_ready, ASH_READY_MAX> ready{};
    std::array<ash_rescue_state, max_nodes> nodes{};
    uint32_t seed = 2491u;
    uint64_t checksum = 0, grants = 0;
    const auto before = heap_usage();
    heap_begin();
    for (uint32_t epoch = 0; epoch < rounds; ++epoch) {
        const uint32_t now = epoch*100000u;
        const uint32_t q = random_value(seed) % 100u;
        uint8_t wire[ASH_EPOCH_BYTES];
        const uint32_t prices[4] = {q, q, q*1000u, epoch};
        const auto start = Clock::now();
        ash_epoch_pack(prices, wire);
        unsigned count = 0;
        const uint32_t capacity = 20048u;
        uint32_t pool = capacity-ASH_BEACON_WIRE;
        for (size_t i = 0; i < nodes.size(); ++i) {
            auto &node = nodes[i];
            const uint32_t credit = ticket_limited && !ash_ticket(i, nodes.size(), epoch, capacity, capacity) ? 0u : 4096u;
            if (!ash_epoch_apply(&node, wire, epoch, credit)) std::abort();
            if (!credit) continue;
            for (uint32_t depth = 1; depth <= 3; ++depth) {
                const uint32_t size = 512u << depth;
                const int32_t balance = ash_spend(pool > node.credit ? node.credit : pool, size);
                const auto gain = ash_rescue_value(static_cast<int32_t>((i+epoch)%350u), size,
                                                   size*4u, 36000u, q, q, node.credit);
                if (balance >= 0 && gain > 0 && count < ASH_READY_MAX) {
                    pool -= size;
                    node.credit -= size;
                    ready[count++] = {now+100000u+static_cast<uint32_t>(i)*200u, 4u+depth, 36000u};
                    ++grants;
                    break;
                }
            }
        }
        const auto chosen = ash_dispatch(now, ready.data(), count, nullptr, 1);
        const auto expired = ash_dispatch(now+300001u, ready.data(), count, nullptr, 1);
        const auto end = Clock::now();
        checksum += static_cast<uint32_t>(chosen)+static_cast<uint32_t>(expired);
        latency[epoch] = std::chrono::duration_cast<std::chrono::nanoseconds>(end-start).count();
    }
    const auto alloc = heap_end();
    if (alloc.calls || alloc.bytes) std::abort();
    const auto after = heap_usage();
    std::sort(latency.begin(), latency.end());
    std::printf("{\"nodes\":%zu,\"epochs\":%zu,\"grants\":%" PRIu64
                ",\"ticket_limited\":%s,\"p50_us\":%.3f,\"p95_us\":%.3f,\"p99_us\":%.3f,\"heap_delta_bytes\":%" PRId64
                ",\"checksum\":%" PRIu64 "}",
                nodes.size(), rounds, grants, ticket_limited ? "true" : "false",
                latency[rounds/2-1]*.001, latency[rounds*95/100-1]*.001,
                latency[rounds*99/100-1]*.001, after.bytes-before.bytes, checksum);
}

void *volatile probe_sink;
void allocator_transient_control() {
    heap_begin();
    void *memory[] = {std::malloc(37), std::calloc(3, 11), std::realloc(nullptr, 51),
                      std::aligned_alloc(32, 64), nullptr};
    if (posix_memalign(&memory[4], 64, 81)) std::abort();
    for (void *p : memory) {
        if (!p) std::abort();
        probe_sink = p;
        std::free(p);
    }
    void *data = ::operator new(27);
    probe_sink = data;
    ::operator delete(data);
    void *aligned = ::operator new[](64, std::align_val_t(32));
    probe_sink = aligned;
    ::operator delete[](aligned, std::align_val_t(32));
    const auto result = heap_end();
    if (result.calls != 7 || result.bytes != 357) {
        std::fprintf(stderr, "allocator probe got %zu calls and %zu bytes\n", result.calls, result.bytes);
        std::abort();
    }
    std::printf("\"allocator_transient\":{\"calls\":%zu,\"bytes\":%zu},"
                "\"hot_loop_allocation\":{\"calls\":0,\"bytes\":0},"
                "\"warmup_allocation\":{\"calls\":0,\"bytes\":0},", result.calls, result.bytes);
}

template <typename Fn>
void operation(const char *name, Fn fn) {
    std::array<int64_t, samples> lat{};
    volatile uint32_t sink = 0;
    heap_begin();
    for (size_t i = 0; i < samples; ++i) {
        const auto begin = Clock::now();
        const uint32_t value = fn(i);
        lat[i] = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-begin).count();
        sink = sink ^ value;
    }
    const auto alloc = heap_end();
    if (alloc.calls || alloc.bytes) std::abort();
    std::sort(lat.begin(), lat.end());
    std::printf("\"%s\":{\"samples\":%zu,\"p50_us\":%.3f,\"p95_us\":%.3f,\"p99_us\":%.3f},",
                name, samples, lat[samples/2-1]*.001, lat[samples*95/100-1]*.001, lat[samples*99/100-1]*.001);
}

int64_t allocator_negative_control()
{
    const auto before = heap_usage();
    void *memory = std::malloc(65536u);
    if (!memory) std::abort();
    probe_sink = memory;
    const auto allocated = heap_usage();
    std::free(memory);
    probe_sink = nullptr;
    return before.bytes < 0 ? -1 : allocated.bytes-before.bytes;
}

void benchmark_mcu()
{
    constexpr size_t rounds = 5000;
    std::array<int64_t, rounds> latencies;
    std::array<int8_t, ASH_PROFILE_CHUNK * ASH_PROFILE_CLASSES> weights{};
    std::array<int32_t, ASH_PROFILE_CLASSES> biases{};
    uint32_t seed = 41873u;
    for (auto &value : weights) value = static_cast<int8_t>(int(random_value(seed) % 15u) - 7);
    for (auto &value : ash_profile.features)
        value = static_cast<int8_t>(static_cast<int>(random_value(seed) % 256u) - 128);
    if (ash_mcu_init(&ash_profile.gate, 100000, 32, 0, 7)) std::abort();
    uint64_t sum = 0;
    unsigned accepted = 0, escalated = 0, abstained = 0;
    const auto before = heap_usage();
    heap_begin();
    for (unsigned i = 0; i < rounds; ++i) {
        const uint8_t before_bits[] = {0, 2, 4};
        size_t bytes = 0;
        const uint32_t q = random_value(seed) % 100u;
        // Independent adjudications exercise the exit and compression paths.
        const auto start = Clock::now();
        const int local = pw_profile_process(weights.data(), biases.data(), before_bits[i % 3u],
                                             i % 2u == 0u ? 50u : 510u, 110u, q, q, &bytes);
        const auto end = Clock::now();
        latencies[i] = std::chrono::duration_cast<std::chrono::nanoseconds>(end - start).count();
        if (local < 0) std::abort();
        if (local == 1) {
            if (ash_mcu_feedback(&ash_profile.gate, (i % 13u) == 0u)) std::abort();
            ++accepted;
        } else if (local == 2) {
            ++abstained;
        } else {
            ++escalated;
        }
        if (ash_mcu_charge(&ash_profile.gate, local ? 3u : 5u)) std::abort();
        sum += bytes + (local ? 0u : ash_profile.payload[0]);
        ++biases[i % biases.size()];
        ash_profile.features[i % ASH_PROFILE_CHUNK] = static_cast<int8_t>(int(q) - 40);
    }
    const auto alloc = heap_end();
    if (alloc.calls || alloc.bytes) std::abort();
    const auto after = heap_usage();
    std::sort(latencies.begin(), latencies.end());
    std::printf("{\"calls\":%zu,\"accepted\":%u,\"escalated\":%u,\"abstained\":%u,\"heap_before_bytes\":%" PRId64
                ",\"heap_after_bytes\":%" PRId64 ",\"heap_delta_bytes\":%" PRId64
                ",\"before_blocks\":%" PRId64 ",\"after_blocks\":%" PRId64
                ",\"state_bytes\":%zu,\"arena_bytes\":%zu,\"checksum\":%" PRIu64 
                ",\"p50_us\":%.3f,\"p95_us\":%.3f,\"p99_us\":%.3f,\"max_us\":%.3f}",
                rounds, accepted, escalated, abstained, before.bytes, after.bytes, after.bytes - before.bytes,
                before.blocks, after.blocks, sizeof(ash_mcu), sizeof(ash_profile_arena), sum,
                latencies[(rounds - 1) / 2] * .001, latencies[rounds * 95 / 100 - 1] * .001,
                latencies[rounds * 99 / 100 - 1] * .001, latencies.back() * .001);
}
} // namespace

int main()
{
    std::printf("{");
    allocator_transient_control();
    std::printf("\"clock\":\"std::chrono::steady_clock, unadjusted individual calls\","
                "\"heap_probe\":\"");
#if defined(__APPLE__)
    std::printf("malloc_zone_statistics(size_in_use)");
#elif defined(__GLIBC__)
    std::printf("mallinfo2(uordblks) where supported");
#else
    std::printf("unavailable");
#endif
    std::printf("\",\"allocator_negative_control_bytes\":%" PRId64 ",\"mcu\":", allocator_negative_control());
    benchmark_mcu();
    std::printf(",\"gateway\":[");
    for (const size_t n : {8u, 32u, 128u, 512u}) {
        if (n != 8) std::printf(",");
        benchmark_gateway(n);
    }
    std::printf("],\"rescue_gateway\":[");
    benchmark_rescue(false);
    std::printf(",");
    benchmark_rescue(true);
    std::printf("],\"operations\":{");
    operation("clock_pair", [](uint32_t i) { return i; });
    operation("ticket", [](uint32_t i) { return ash_ticket(i%512, 512, i, 20048, 20048); });
    operation("escrow", [](uint32_t i) { return ash_escrow(6900, 355, i%4); });
    operation("dispatch", [](uint32_t i) {
        const ash_ready jobs[] = {{i+90000, 5, 36000}, {i+90000, 5, 36000}};
        return ash_dispatch(i, jobs, 2, nullptr, 1);
    });
    std::puts("\"includes_clock_overhead\":true}}");
}
