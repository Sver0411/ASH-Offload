#define _POSIX_C_SOURCE 200112L
#include "heap.h"
#include <stdint.h>
#include <stdlib.h>

static int active;
static HeapStats stats;

void heap_begin(void)
{
    stats = (HeapStats){0, 0};
    active = 1;
}

HeapStats heap_end(void)
{
    active = 0;
    return stats;
}

static void record(size_t bytes)
{
    if (active) {
        ++stats.calls;
        stats.bytes += bytes;
    }
}

#ifdef __APPLE__
#define REAL(name) name
#define WRAPPER(name) hook_##name
#define INTERPOSE(name) \
    __attribute__((used, section("__DATA,__interpose"))) \
    static const struct { uintptr_t replacement; uintptr_t replaced; } hook_pair_##name = \
        {(uintptr_t)&WRAPPER(name), (uintptr_t)&name}
#else
#define REAL(name) __real_##name
#define WRAPPER(name) __wrap_##name
#define INTERPOSE(name) typedef int interpose_##name
extern void *REAL(malloc)(size_t);
extern void *REAL(calloc)(size_t, size_t);
extern void *REAL(realloc)(void *, size_t);
extern void *REAL(aligned_alloc)(size_t, size_t);
extern int REAL(posix_memalign)(void **, size_t, size_t);
#endif

void *WRAPPER(malloc)(size_t size)
{
    record(size);
    return REAL(malloc)(size);
}
INTERPOSE(malloc);

void *WRAPPER(calloc)(size_t count, size_t size)
{
    record(count * size);
    return REAL(calloc)(count, size);
}
INTERPOSE(calloc);

void *WRAPPER(realloc)(void *p, size_t size)
{
    record(size);
    return REAL(realloc)(p, size);
}
INTERPOSE(realloc);

void *WRAPPER(aligned_alloc)(size_t alignment, size_t size)
{
    record(size);
    return REAL(aligned_alloc)(alignment, size);
}
INTERPOSE(aligned_alloc);

int WRAPPER(posix_memalign)(void **p, size_t alignment, size_t size)
{
    record(size);
    return REAL(posix_memalign)(p, alignment, size);
}
INTERPOSE(posix_memalign);
