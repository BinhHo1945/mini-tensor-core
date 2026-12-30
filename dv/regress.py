"""Purpose: Compile, run, check, and summarize the MMA DV suite.

Parameters: Action and options are set by dv/Makefile. QUESTA, VLOG, VLIB,
VMAP and VCOVER may select installed executables.

Operation: Run simulator commands below sim_out. Keep artifacts per test and
seed. Classify output with testbench markers and the process return code.
"""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from vectors import RANDOM_TESTS, TESTS, generate


ROOT = Path(__file__).resolve().parent.parent
DV = ROOT / "dv"
OUT = ROOT / "sim_out"
RESULT = DV / "results" / "summary.md"
RTL = ROOT / "rtl" / "rtl.f"
COVERAGE_REPORT = OUT / "rtl_code_coverage.json"
ASSERTION_COUNT = 18
CHECKER_CASE = {6: "T08", 7: "T07", 8: "T07", 14: "T10", 15: "T10", 18: "T10"}


# Run one bounded command and preserve raw diagnostics for audit and replay.
def command(args, directory, log, timeout=90):
    directory.mkdir(parents=True, exist_ok=True)
    try:
        completed = subprocess.run(args, cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace", timeout=timeout)
        status, output = completed.returncode, completed.stdout
    except subprocess.TimeoutExpired as exc:
        status = 124
        output = (exc.stdout or b"").decode("utf-8", errors="replace") + "\nTIMEOUT\n"
    except OSError as exc:
        status, output = 127, f"[FAIL] {exc}\n"
    log.write_text(output, encoding="utf-8")
    return status, output


# Keep tool selection compatible with explicit Windows executable paths.
def tool(variable, default):
    return os.environ.get(variable, default)


# The RTL list uses repository-root paths. Expose only that directory name
# inside the simulator working directory without rewriting the RTL list.
def prepare_source_paths():
    alias = OUT / "rtl"
    source = ROOT / "rtl"
    if alias.exists():
        if alias.resolve() != source.resolve():
            print(f"[FAIL] Simulator RTL path points outside the expected checkout: {alias}")
            return False
        return True
    if os.name == "nt":
        status, log = command(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "$ErrorActionPreference = 'Stop'; "
             "New-Item -ItemType Junction -Path 'rtl' -Target (Resolve-Path -LiteralPath '../rtl').Path"],
            OUT, OUT / "rtl_path.log"
        )
        if status:
            print(log)
            return False
    else:
        alias.symlink_to(source, target_is_directory=True)
    return alias.resolve() == source.resolve()


# Qualify the standalone source files even when the authorized RTL list is absent.
def build(dv_only=False, code_coverage=False):
    OUT.mkdir(exist_ok=True)
    if not dv_only and not RTL.is_file():
        print("[FAIL] Missing rtl/rtl.f. Real-DUT build requires the RTL file list.")
        return False
    if not dv_only and not prepare_source_paths():
        return False
    if not (OUT / "modelsim.ini").exists():
        copy_status, copy_log = command([tool("VMAP", "vmap"), "-c"], OUT, OUT / "vmap_copy.log")
        if copy_status:
            print(copy_log)
            return False
    if not (OUT / "work").exists():
        status, log = command([tool("VLIB", "vlib"), "work"], OUT, OUT / "vlib.log")
        if status:
            print(log)
            return False
    status, log = command([tool("VMAP", "vmap"), "work", (OUT / "work").as_posix()], OUT, OUT / "vmap.log")
    if status:
        print(log)
        return False
    sources = [tool("VLOG", "vlog"), "-sv", "-lint"]
    if code_coverage:
        sources.append("+cover=bcesft")
    if not dv_only:
        sources.extend(["-f", "../rtl/rtl.f"])
    dv_sources = ["../dv/mma_sva.sv", "../dv/tb_top.sv"]
    if not code_coverage:
        sources.extend(dv_sources)
    status, log = command(sources, OUT, OUT / ("vlog_dv.log" if dv_only else "vlog.log"))
    print(log)
    if code_coverage and not status and not re.search(r"^\*\* Warning:", log, re.M):
        # Instrument only RTL so checker and testbench code cannot enter the totals.
        status, log = command(sources[:3] + dv_sources, OUT, OUT / "vlog_coverage_dv.log")
        print(log)
    return not status and not re.search(r"^\*\* Warning:", log, re.M)


# Parse assertion counts from the black-box checker action blocks.
def assertion_counts(file):
    if not file.exists():
        return {}
    return {f"A{int(idx):02}": [int(attempts), int(fails), int(canceled)] for idx, attempts, fails, canceled in
            (line.split() for line in file.read_text(encoding="ascii").splitlines())}


# Simulate the actual RTL, require a complete marker, and optionally replay waves.
def simulate(test, seed, wave=False, fault=0, code_coverage=False, verbose=False):
    group = "selfcheck" if fault else "runs"
    directory = OUT / group / (f"{test}_{seed}_{fault}" if fault else f"{test}_{seed}")
    generate(test, seed, directory)
    script = "onbreak {quit -f}; run -all; quit -f"
    args = [tool("QUESTA", "vsim"), "-c", "-ini", (OUT / "modelsim.ini").as_posix()]
    args += ["work.tb_top", f"+TEST={test}", f"+SEED={seed}", f"+FAULT={fault}", "-do", script]
    if wave:
        args.append("+WAVE")
    if verbose:
        args.append("+VERBOSE")
    database = directory / "code.ucdb"
    database.unlink(missing_ok=True)
    run_args = args.copy()
    if code_coverage:
        run_args.insert(4, "-coverage")
        script_index = run_args.index("-do") + 1
        run_args[script_index] = f"coverage save -onexit -testname {test}_seed_{seed} code.ucdb; " + script
    status, log = command(run_args, directory, directory / "sim.log", timeout=420 if code_coverage else 300)
    passed = (status == 0 and "ALL TESTS PASSED" in log
              and not any(marker in log for marker in ("TEST FINISHED WITH", "TIMEOUT", "** Error:")))
    if not passed and not wave:
        command(args + ["+WAVE"], directory, directory / "replay.log", timeout=300)
    checks = assertion_counts(directory / "assertions.txt")
    result = {"test": test, "seed": seed, "fault": fault, "status": "PASS" if passed else "FAIL",
              "assertions": checks, "directory": directory.relative_to(ROOT).as_posix()}
    (directory / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"[{'PASS' if passed else 'FAIL'}] TEST={test} SEED={seed} FAULT={fault} {result['directory']}")
    return passed


# Validate requirement mappings against the actual test cases and A-labels.
def traceability():
    spec = (ROOT / "docs" / "SPEC.md").read_text(encoding="utf-8-sig")
    plan = (ROOT / "docs" / "VERIFICATION_PLAN.md").read_text(encoding="utf-8-sig")
    sva = (DV / "mma_sva.sv").read_text(encoding="utf-8-sig")
    requirement = r"^\| ((?:IF|FUNC|NUM|TIM|RST|OBS|CON)-\d{3}) \|"
    planned = re.findall(requirement, plan, re.M)
    coded_assertions = set(re.findall(r"^\s*(A\d+)\s*:\s*assert property", sva, re.M))
    assertion_rows = set(re.findall(r"^\| (A\d+) \|", plan, re.M))
    test_rows = set(re.findall(r"^\| (T\d+) \|", plan, re.M))
    rows = [line.split(" | ") for line in plan.splitlines() if re.match(requirement, line)]
    coverage_section = re.search(r"^## \d+\. Coverage plan[^\n]*\n(.*?)(?=^## |\Z)", plan, re.M | re.S)
    coverage_names = set()
    if coverage_section:
        for row in coverage_section[1].splitlines():
            if row.startswith("| `"):
                coverage_names.update(re.findall(r"`([a-z0-9_]+)`", row.split("|")[1]))
    implemented_groups = {key.split("/", 1)[0] for key in mandatory_bins()}
    groups_from_matrix = {
        group for row in rows for group in row[-1].removesuffix(" |").split(", ")
        if re.fullmatch(r"[a-z][a-z0-9_]*", group)
    }
    for label, names in (
        ("Coverage groups missing mandatory bins", coverage_names - implemented_groups),
        ("Mandatory bin groups missing from plan", implemented_groups - coverage_names),
        ("Matrix groups missing from coverage plan", groups_from_matrix - coverage_names),
    ):
        if names:
            print(f"[FAIL] {label}: {', '.join(sorted(names))}")
    valid = (planned == re.findall(requirement, spec, re.M) and set(TESTS) == test_rows
             and assertion_rows == coded_assertions and all(re.search(r"\bT\d\d\b", row[2]) for row in rows)
             and set(re.findall(r"\bA\d\d\b", plan)) <= coded_assertions
             and coverage_names == implemented_groups and groups_from_matrix <= coverage_names)
    print(f"[{'PASS' if valid else 'FAIL'}] {len(planned)} requirements, {len(TESTS)} tests, "
          f"{len(coded_assertions)} assertion labels, {len(coverage_names)} planned coverage groups")
    return valid


# Define mandatory bins independently of simulation-generated hit counts.
def mandatory_bins():
    bins = {"idle", "done_start", "held_start", "accumulate", "reuse_ab", "chain", "reload",
            "reset_retention", "reset_release_start", "reset_write_guard", "read_latency/1", "latency/36",
            "collision/same", "collision/different", "soak_idle_write"}
    bins.update(f"done_ab_checked/{addr}" for addr in range(6))
    bins.update(f"start_read_write_collision/{addr}" for addr in range(6, 10))
    bins.update(f"held_intermediate_read/{addr}" for addr in (0, 1))
    bins.update(f"read_suppression/{key}" for key in ("no_request", "response_reset", "request_reset", "busy"))
    bins.update(f"reset_phase/{phase}" for phase in ("idle", "busy"))
    bins.update(f"appendix/{case}" for case in ("A.1", "A.2", "A.3", "A.4", "A.5", "A.6", "A.7+", "A.7-", "A.8", "A.9"))
    for offset in range(1, 36):
        bins.update(f"{group}/{offset}" for group in ("busy_cycle", "busy_start", "reset_offset"))
        bins.update(f"busy_write/{offset}/{addr}" for addr in range(16))
    for addr in range(16):
        bins.add(f"address/{addr}")
        if addr >= 10:
            bins.add(f"ignored_address/{addr}")
            bins.update(f"ignored_idle_phase/{phase}/{addr}" for phase in ("start", "done", "done_start"))
        else:
            bins.update(f"write_phase/{phase}/{addr}" for phase in ("idle", "start", "done", "done_start"))
            bins.add(f"write_start/{addr}")
        if addr < 4:
            bins.update((f"read_address/{addr}", f"done_read/{addr}"))
    for fmt in range(2):
        for second in range(2):
            bins.add(f"format_transition/{fmt}/{second}")
        for role in ("a", "b"):
            bins.add(f"encoding/{fmt}/{role}/complete")
        for reg in range(10):
            for lane in range(32):
                bins.update(f"layout/{fmt}/{reg}/{lane}/{half}" for half in range(2 if reg < 6 else 1))
        for row in range(16):
            for col in range(8):
                bins.update(f"half_position/{fmt}/{row}/{col}/{half}/{slot}" for half in range(2) for slot in range(8))
        for half in range(2):
            bins.add(f"isolated_fda/{half}")
            bins.add(f"unrenormalized_product/{fmt}/{half}")
            bins.update(f"accumulator_width/{fmt}/{half}/{negative}" for negative in range(2))
        bins.add(f"reset_done_boundary/{fmt}")
        bins.update(f"sum_class/{fmt}/{sign}/{sticky}" for sign in (-1, 0, 1) for sticky in range(2))
        bins.update(f"zero_sign/{fmt}/{sign}" for sign in range(2))
        bins.update(f"negative_zero_column/{fmt}/{column}" for column in range(8))
        special = f"special_priority/{fmt}"
        bins.update(f"{special}/{case}" for case in (
            "nan/a", "nan/b", "nan/c", "invalid_over_inf", "opposite_products", "opposite_c",
            "same_sign/0", "same_sign/1", "nan", "+inf", "-inf",
        ))
        bins.update(f"{special}/inf_zero/{role}/{inf_sign}/{zero_sign}" for role in ("a", "b")
                    for inf_sign in range(2) for zero_sign in range(2))
        bins.update(f"{special}/product_xor/{a_sign}/{b_sign}" for a_sign in range(2) for b_sign in range(2))
        bins.update(f"sticky_sign/{fmt}/{opposite}" for opposite in range(2))
        for kind, max_gap, first_loss in (("c", 25, 2), ("product", 26, 5 if fmt == 0 else 11)):
            bins.update(f"alignment/{fmt}/{kind}/{gap}/0" for gap in range(25))
            bins.update(f"alignment/{fmt}/{kind}/{gap}/1" for gap in range(first_loss, max_gap + 1))
        for grid in ("normal", "subnormal") if fmt == 1 else ("normal",):
            bins.update(f"rounding/{fmt}/{grid}/{guard}/{sticky}/{lsb}" for guard in range(2)
                        for sticky in range(2) for lsb in range(2))
        for role in ("c", "product"):
            bins.add(f"exponent_source/{fmt}/{role}")
        for role in ("a", "b", "c"):
            for sign in ("+", "-"):
                for cls in ("zero", "min_subnormal", "max_subnormal", "min_normal", "max_normal", "inf"):
                    bins.add(f"operand_class/{fmt}/{role}/{sign}{cls}")
            bins.add(f"operand_class/{fmt}/{role}/nan")
            for sign in ("+", "-"):
                for cls in ("zero", "min_subnormal", "max_subnormal", "min_normal", "normal", "max_normal"):
                    if role in ("a", "b"):
                        destinations = ("+zero", "-zero", "+min_subnormal", "-min_subnormal",
                                        "+normal", "-normal", "+inf", "-inf", "nan")
                    else:
                        destinations = (f"{sign}{cls}",) if cls != "zero" or sign == "+" else ("-zero",)
                    bins.update(f"arithmetic/{fmt}/{role}/{sign}{cls}/{out}" for out in destinations)
                bins.add(f"arithmetic/{fmt}/{role}/{sign}inf/nan")
                for result_sign in ("+", "-") if role in ("a", "b") else (sign,):
                    bins.add(f"arithmetic/{fmt}/{role}/{sign}inf/{result_sign}inf")
            bins.add(f"arithmetic/{fmt}/{role}/nan/nan")
        for sign in ("+", "-"):
            for cls in ("normal", "min_subnormal", "zero", "inf"):
                bins.add(f"out_class/{fmt}/{sign}{cls}")
        bins.add(f"out_class/{fmt}/nan")
    bins.update(("overflow/1/0", "overflow/1/1"))
    for sign in ("+", "-"):
        bins.update(f"subnormal_round/1/{sign}{cls}" for cls in ("zero", "min_subnormal", "min_normal"))
    return bins


# Collect only coverage associated with simulation runs that passed their checks.
def collect(seeds):
    results = []
    counters = Counter()
    assertion_totals = Counter()
    for file in sorted((OUT / "runs").glob("*/result.json")):
        result = json.loads(file.read_text(encoding="utf-8"))
        if result["seed"] > (seeds if result["test"] in RANDOM_TESTS else 1):
            continue
        results.append(result)
        for label, (attempts, failures, canceled) in result["assertions"].items():
            assertion_totals[label, "attempts"] += attempts
            assertion_totals[label, "failures"] += failures
            assertion_totals[label, "canceled"] += canceled
        if result["status"] == "PASS":
            predicted = json.loads((file.parent / "stimulus_coverage.json").read_text(encoding="utf-8"))
            protocol_file = file.parent / "protocol_coverage.txt"
            observed = {key: int(count) for key, count in
                        (line.split() for line in protocol_file.read_text(encoding="ascii").splitlines())}
            predicted.update(observed)
            counters.update(predicted)
    return results, counters, assertion_totals


# Produce a self-contained report even when the DUT is missing.
def report(seeds):
    results, counters, assertions = collect(seeds) if RTL.is_file() else ([], Counter(), Counter())
    planned = mandatory_bins()
    covered = {key for key in planned if counters[key]}
    holes = planned - covered
    planned_stimulus = set()
    for file in (OUT / "golden").glob("*/stimulus_coverage.json"):
        planned_stimulus.update(json.loads(file.read_text(encoding="utf-8")))
    lines = ["# MMA DV sign-off", "",
             f"Mandatory functional coverage is {len(covered)}/{len(planned)}.", "",
             f"Generated stimulus has witnesses for {len(planned & planned_stimulus)}/{len(planned)}"
             " mandatory bins. These witnesses require passing DUT checks.", "",
             "## Regression", "", "| Test | Seed | Result |", "|---|---:|---|"]
    indexed = {(row["test"], row["seed"]): row["status"] for row in results}
    absent = "Blocked by missing RTL file list" if not RTL.is_file() else "Pending"
    for test in TESTS:
        for seed in range(1, (seeds if test in RANDOM_TESTS else 1) + 1):
            lines.append(f"| {test} | {seed} | {indexed.get((test, seed), absent)} |")
    lines += ["", "## Assertions", "", "| ID | Antecedents | Passes | Failures | Canceled | Status |",
              "|---|---:|---:|---:|---:|---|"]
    for number in range(1, ASSERTION_COUNT + 1):
        label = f"A{number:02}"
        opportunities = assertions[label, "attempts"]
        failures = assertions[label, "failures"]
        canceled = assertions[label, "canceled"]
        passes = opportunities - failures - canceled
        status = "Failed" if failures else "Exercised" if passes else "No completed nonvacuous check"
        lines.append(f"| {label} | {opportunities} | {passes} | {failures} | {canceled} | {status} |")
    lines += ["", "## Functional coverage", "", "| Group | Covered | Required |",
              "|---|---:|---:|"]
    planned_groups = Counter(key.split("/")[0] for key in planned)
    covered_groups = Counter(key.split("/")[0] for key in covered)
    for group, total in sorted(planned_groups.items()):
        lines.append(f"| {group} | {covered_groups[group]} | {total} |")
    lines += ["", "Every uncovered entry lacks a passing observation. Exclusions are in the verification plan.",
              "", "<details><summary>Uncovered mandatory bins</summary>", ""]
    lines.extend(f"- `{' › '.join(key.split('/'))}`" for key in sorted(holes))
    lines += ["", "</details>", "", "## RTL code coverage and known limitations", ""]
    if COVERAGE_REPORT.is_file():
        code = json.loads(COVERAGE_REPORT.read_text(encoding="utf-8"))
        lines += [f"Questa merged code coverage from {code['runs']} passing runs of the DUT.",
                  "", "| Metric | Coverage |", "|---|---:|"]
        lines += [f"| {metric} | {value} |" for metric, value in code["metrics"].items()]
        lines.append("")
    else:
        lines.append(f"- No merged RTL coverage summary available. {absent}.")
    lines += ["- Internal arithmetic bins describe golden predictions. RTL checks use visible results.",
              "- See the plan for structural sign-off limitations.", "",
              "## Bugs", ""]
    reports = sorted((ROOT / "bug_reports").glob("BUG-*.md"))
    lines.extend(f"- {file.stem}" for file in reports)
    if not reports:
        lines.append("No local bug reports.")
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[INFO] report={RESULT} mandatory coverage={len(covered)}/{len(planned)}")
    return not holes


# Run all test seeds and retain each failure while continuing the regression.
def regression(seeds, wave, verbose, code=False):
    COVERAGE_REPORT.unlink(missing_ok=True)
    if not build(code_coverage=code):
        return False
    outcomes = []
    databases = []
    for test in TESTS:
        for seed in range(1, (seeds if test in RANDOM_TESTS else 1) + 1):
            passed = simulate(test, seed, wave=wave, verbose=verbose, code_coverage=code)
            outcomes.append(passed)
            database = OUT / "runs" / f"{test}_{seed}" / "code.ucdb"
            if code and passed and database.is_file():
                databases.append(database)
    if not code:
        return all(outcomes)
    if len(databases) != len(outcomes):
        print(f"[FAIL] Full RTL coverage requires {len(outcomes)} passing databases. Found {len(databases)}.")
        return False
    return merge_code_coverage(databases)


# Verify the scoreboard and each assertion independently on corrupted signals.
def selfcheck():
    if not build():
        return False
    outcomes = [simulate(CHECKER_CASE.get(fault, "T06"), 1, fault=fault)
                for fault in range(1, ASSERTION_COUNT + 1)]
    outcomes.extend(simulate("T06", 1, fault=fault) for fault in range(101, 105))
    return all(outcomes)


# Merge only the databases produced by the current successful regression.
def merge_code_coverage(databases):
    vcover = tool("VCOVER", "vcover")
    merged = OUT / "rtl_regression.ucdb"
    merged.unlink(missing_ok=True)
    status, output = command(
        [vcover, "merge", merged.name, *(db.relative_to(OUT).as_posix() for db in databases)],
        OUT, OUT / "vcover_merge.log", timeout=180
    )
    if status or re.search(r"Errors:\s*[1-9]", output) or not merged.is_file():
        print(output)
        return False
    metrics = {}
    for metric, code in (("Aggregate", ""), ("Statements", "s"), ("Branches", "b"),
                         ("Conditions", "c"), ("Expressions", "e"), ("FSM", "f"), ("Toggles", "t")):
        args = [vcover, "report", "-summary", "-instance=/tb_top/dut."]
        if code:
            args.extend(["-code", code])
        status, output = command(args + [merged.name], OUT, OUT / f"vcover_{metric.lower()}.log")
        match = re.search(r"Total coverage \(filtered view\):\s*([\d.]+%)", output)
        if status or re.search(r"Errors:\s*[1-9]", output) or not match:
            print(f"[FAIL] RTL coverage summary for {metric}\n{output}")
            return False
        metrics[metric] = match[1]
    COVERAGE_REPORT.write_text(json.dumps({"runs": len(databases), "metrics": metrics}), encoding="utf-8")
    print(f"[PASS] Merged {len(databases)} RTL code-coverage databases: {metrics}")
    return True


# Provide a stable CLI for Make and local debugging.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("compile", "run", "regress", "golden", "cov", "report",
                                          "selfcheck", "lint", "trace", "ci", "clean", "code-coverage"))
    parser.add_argument("--test", choices=TESTS, default="T01")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--seeds", type=int, default=10)
    parser.add_argument("--wave", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    if args.seeds < 1:
        parser.error("--seeds must be positive")
    OUT.mkdir(exist_ok=True)
    action = args.action
    if action == "compile":
        return build()
    if action == "lint":
        return build(dv_only=True)
    if action == "run":
        return build() and simulate(args.test, args.seed, args.wave, verbose=args.verbose)
    if action == "regress":
        passed = regression(args.seeds, args.wave, args.verbose)
        report(args.seeds)
        return passed
    if action == "golden":
        status, log = command([sys.executable, "-m", "pytest", "-q", str(DV / "test_golden.py")],
                              OUT, OUT / "pytest.log")
        print(log)
        if status:
            return False
        observed = set()
        for test in TESTS:
            directory = OUT / "golden" / test
            generate(test, 1, directory)
            observed.update(json.loads((directory / "stimulus_coverage.json").read_text(encoding="utf-8")))
        uncovered = mandatory_bins() - observed
        for key in sorted(uncovered):
            print(f"[FAIL] No generated witness for {key}")
        print(f"[INFO] Generated witnesses for {len(mandatory_bins()) - len(uncovered)}/{len(mandatory_bins())} bins")
        return not uncovered
    if action in {"cov", "report"}:
        closed = report(args.seeds)
        return closed or action == "report"
    if action == "trace":
        return traceability()
    if action == "selfcheck":
        return selfcheck()
    if action == "code-coverage":
        measured = regression(args.seeds, args.wave, args.verbose, code=True)
        report(args.seeds)
        return measured
    if action == "clean":
        for name in ("runs", "selfcheck", "golden", "work"):
            path = OUT / name
            if path.is_dir() and not path.is_symlink() and path.resolve().parent == OUT.resolve():
                shutil.rmtree(path)
        return True
    outcomes = [command([sys.executable, str(DV / "regress.py"), "golden"], OUT,
                        OUT / "golden.log", timeout=300)[0] == 0,
                build(dv_only=True), selfcheck(), regression(args.seeds, args.wave, args.verbose, code=True),
                traceability()]
    outcomes.append(report(args.seeds))
    return all(outcomes)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
