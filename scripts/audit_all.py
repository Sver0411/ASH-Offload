#!/usr/bin/env python3
"""Rebuild, verify, and seal the ASH-Offload release evidence."""
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/"results"
sys.path.insert(0, str(ROOT))


def configuration():
    if sys.flags.optimize or os.environ.get("PYTHONOPTIMIZE"):
        raise RuntimeError("Re-run without optimized Python so assertions execute.")
    venv = ROOT/".venv"
    if (venv/"bin/python").is_file() and Path(sys.prefix).resolve() != venv.resolve():
        python = str(venv/"bin/python")
        os.execv(python, [python, str(Path(__file__).resolve())])
    (ROOT/".build").mkdir(exist_ok=True)
    os.environ.update(MPLBACKEND="Agg", MPLCONFIGDIR=str(ROOT/".build/mpl"),
                      XDG_CACHE_HOME=str(ROOT/".build/cache"), OPENBLAS_NUM_THREADS="1",
                      OMP_NUM_THREADS="1", PYTHONHASHSEED="0")


def read(name):
    return json.loads((OUT/name).read_text())


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def validate():
    from check_release import check
    checked = check()
    native = read("native.json")
    assert native["parity"]["passed"] and native["evaluation_replay"]["passed"]
    assert 0 < native["benchmark"]["mcu"]["arena_bytes"] < 4096
    xt = native["esp32s3"]
    if xt["available"]:
        assert 0 < xt["static_ram_bytes"] < 4096
        assert xt["objects"][-1]["undefined_symbols"] == []
    bench = native["benchmark"]["gateway"]
    assert [r["n"] for r in bench] == [8,32,128,512]
    for row in [native["benchmark"]["mcu"],*bench]:
        assert 0 <= row["p50_us"] <= row["p95_us"] <= row["p99_us"] <= row["max_us"]
        assert row["heap_delta_bytes"] in (None,0)
    for f in native["binaries"]:
        assert digest(ROOT/f["path"]) == f["sha256"]
    socket = read("socket.json")
    assert socket["nodes"]>=2 and socket["gateway_processes"]==1 and socket["contested_grants"]>0
    assert socket["terminal_replies"]==socket["frames"]==socket["full_frame_parity"]
    layer_counts = [socket[k] for k in ("packets_0_to_2","packets_2_to_4","packets_4_to_8")]
    assert min(layer_counts)>0 and sum(layer_counts)==socket["full_slice_parity"]
    assert socket["tier1"] and socket["tier2"] and socket["abstain"] and socket["local"]
    deployed=read("native_release.json")
    assert deployed["passed"] and deployed["seed_scenario_cells"]==96
    assert deployed["matching_rows"]["evidence.csv.gz"] == checked["paired_offered_frames"]
    assert sum(read("progressive_checks.json")["independently_verified_slices"].values()) == deployed["matching_rows"]["slices.csv.gz"]
    proofs=read("theorem_checks.json")
    assert proofs["violations"] == 0 and proofs["release_risk"]["accepted_labels"]>0
    assert len(read("frontier.json"))==10 and read("four_node_replication.json")["seeds"]==24
    with (OUT/"paired.csv").open() as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==640 and len({(r["scenario"],r["baseline"],r["metric"]) for r in rows})==len(rows)
    valid=sorted((r for r in rows if int(r["n"])),key=lambda r:float(r["p_sign"]))
    last=0
    for i,r in enumerate(valid):
        last=max(last,min(1,(len(valid)-i)*float(r["p_sign"])))
        assert math.isclose(float(r["p_holm"]),last,abs_tol=1e-14)
        assert float(r["ci_low"])<=float(r["ci_high"]) and 0<int(r["n"])<=24
    ns={"svg":"http://www.w3.org/2000/svg"}
    figures=["surge","risk_coverage","frontier"]
    for name in figures:
        tree=ET.parse(ROOT/"assets"/(name+".svg"))
        assert tree.getroot().tag.endswith("}svg")
        assert len(tree.findall(".//svg:text",ns))>=10 and len(tree.findall(".//svg:path",ns))>=10
        assert not tree.findall(".//svg:image",ns)
    rescue = read("rescue_frontier.json")
    from experiments.rescue_calibration import DEV_SEEDS, EVAL_SEEDS
    from experiments.profiles import SCENARIOS
    from run_rescue import POLICIES
    assert rescue["holdout_seeds"] == list(EVAL_SEEDS)
    assert rescue["fit_seeds"] == list(DEV_SEEDS)
    assert len(rescue["native_frames"]) == (len(SCENARIOS)+5)*24
    assert all(set(v) == set(POLICIES) and all(re.fullmatch(r"[a-f0-9]{64}", h) for h in v.values())
               for v in rescue["native_frames"].values())
    freeze = read("evaluation_freeze.json")
    assert freeze["holdout_seeds"] == rescue["holdout_seeds"] and not set(DEV_SEEDS) & set(EVAL_SEEDS)
    assert digest(OUT/"evaluation_freeze.json") == rescue["freeze_sha256"]
    assert all(digest(ROOT/k) == v for k,v in freeze["source_data_sha256"].items())
    assert isinstance(rescue["primary_passed"], bool)
    assert rescue["primary_passed"] == all(rescue["endpoints"].values())
    assert rescue["endpoints"]["Always-Local"]
    assert {"Dual-NoAbstain", "Draft-AdaptiveOneShot", "Draft-FixedPrice", "Draft-Progressive-NoRisk",
            "Draft-Progressive-Singleton"} <= set(rescue["comparators"])
    assert rescue["fixed"]["candidate"][1] <= .01
    assert rescue["fixed"]["candidate"][2] <= 11000 and rescue["fixed"]["candidate"][3] <= 2000
    assert "Rescue-RiskBypass" in rescue["comparators"]
    assert any(r["comparator"] == "Always-Local" and r["ci_low"] > 0 for r in rescue["primary_contrasts"])
    rescue_socket = read("rescue_socket.json")
    assert rescue_socket["full_parity"] and rescue_socket["partial_reads"] and rescue_socket["durable_restart"]
    assert rescue_socket["node_processes"] == 16 and rescue_socket["mismatches"] == 0
    assert rescue_socket["partial_upload_fallback"] and rescue_socket["missed_beacon_rejected"]
    socket_times = read("rescue_socket_timing.json")["percentiles"]
    assert {"whole_replay_epoch", "clock_overhead", "slice", "terminal", "audit", "dispatch"} <= socket_times.keys()
    assert all(row["samples"] > 0 and 0 <= row["p50_us"] <= row["p95_us"] <= row["p99_us"]
               for row in socket_times.values())
    assert rescue_socket["episode_frames"] == rescue_socket["full_episode_counts"]["terminal"]
    assert all(rescue_socket["fixture_stage_counts"][f"slices_{pair}"] > 0 for pair in ("0_to_2","2_to_4","4_to_8"))
    from PIL import Image
    pngs = ["rescue_surge", "rescue_risk", "rescue_hull", "rescue_stress", "rescue_scaling"]
    for key in pngs:
        with Image.open(ROOT/"assets"/(key+".png")) as figure:
            assert figure.format == "PNG" and abs(figure.info["dpi"][0]-260) < .01
            assert figure.width >= 1800 and figure.height >= 900 and figure.info["Title"] and figure.info["Description"]
            verify_public_text(" ".join(str(v) for v in figure.info.values()), key)
            figure.verify()
    assert proofs["equal_information_rescue"]["devices"] == 12
    witness = read("rescue_witness.json")
    assert len(witness["worlds"]) == 66 and witness["deadline_slack_us"] > 0
    assert read("rescue_faults.json")["rejected_mutations"]
    assert xt["available"] and 0 < xt["controller_ram_plus_stack_bytes"] < 4096
    stable = read("native_evidence.json")
    assert stable["esp32s3"] == xt
    alloc = stable["allocation"]
    assert alloc["allocator_transient"] == {"calls":7, "bytes":357}
    assert alloc["hot_loop_allocation"] == alloc["warmup_allocation"] == {"calls":0, "bytes":0}
    operation = [v for v in native["benchmark"]["operations"].values() if isinstance(v, dict)]
    for row in (*operation, *native["benchmark"]["rescue_gateway"]):
        assert 0 <= row["p50_us"] <= row["p95_us"] <= row["p99_us"]
    links = check_public()
    return {**checked,"markdown_links_checked":links, "internal_terms_found":0,
            "xtensa_cross_compiled":xt["available"],"socket_node_processes":socket["nodes"],
            "proof_check_violations":0,"native_replay_cells":deployed["seed_scenario_cells"],
            "paired_contrasts":len(rows),"verified_svg_figures":figures, "verified_png_figures":pngs,
            "rescue_native_cells":len(rescue["native_frames"]),
            "rescue_native_policy_cells":sum(map(len, rescue["native_frames"].values())),
            "rescue_socket_node_processes":rescue_socket["node_processes"],
            "rescue_preregistered_frontier_endpoint":rescue["primary_passed"]}


PRIVATE_TERMS = re.compile(r"\btrack[ -]+[abcd]\b|finalist|champion|showdown|tournament|red[ -]team|"
                           r"pc chair|p4_cand_|/Users/mac/|\buniversity\b|\bprofessor\b", re.I)


def verify_public_text(text, path):
    assert not PRIVATE_TERMS.search(text), (path, PRIVATE_TERMS.search(text))


def check_public():
    from urllib.parse import unquote
    docs = [ROOT/"README.md", ROOT/"README.zh-CN.md", OUT/"REPORT.md", OUT/"HISTORICAL_REPORT.md", *sorted((ROOT/"docs").rglob("*.md")),
            ROOT/"native/README.md", ROOT/"data/README.md"]
    for folder in (ROOT/"docs", ROOT/"assets"):
        for path in folder.rglob("*"):
            if path.is_file():
                verify_public_text(path.name, path)
                if path.suffix in (".svg", ".md", ".txt"):
                    verify_public_text(path.read_text(), path)
    anchors = {}
    count = 0
    seal = {OUT/"audit_manifest.json", OUT/"SHA256SUMS"}
    for doc in docs:
        body = doc.read_text()
        verify_public_text(body, doc)
        for target in re.findall(r"\]\(([^()\s]+)\)", body):
            if "://" in target:
                continue
            location, _, anchor = target.partition("#")
            path = (doc.parent/unquote(location)).resolve() if location else doc
            assert path.is_relative_to(ROOT) and (path.exists() or path in seal), (doc,target)
            if anchor and path.suffix == ".md":
                if path not in anchors:
                    headers = re.findall(r"^#{1,6} (.+)$", path.read_text(), re.M)
                    anchors[path] = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headers}
                assert unquote(anchor) in anchors[path], (doc,target)
            count += 1
    assert all(target.endswith(".png") for target in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", docs[0].read_text()) if "://" not in target)
    return count


def verify_seal(manifest, sums):
    recorded = json.loads(manifest.read_text())
    hashes = recorded["file_sha256"]
    actual = {}
    for line in sums.read_text().splitlines():
        hexdigest, name = line.split("  ", 1)
        path = (ROOT/name).resolve()
        if name == "results/audit_manifest.json":
            path = manifest
        assert path.is_relative_to(ROOT) and digest(path) == hexdigest, name
        assert name not in actual
        actual[name] = hexdigest
    assert actual.pop("results/audit_manifest.json") == digest(manifest)
    assert actual == hashes
    return len(actual)+1


def main():
    configuration()
    OUT.mkdir(exist_ok=True)
    manifest=OUT/"audit_manifest.json"
    sums = OUT/"SHA256SUMS"
    script_jobs=[
        ["calibrate_digits.py"], ["native_verify.py"], ["check_causality.py"],
        ["run_experiments.py","--workers","4","--evidence"],
        ["verify_theorems.py","--release","results","--output","results/theorem_checks.json"],
        ["check_progressive.py"], ["native_release.py"], ["frontier.py"],
        ["stress_sweep.py"], ["confirm_frontier.py"], ["plot_results.py"], ["report.py"],
        ["run_rescue.py","--workers",str(min(8, os.cpu_count() or 1))], ["rescue_ipc.py"], ["rescue_faults.py"], ["rescue_witness.py"], ["rescue_report.py"],
    ]
    steps=[["make","-B","-C","native","all"]]+[[sys.executable,"scripts/"+s,*rest] for s,*rest in script_jobs]
    for i,cmd in enumerate(steps,1):
        print(f'[{i}/{len(steps)}] {" ".join(cmd[1:] if cmd[0]==sys.executable else cmd)}',flush=True)
        subprocess.run(cmd,cwd=ROOT,check=True)
    details=validate()
    import matplotlib
    import numpy
    excluded = {manifest, sums, OUT/"native.json", OUT/"rescue_socket_timing.json"}
    paths = [f for folder in ("results","assets","data","experiments","scripts","native","docs")
             for f in sorted((ROOT/folder).iterdir()) if f.is_file() and f not in excluded]
    paths.extend(ROOT/name for name in ("README.md","README.zh-CN.md","LICENSE","requirements.txt",".gitignore"))
    hashes = {f.relative_to(ROOT).as_posix():digest(f) for f in sorted(paths)}
    audited = {"status":"passed", **details, "numpy":numpy.__version__, "matplotlib":matplotlib.__version__,
               "subprocess_steps_passed":len(steps), "file_sha256":hashes,
               "live_host_timing":["results/native.json","results/rescue_socket_timing.json"], "physical_measurements":"roadmap"}
    stage = ROOT/".build"/"release-seal"
    stage.mkdir(exist_ok=True)
    staged_manifest, staged_sums = stage/manifest.name, stage/sums.name
    staged_manifest.write_text(json.dumps(audited, indent=2, sort_keys=True)+"\n")
    checksum_entries = {**hashes, "results/audit_manifest.json":digest(staged_manifest)}
    staged_sums.write_text("".join(f"{hexdigest}  {name}\n" for name, hexdigest in sorted(checksum_entries.items())))
    verified = verify_seal(staged_manifest, staged_sums)
    staged_manifest.replace(manifest)
    staged_sums.replace(sums)
    assert verify_seal(manifest, sums) == verified
    print(f"PASS: {len(steps)}/{len(steps)} steps, {verified} SHA-256 checksums, "
          f"{details['markdown_links_checked']} local Markdown links, zero internal terms.")


if __name__=="__main__":
    main()
