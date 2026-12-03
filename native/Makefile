CC ?= cc
CXX ?= c++
CFLAGS := -std=c11 -O3 -Wall -Wextra -Werror -pedantic -fPIC -fstack-usage
CXXFLAGS := -std=c++17 -O3 -Wall -Wextra -Werror -pedantic -fPIC -fstack-usage
BUILD := build
ifeq ($(shell uname -s),Darwin)
HEAP_PROBE := $(BUILD)/libash_heap.dylib
ALLOCATOR_WRAP := -Wl,-rpath,@loader_path
else
HEAP_PROBE := $(BUILD)/heap.o
ALLOCATOR_WRAP := -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=aligned_alloc,--wrap=posix_memalign
endif

.PHONY: all measure clean
all: $(BUILD)/libash.so $(BUILD)/ash_bench $(BUILD)/rescue_ipc

$(BUILD):
	mkdir -p $@

$(BUILD)/tier0_mcu.o: tier0_mcu.c tier0_mcu.h ash_action.h | $(BUILD)
	$(CC) $(CFLAGS) -ffreestanding -c $< -o $@

$(BUILD)/gateway_sched.o: gateway_sched.cpp gateway_sched.hpp progressive.h tier0_mcu.h ash_action.h | $(BUILD)
	$(CXX) $(CXXFLAGS) -c $< -o $@

$(BUILD)/progressive.o: progressive.c progressive.h tier0_mcu.h ash_action.h | $(BUILD)
	$(CC) $(CFLAGS) -ffreestanding -c $< -o $@

$(BUILD)/mcu_profile.o: mcu_profile.c mcu_profile.h rescue.h progressive.h tier0_mcu.h ash_action.h | $(BUILD)
	$(CC) $(CFLAGS) -ffreestanding -c $< -o $@

$(BUILD)/rescue_mcu.o: rescue_mcu.c rescue.h | $(BUILD)
	$(CC) $(CFLAGS) -ffreestanding -c $< -o $@

$(BUILD)/rescue_gateway.o: rescue_gateway.cpp rescue.h | $(BUILD)
	$(CXX) $(CXXFLAGS) -c $< -o $@

$(BUILD)/libash.so: $(BUILD)/tier0_mcu.o $(BUILD)/progressive.o $(BUILD)/gateway_sched.o $(BUILD)/rescue_mcu.o $(BUILD)/rescue_gateway.o
	$(CXX) -shared $^ -o $@

$(BUILD)/heap.o: heap.c heap.h | $(BUILD)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/libash_heap.dylib: $(BUILD)/heap.o
	$(CC) -dynamiclib -Wl,-install_name,@rpath/libash_heap.dylib $< -o $@

$(BUILD)/ash_bench: bench.cpp $(HEAP_PROBE) $(BUILD)/tier0_mcu.o $(BUILD)/progressive.o $(BUILD)/mcu_profile.o $(BUILD)/gateway_sched.o $(BUILD)/rescue_mcu.o $(BUILD)/rescue_gateway.o
	$(CXX) $(CXXFLAGS) $^ $(ALLOCATOR_WRAP) -o $@

measure: all
	python3 ../scripts/native_measure.py

clean:
	rm -rf $(BUILD)

$(BUILD)/rescue_ipc: rescue_ipc.cpp rescue_session.hpp rescue.h progressive.h $(BUILD)/rescue_mcu.o $(BUILD)/rescue_gateway.o $(BUILD)/progressive.o
	$(CXX) $(CXXFLAGS) rescue_ipc.cpp $(filter %.o,$^) -o $@
