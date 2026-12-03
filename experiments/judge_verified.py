"""Score saved Verified candidates without access to oracle labels or reference fixes."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def run_generated_tests():
    import xml.etree.ElementTree as ET
    payload = json.load(sys.stdin)
    os.chdir("/testbed")
    subprocess.run(["git", "checkout", "-q", "--detach", payload["base"]], check=True)
    if payload["patch"]:
        proc = subprocess.run(["git", "apply", "-"], input=payload["patch"].encode())
        if proc.returncode:
            print('VERDICT {"score":0,"status":"patch_apply_failed"}')
            return
    with tempfile.TemporaryDirectory() as d:
        test_file = Path(d) / "test_generated.py"
        test_file.write_text(payload["tests"])
        report = Path(d) / "report.xml"
        run = subprocess.run(["timeout", "-k", "5", "180", sys.executable, "-m", "pytest",
                              "-q", str(test_file), "--tb=short", "--junitxml", str(report)])
        cases = list(ET.parse(report).iter("testcase")) if report.exists() else []
        passes = sum(all(c.find(tag) is None for tag in ("failure", "error", "skipped")) for c in cases)
        score = passes / len(cases) if cases and run.returncode in (0, 1) else 0.0
        print("VERDICT " + json.dumps(dict(score=score, passed=passes, cases=len(cases), exit=run.returncode)))


def get_reply(client, model, prompt, path):
    fingerprint = hashlib.sha256((model + "\n" + prompt).encode()).hexdigest()
    if path.exists():
        cached = json.loads(path.read_bytes())
        if cached["fingerprint"] != fingerprint:
            raise ValueError(f"Prompt or model changed for {path}")
        return cached
    # Low reasoning effort keeps the judge ~3x faster; applied uniformly to all
    # verifier calls so the comparison across methods stays fair.
    r = client.chat.completions.create(model=model, temperature=0,
                                       messages=[{"role": "user", "content": prompt}],
                                       extra_body={"reasoning_effort": "low"})
    if r.usage is None:
        raise ValueError("Provider omitted token usage")
    record = dict(fingerprint=fingerprint, model=model, reply=r.choices[0].message.content or "",
                  input_tokens=r.usage.prompt_tokens, output_tokens=r.usage.completion_tokens)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf8")
    return record


def base_snapshot(image, commit, issue):
    # Pick public source files whose stems occur in the issue, with deterministic fallback.
    script = """
import json, subprocess, sys, re
commit, issue = json.load(sys.stdin)
paths = subprocess.check_output(["git","ls-tree","-r","--name-only",commit]).decode().splitlines()
paths = [p for p in paths if p.startswith("astropy/") and p.endswith(".py") and "/tests/" not in p and not p.endswith("__init__.py")]
words = set(re.findall(r"[a-z0-9]+", issue.lower()))
paths.sort(key=lambda p: (-len(words.intersection(re.findall(r"[a-z0-9]+", p.lower())[:-1])), p))
for p in paths[:4]:
    print("# "+p+"\\n"+subprocess.check_output(["git","show",commit+":"+p]).decode(errors="replace")[:1900])
"""
    r = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", image,
                        "/opt/miniconda3/envs/testbed/bin/python", "-c", script],
                       input=json.dumps([commit, issue]).encode(), capture_output=True, check=True)
    return r.stdout.decode(errors="replace")[:8000]


def rubric_score(reply):
    # Qwen also emits "- YES ..." when the prompt requests "- [YES] ...".
    labels = re.findall(r"^\s*[-*]\s*\[?(YES|NO)\b\]?", reply, re.I | re.M)
    return sum(label.upper() == "YES" for label in labels) / len(labels) if labels else 0.0


def score_task(row, model, client, n):
    from src.verifiers.execution_based import GEN_TEST_PROMPT
    from src.verifiers.execution_free import JUDGE_PROMPT
    from src.verifiers.rubric import RUBRIC_GEN_PROMPT, RUBRIC_CHECK_PROMPT
    from verified_controls import ROOT, image_name, write_json
    task = row["instance_id"]
    samples = ROOT / task / "samples"
    dst = ROOT / task / "judges"
    dst.mkdir(exist_ok=True)
    image = image_name(row)
    issue = row["problem_statement"]
    commit = row["base_commit"]
    for i in range(n):
        patch_file = samples / f"{task}__s{i}.patch"
        if not patch_file.exists():
            continue
        patch = patch_file.read_bytes().decode()
        prefix = dst / f"s{i}"
        score_path = prefix.with_suffix(".json")
        digest = hashlib.sha256(patch.encode()).hexdigest()
        if score_path.exists():
            existing = json.loads(score_path.read_bytes())
            if existing["patch_sha256"] != digest or existing["model"] != model:
                raise ValueError(f"Stale scores for {task} sample {i}")
            if patch.strip():
                reply = json.loads(prefix.with_suffix(".rubric.json").read_bytes())["reply"]
                scores = existing["scores"]
                scores["rubric"] = rubric_score(reply)
                scores["hybrid"] = (scores["exec"] + scores["rubric"]) / 2
                write_json(score_path, existing)
            continue
        args = dict(issue=issue, patch=patch)
        tests = get_reply(client, model, GEN_TEST_PROMPT.format(**args), prefix.with_suffix(".exec.json"))
        block = re.search(r"```python\s*\n(.*?)```", tests["reply"], re.S)
        execution = {"score": 0, "status": "malformed_test_response"}
        if block:
            cmd = ["docker", "run", "--rm", "-i", "--network", "none", "--cpus", "2",
                   "--memory", "4g", "--pids-limit", "256", "-v", str(Path(__file__).resolve())+":/tmp/judge.py:ro",
                   image, "/opt/miniconda3/envs/testbed/bin/python", "/tmp/judge.py", "--inside"]
            result = subprocess.run(cmd, input=json.dumps(dict(base=commit, patch=patch, tests=block[1])).encode(),
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            prefix.with_suffix(".exec.log").write_bytes(result.stdout)
            result.check_returncode()
            verdict = [s[8:] for s in result.stdout.decode(errors="replace").splitlines() if s.startswith("VERDICT ")]
            execution = json.loads(verdict[-1])
        free = rubric = 0.0
        if patch.strip():
            reply = get_reply(client, model, JUDGE_PROMPT.format(**args), prefix.with_suffix(".free.json"))
            parsed = re.search(r"SCORE:\s*(\d+(?:\.\d+)?)", reply["reply"])
            if parsed:
                free = max(0.0, min(1.0, float(parsed[1])))
            snapshot = dst / "base_snapshot.txt"
            if not snapshot.exists():
                snapshot.write_text(base_snapshot(image, commit, issue), encoding="utf8")
            prompt = RUBRIC_GEN_PROMPT.format(issue=issue, repo_snapshot=snapshot.read_text(encoding="utf8"))
            checklist = get_reply(client, model, prompt, dst / "rubric_setup.json")
            judgement = get_reply(client, model, RUBRIC_CHECK_PROMPT.format(**args, rubric=checklist["reply"]),
                                  prefix.with_suffix(".rubric.json"))
            rubric = rubric_score(judgement["reply"])
        write_json(score_path, dict(model=model, patch_sha256=digest, execution=execution,
                   scores=dict(exec=execution["score"], free=free, rubric=rubric,
                               hybrid=(execution["score"]+rubric)/2)))
        print(task, i, "scored", flush=True)


def main():
    import pyarrow.parquet as pq
    from dotenv import load_dotenv
    from openai import OpenAI
    from verified_controls import ROOT
    project = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(project))
    load_dotenv(project / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    ids = {t["instance_id"] for t in json.loads((ROOT/"manifest.json").read_bytes())["tasks"]}
    rows = pq.read_table(ROOT/"verified.parquet", columns=["instance_id","base_commit","problem_statement"]).to_pylist()
    client = OpenAI(timeout=120)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(score_task, row, os.environ["MODEL"], client, args.n)
                   for row in rows if row["instance_id"] in ids]
        for job in futures:
            job.result()


if __name__ == "__main__":
    if "--inside" in sys.argv:
        run_generated_tests()
    else:
        main()
