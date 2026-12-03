# Native controller and gateway

```sh
make -C native all
.venv/bin/python3 scripts/rescue_ipc.py
python3 scripts/audit_all.py
```

The freestanding C11 core implements epoch parsing, serial arithmetic, ticket eligibility, byte spending, fixed-point quotes and escrow arithmetic. The C++17 dispatcher takes a bounded EDF ready list and groups matching tensors under declared service bounds. Protected batches use model, prefix, tensor length and the active model version. Dispatch times are 64-bit monotone microseconds. [Controller ABI](rescue.h) · [Dispatcher](rescue_gateway.cpp)

## Grant and settlement protocol

A 16-byte price payload carries four big-endian words for RF price, GPU price, estimated link delay and epoch. The transport binds the session and device, and supplies its current epoch and live capacity. The node checks the stated capacity against that observation, applies serial order modulo 2³² and consumes its opportunity once. A grant authorizes exactly the packed size and protocol overhead of the requested tensor slice. An expired upload leaves its served bytes charged and releases unlaunched accelerator work. [Accounting](../docs/FINAL_EVALUATION.md#transport-and-service)

The host worker serializes each session log through a single owner. Terminal commitment elects the strongest reserved candidate and releases unused reserves in one durable record. A subsequent correct or wrong receipt resolves the elected branch exactly once. Matching repeats return the stored receipt, and conflicting IDs, clocks, branches and labels receive a negative status. A missing label remains charged. Reopening the log restores terminal receipts, bank balances and the last accepted epoch, and clears transient prefix state. An interrupted final append is discarded on reopen. Provisioned log paths are bound to session, role and device. [Session transitions](rescue_session.hpp) · [Socket results](../results/rescue_socket.json)

## Measurement scope

The Xtensa cross-build reports writable static storage and a named direct-call stack bound for the controller core. Model weights, upstream capture, retained tensors or recomputation, driver buffers, RTOS/ISR stacks and the host session log have separate ownership. The host allocator probe calibrates transient C and C++ allocation calls and bytes, including aligned allocations. Per-operation percentiles and the 512-device epoch scan use the host monotone clock. The latter includes node quote scans and dispatch. [Deterministic native evidence](../results/native_evidence.json) · [Host latency and clock measurements](../results/native.json)

The Unix-stream fixture runs 16 compiled node workers and one compiled gateway. It verifies typed terminal and bank receipts, exact bit packing, all ten integer logits and dispatch decisions. It exercises deterministic short reads, joined messages, outage expiry, duplicate and stale receipts, 32-bit epoch wraparound and worker restart. A replay agenda supplies frame offers, service events and supervised labels. [Adaptive fixture](../scripts/rescue_ipc.py) · [Socket evidence](../results/rescue_socket.json) · [IPC latency](../results/rescue_socket_timing.json)
