#ifndef ASH_HEAP_H
#define ASH_HEAP_H
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    size_t calls, bytes;
} HeapStats;

void heap_begin(void);
HeapStats heap_end(void);

#ifdef __cplusplus
}
#endif
#endif
