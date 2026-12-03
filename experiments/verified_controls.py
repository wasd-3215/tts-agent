"""Run baseline, gold and invalid-patch controls for the pinned Astropy pilot.

From tts-agent: python experiments/verified_controls.py [--limit 1]
Requires Docker, pyarrow and results/verified_pilot/verified.parquet.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(os.environ.get("TTS_ROOT", Path(__file__).resolve().parents[1] / "results" / "verified_pilot"))
REVISION = "c104f840cc67f8b6eec6f759ebc8b2693d585d4a"
CONTROLS = ("original", "gold", "invalid")
PYTEST_PLUGIN = """
import json
from pathlib import Path
outcomes = {}
def pytest_runtest_logreport(report):
    if report.when == "call" or report.failed or report.skipped:
        outcomes[report.nodeid] = report.outcome
def pytest_sessionfinish(session, exitstatus):
    Path("/tmp/outcomes.json").write_text(json.dumps(outcomes))
"""


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def inside_container():
    import os
    row = json.load(sys.stdin)
    os.chdir("/testbed")
    subprocess.run(["git", "checkout", "--quiet", "--detach", row["base_commit"]], check=True)
    for kind, patch in [("candidate", row["candidate"]), ("tests", row["test_patch"])]:
        if patch:
            # capture_output= is 3.7+; old SWE-bench images ship Python 3.6.
            applied = subprocess.run(["git", "apply", "--whitespace=nowarn", "-"],
                                     input=patch.encode(), stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE)
            if applied.returncode:
                print(applied.stderr.decode(errors="replace"))
                print("RESULT " + json.dumps({"status": kind + "_apply_failed"}))
                return
    Path("/tmp/pilot_pytest.py").write_text(PYTEST_PLUGIN)
    os.environ["PYTHONPATH"] = "/tmp:" + os.environ.get("PYTHONPATH", "")
    targets = row["ftp"] + row["ptp"]
    files = sorted({node.split("::")[0] for node in targets})
    run = subprocess.run([sys.executable, "-m", "pytest", "-p", "pilot_pytest",
                          "-v", "--tb=short", "--color=no", *files])
    outcomes_path = Path("/tmp/outcomes.json")
    observed = json.loads(outcomes_path.read_text()) if outcomes_path.exists() else {}
    # Some pinned dataset labels are truncated inside a parameterized node ID
    # (at a space or mid-parameter). Resolve one when it identifies exactly one
    # collected test, or when every candidate not claimed by another (complete)
    # label shares a single outcome — then the choice of referent cannot matter.
    aliases = {}
    for node in set(targets) - set(observed):
        matches = [full for full in observed
                   if full.split(" ", 1)[0] == node or full.startswith(node)]
        if node.endswith("[]"):
            # Old pytest renders an empty-string parameter as <argname><index>.
            matches += [full for full in observed if full.startswith(node[:-1])]
        if len(matches) == 1:
            aliases[node] = matches[0]
            continue
        claimed = set(targets) - {node}
        others = [m for m in matches if m not in claimed]
        if len(others) == 1 or (others and len({observed[m] for m in others}) == 1):
            aliases[node] = others[0]
    result = {"status": "evaluated", "pytest_exit": run.returncode, "node_aliases": aliases}
    for group in ("ftp", "ptp"):
        result[group] = {case: observed.get(aliases.get(case, case), "missing") for case in row[group]}
    labels = list(result["ftp"].values()) + list(result["ptp"].values())
    if run.returncode not in (0, 1) or not labels or "missing" in labels:
        result["status"] = "incomplete_test_run"
    else:
        result["resolved"] = all(outcome == "passed" for outcome in labels)
    print("RESULT " + json.dumps(result))


def accepted(control, result):
    if control == "invalid":
        return result["status"] == "candidate_apply_failed"
    if result["status"] != "evaluated" or result["pytest_exit"] not in (0, 1):
        return False
    return (set(result["ftp"].values()) == {"failed" if control == "original" else "passed"}
            and set(result["ptp"].values()) == {"passed"})


def image_name(row):
    return "swebench/sweb.eval.x86_64." + row["instance_id"].replace("__", "_1776_") + ":latest"


def classify_candidate_error(result, patch, log):
    if result["status"] != "incomplete_test_run":
        return
    changed = set(re.findall(r"^\+\+\+ b/(.+)$", patch, re.M))
    # The same base passed collection in the original control. Require a traceback
    # into an edited file before counting a syntax failure against the candidate.
    for match in re.finditer(r'File "/testbed/([^"]+)", line (\d+)\n((?:[^\n]+\n){0,4}?)'
                             r'[^\n]*(SyntaxError|IndentationError|TabError):', log):
        if match[1] in changed:
            result.update(status="candidate_syntax_error", resolved=False,
                          error_file=match[1], error_line=int(match[2]))
            break


def evaluate(row, patch, directory, label):
    image = image_name(row)
    payload = dict(base_commit=row["base_commit"], candidate=patch,
                   test_patch=row["test_patch"], ftp=json.loads(row["FAIL_TO_PASS"]),
                   ptp=json.loads(row["PASS_TO_PASS"]))
    cmd = ["docker", "run", "--rm", "-i", "--network", "none", "--cpus", "2",
           "--memory", "4g", "-v", str(Path(__file__).resolve()) + ":/tmp/controls.py:ro",
           image, "timeout", "600", "/opt/miniconda3/envs/testbed/bin/python",
           "/tmp/controls.py", "--inside"]
    run = subprocess.run(cmd, input=json.dumps(payload).encode(), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT)
    (directory / (label + ".log")).write_bytes(run.stdout)
    marker = [s[7:] for s in run.stdout.decode(errors="replace").splitlines()
              if s.startswith("RESULT ")]
    result = json.loads(marker[-1]) if marker and not run.returncode else {"status": "environment_error"}
    classify_candidate_error(result, patch, run.stdout.decode(errors="replace"))
    result.update(instance_id=row["instance_id"], control=label, base_commit=row["base_commit"],
                  image=image, container_exit=run.returncode)
    if run.returncode == 0:
        result["image_id"] = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True).strip()
    write_json(directory / (label + ".json"), result)
    return result


def run_controls(rows, limit):
    for row in rows[:limit]:
        task = row["instance_id"]
        directory = ROOT / task
        directory.mkdir(exist_ok=True)
        for control in CONTROLS:
            dest = directory / (control + ".json")
            if dest.exists() and accepted(control, json.loads(dest.read_text(encoding="utf-8"))):
                continue
            patch = {"original": "", "gold": row["patch"], "invalid": "invalid patch\n"}[control]
            result = evaluate(row, patch, directory, control)
            print(task, control, result["status"], accepted(control, result), flush=True)
            if not accepted(control, result):
                raise SystemExit(f"Control failed; inspect {directory / (control + '.log')}")


def summarize(rows):
    tasks = []
    for row in rows:
        directory = ROOT / row["instance_id"]
        entry = {"instance_id": row["instance_id"], "controls": {}}
        for name in CONTROLS:
            path = directory / (name + ".json")
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                entry["controls"][name] = {
                    "accepted": accepted(name, data), "status": data["status"],
                    "target_tests": dict(Counter(data.get("ftp", {}).values())),
                    "regression_tests": dict(Counter(data.get("ptp", {}).values())),
                    "whole_file_pytest_exit": data.get("pytest_exit"),
                }
        tasks.append(entry)
    write_json(ROOT / "summary.json", {"tasks": tasks, "validated_tasks": sum(
        all(entry["controls"].get(n, {}).get("accepted") for n in CONTROLS) for entry in tasks)})


if __name__ == "__main__":
    if "--inside" in sys.argv:
        inside_container()
    else:
        import pyarrow.parquet as pq
        parser = argparse.ArgumentParser()
        parser.add_argument("--limit", type=int, choices=range(1, 21), default=10)
        parser.add_argument("--num-tasks", type=int, choices=range(1, 21), default=10)
        parser.add_argument("--summary-only", action="store_true")
        args = parser.parse_args()
        source = ROOT / "verified.parquet"
        rows = [r for r in pq.read_table(source).to_pylist() if r["repo"] == "astropy/astropy"][:args.num_tasks]
        manifest = [{k: r[k] for k in ("instance_id", "base_commit", "repo", "version", "difficulty")}
                    for r in rows]
        write_json(ROOT / "manifest.json", dict(dataset="princeton-nlp/SWE-bench_Verified",
                   revision=REVISION, sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                   selection="First ten Astropy rows in pinned parquet order", tasks=manifest))
        try:
            if not args.summary_only:
                run_controls(rows, args.limit)
        finally:
            summarize(rows)
