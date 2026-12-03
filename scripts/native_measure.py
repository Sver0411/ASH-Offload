"""Build, time and audit native kernels. Run from any working directory."""
import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess

from native_parity import ROOT, parity, progressive_parity

SRC = ROOT / "native"
BUILD = SRC / "build"
RESULT = ROOT / "results/native.json"
CROSS_FLAGS = ["-std=c11", "-O3", "-Wall", "-Wextra", "-Werror", "-pedantic",
               "-ffreestanding", "-fstack-usage"]


def run(*args, cwd=SRC):
    return subprocess.check_output([str(x) for x in args], cwd=cwd, text=True).strip()


def file_info(path):
    return {"path": path.relative_to(ROOT).as_posix(), "file_bytes": path.stat().st_size,
            "sha256": sha256(path.read_bytes()).hexdigest()}


def undefined(tool, path):
    # Both Darwin and ELF print one undefined symbol per output line.
    return [line.split()[-1] for line in run(tool, "-u", path).splitlines() if line.strip()]


def check_symbols(names):
    forbidden = re.compile(r"^_*(?:malloc|calloc|realloc|free|aligned_alloc|posix_memalign|"
                           r"Zn[aw].*|Zd[al].*)$")
    if any(forbidden.match(name) for name in names):
        raise ValueError(f"controller references an allocator: {names}")


def sections(tool, path, macho=False):
    output = run(tool, "-m" if macho else "-A", path)
    if macho:
        return {key: int(value) for key, value in
                re.findall(r"Section \(([^)]+)\): (\d+)", output)}
    return {key: int(value) for key, value in
            re.findall(r"^\s*(\.[\w.]+)\s+(\d+)\s+\d+\s*$", output, re.MULTILINE)}


def stack(path):
    entries = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        function, count, kind = line.split("\t")
        if kind != "static":
            raise ValueError(f"dynamic stack in {function}")
        entries[function.split(":")[-1]] = int(count)
    return entries


def cross_compiler():
    if os.environ.get("ESP32S3_CC"):
        return Path(shutil.which(os.environ["ESP32S3_CC"]) or os.environ["ESP32S3_CC"])
    name = "xtensa-esp32s3-elf-gcc"
    if shutil.which(name):
        return Path(shutil.which(name))
    homes = (
        (Path.home() / ".espressif/tools/xtensa-esp-elf", "*/xtensa-esp-elf/bin/"),
        (Path.home() / ".platformio/packages", "toolchain-xtensa-esp-elf/bin/"),
        (Path.home() / ".platformio/packages", "toolchain-xtensa-esp32s3/bin/"),
    )
    for parent, pattern in homes:
        choices = sorted(parent.glob(pattern + name))
        if choices:
            return choices[-1]
    return None


def cross_measurement():
    cc = cross_compiler()
    if cc is None:
        return {"available": False, "reason": "xtensa-esp32s3-elf-gcc was not found"}
    target = BUILD / "esp32s3"
    target.mkdir(exist_ok=True)
    objects = []
    frames = {}
    for stem in ("tier0_mcu", "progressive", "rescue_mcu", "mcu_profile"):
        obj = target / (stem + ".o")
        run(cc, *CROSS_FLAGS, "-c", stem + ".c", "-o", obj)
        objects.append(obj)
        frames.update(stack(obj.with_suffix(".su")))
    # Combine into a firmware-linkable relocatable module. We do not report
    # header/debug bytes in an ELF object as instruction bytes in flash.
    module = target / "ash_mcu_profile.o"
    run(cc, "-nostdlib", "-r", *objects, "-o", module)
    nm = cc.with_name(cc.name[:-3] + "nm")
    size = cc.with_name(cc.name[:-3] + "size")
    checked = []
    for obj in [*objects, module]:
        section_sizes = sections(size, obj)
        names = undefined(nm, obj)
        check_symbols(names)
        checked.append({**file_info(obj), "sections_bytes": section_sizes,
                        "undefined_symbols": names,
                        "code_and_literals_bytes": sum(section_sizes.get(k, 0)
                                                     for k in (".text", ".literal", ".rodata")),
                        "static_ram_bytes": sum(section_sizes.get(k, 0) for k in (".data", ".bss"))})
    if checked[-1]["undefined_symbols"] or checked[-1]["static_ram_bytes"] >= 4096:
        raise AssertionError(checked[-1])
    leaf = ["ash_mcu_gate", "ash_affine_i8", "pw_gain", "pw_activate", "pw_pack_slice"]
    direct = frames["pw_profile_process"] + max(frames[name] for name in leaf)
    rescue = max(frames["ash_epoch_apply"] + frames["ash_epoch_read"],
                 *(frames[name] for name in ("ash_epoch_pack", "ash_escrow", "ash_spend", "ash_rescue_value", "ash_ticket", "ash_dual_choose")))
    total = checked[-1]["static_ram_bytes"] + max(direct, rescue)
    assert total < 4096
    return {"available": True, "compiler": run(cc, "--version").splitlines()[0],
            "target": run(cc, "-dumpmachine"), "driver": cc.name, "cflags": CROSS_FLAGS,
            "scope": "ESP32-S3 linkable controller profile, no board execution",
            "objects": checked, "static_ram_bytes": checked[-1]["static_ram_bytes"],
            "code_and_literals_bytes": checked[-1]["code_and_literals_bytes"],
            "stack_frames_bytes": frames,
            "profile_max_direct_call_stack_bytes": max(direct, rescue),
            "controller_ram_plus_stack_bytes": total,
            "model_flash_bytes_if_stored": 256 * 8 + 4 * 8,
            "feature_chunk_values": 256, "classes_in_timed_profile": 8,
            "excluded": ["network/driver and upstream extractor storage", "RTOS/ISR stacks",
                         "caller model weights and input capture buffers"]}


def simulated_parity():
    from experiments.profiles import SCENARIOS, workload
    from experiments.progressive import simulate, SLICE_FIELDS
    episodes = []
    for name in SCENARIOS:
        work = workload(name, 17, 90)
        traces = []
        for deploy in (False, True):
            frames, slices = io.StringIO(), io.StringIO()
            result = simulate(work, evidence_writer=csv.writer(frames),
                              native=deploy, slice_writer=csv.DictWriter(slices, SLICE_FIELDS))
            traces.append((result, frames.getvalue(), slices.getvalue()))
        if traces[0] != traces[1]:
            raise AssertionError(f"evaluation/native divergence: {name}")
        _, frames, slices = traces[0]
        episodes.append({"scenario": name, "seed": 17, "slots": 90, "frames": len(work.frames),
                         "frame_sha256": sha256(frames.encode()).hexdigest(),
                         "slice_sha256": sha256(slices.encode()).hexdigest()})
    return {"passed": True, "compared": ["complete metrics", "trajectories", "risk ledgers",
                                         "serialized frame and slice evidence"], "episodes": episodes}


def measure(output):
    run("make", "all")
    bench = json.loads(run(BUILD / "ash_bench"))
    if bench["mcu"]["heap_before_bytes"] >= 0:
        assert bench["allocator_negative_control_bytes"] >= 65536
    for row in bench["rescue_gateway"]:
        assert row["nodes"] == 512 and row["grants"] > 0 and row["heap_delta_bytes"] == 0
    for record in [bench["mcu"], *bench["gateway"]]:
        if record["heap_before_bytes"] < 0:
            record["heap_delta_bytes"] = None
        elif record["heap_delta_bytes"] != 0:
            raise AssertionError(record)
    if min(bench["mcu"][k] for k in ("accepted", "escalated")) < 1:
        raise AssertionError("MCU benchmark did not traverse both paths")
    host_objects = []
    for stem in ("tier0_mcu", "progressive", "gateway_sched", "mcu_profile", "rescue_mcu", "rescue_gateway"):
        path = BUILD / (stem + ".o")
        names = undefined("nm", path)
        check_symbols(names)
        host_objects.append({**file_info(path), "undefined_symbols": names,
                             "sections_bytes": sections("size", path, platform.system() == "Darwin")})
    cc = shlex.split(os.environ.get("CC", "cc"))
    cxx = shlex.split(os.environ.get("CXX", "c++"))
    assert bench["allocator_transient"] == {"calls": 7, "bytes": 357}
    assert bench["hot_loop_allocation"] == bench["warmup_allocation"] == {"calls": 0, "bytes": 0}
    result = {"generated_utc": datetime.now(timezone.utc).isoformat(), "host": platform.platform(),
              "host_compilers": [run(*cc, "--version").splitlines()[0], run(*cxx, "--version").splitlines()[0]],
              "host_makefile": "native/Makefile", "timing_scope":
              "Host compute only, preallocated inputs, single-threaded, no frequency pinning. "
              "MCU kernel includes 256x8 INT8 affine head, gate, integer admission and layer packing on continuation. "
              "Gateway timing includes both heavy and slice gain evaluation, radio/GPU/energy pricing and one maximum-positive-surplus grant over caller-supplied forecasts. Excludes construction of forecasts, service and transport. Clock resolution limits small-N measurements.",
              "heap_scope": "Calibrated transient allocation calls and requested bytes in the compiled benchmark. "
                            "Production kernel objects also checked for C/C++ allocator imports.",
              "benchmark": bench, "binaries": [file_info(BUILD / name) for name in ("ash_bench", "libash.so", "rescue_ipc")],
              "host_objects": host_objects, "esp32s3": cross_measurement(),
              "compatibility_parity": parity(), "parity": progressive_parity(), "evaluation_replay": simulated_parity()}
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_suffix(".json.tmp")
    staging.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    staging.replace(output)
    evidence = {k: result[k] for k in ("host_objects", "esp32s3", "compatibility_parity", "parity", "evaluation_replay")}
    evidence["allocation"] = {k: bench[k] for k in ("allocator_transient", "hot_loop_allocation", "warmup_allocation")}
    evidence["timing_record"] = "native.json"
    stable = output.with_name("native_evidence.json")
    stable_stage = stable.with_suffix(".json.tmp")
    stable_stage.write_text(json.dumps(evidence, indent=2, sort_keys=True)+"\n")
    stable_stage.replace(stable)
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=RESULT)
    measure(parser.parse_args().output)
