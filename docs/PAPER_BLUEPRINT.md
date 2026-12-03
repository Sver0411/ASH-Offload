# Paper blueprint

**Progressive rescue under shared radio and accelerator deadlines**

A camera can deliver its existing local prediction or use a shared gateway to improve it. The paper asks when holding a draft through staged verification increases the number of correct answers delivered by a fixed deadline. Its main comparison uses offered frames, paired traffic traces and simultaneous energy, charged byte and pooled latency limits.

## Argument

1. **Lead with the confirmatory comparison.** Show the shared surge and its middle third. Give the full resource-only frontier alongside the deployment-baseline frontier and the development-fitted mixture. The held-out comparison supports improvement over Always-Local and the retained deployment baselines. The risk bypass and one-shot controls delimit the gain over the strongest variants. [Final evaluation](../results/REPORT.md)
2. **Show what the controller can observe.** Diagram draft creation, the epoch broadcast, slice request, accelerator latest start and terminal commitment. Draw the protected draft and any eligible prefix on the same frame timeline. List every transmitted byte and keep the physical accelerator clock visible alongside reservations. [Frozen protocol](FINAL_EVALUATION.md) · [Native interface](../native/README.md)
3. **Show how the answers change.** Publish rescues and losses of local predictions by cohort. Plot timely coverage, conditional error, late-correct mass and prediction P99 with misses assigned infinite latency. Compare the utility policy with the 10% risk configuration and use both controls to identify the role of escrow. [Risk and coverage figure](../assets/rescue_risk.png) · [Frame journal](../results/rescue_journal.jsonl.gz)
4. **Make the conditional separation precise.** Use the 12-device witness to state the shared information, byte grants, batching service and common deadline. Report the best one-shot upper bound and the queue-aware singleton limit. Keep the four-offer release witness as a regression, with explicit assumptions. [Theory](THEORY_AND_PROOFS.md) · [Executable checks](../results/theorem_checks.json)
5. **Connect implementation to evidence.** Show the C11 wire and escrow kernels, C++17 launch dispatcher and exact cached update on digit features. Publish the target controller footprint, calibrated allocator check, complete replay parity and asynchronous Unix-stream fixture. [Native evidence](../results/native_evidence.json) · [Socket evidence](../results/rescue_socket.json)

## Scope and next physical trace

Collect time-aligned acquisition, inference, radio and output events on a multi-device ESP32-S3 path. Measure MAC retries, abandoned requests, device current, and singleton and batched GPU service under mixed models. Preserve the frozen holdout protocol for the replay comparison and use independent sessions for changes to the calibration or policy. The digit fixture measures classification of quantized real image features and provides a repeatable test for residual updates. [Calibration](CALIBRATION.md)
