"""Sample independently in Verified images, then replay each patch in a fresh evaluator."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pyarrow.parquet as pq
from dotenv import load_dotenv
from openai import RateLimitError

from verified_controls import ROOT, CONTROLS, accepted, evaluate, image_name

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from src.harness.agent import CodingAgent


class PacedCompletions:
    """Share cooldown across workers and retry the same messages after throttling."""
    lock = threading.Lock()
    next_time = 0.0
    gap = 1.0

    def __init__(self, completions, ledger):
        self.completions = completions
        self.ledger = ledger

    def create(self, **kwargs):
        cls = type(self)
        for attempt in range(12):
            while True:
                with cls.lock:
                    delay = cls.next_time - time.monotonic()
                    if delay <= 0:
                        cls.next_time = time.monotonic() + cls.gap
                        break
                time.sleep(delay)
            try:
                r = self.completions.create(**kwargs)
            except RateLimitError as e:
                if "quota" in str(e).lower() or attempt == 11:
                    raise
                with cls.lock:
                    cls.gap = min(8.0, cls.gap * 1.4)
                    cls.next_time = max(cls.next_time, time.monotonic() + min(60, 8 * (attempt+1)))
                self.log(dict(event="rate_limit", attempt=attempt+1))
                continue
            with cls.lock:
                cls.gap = max(1.0, cls.gap * 0.98)
            self.log(dict(event="response", input_tokens=r.usage.prompt_tokens if r.usage else 0,
                          output_tokens=r.usage.completion_tokens if r.usage else 0))
            return r

    def log(self, record):
        with self.ledger.open("a", encoding="utf8") as f:
            f.write(json.dumps(record)+"\n")


class VerifiedSandbox:
    def __init__(self, row):
        self.image = image_name(row)
        self.commit = row["base_commit"]
        self.container = None

    def setup(self, task):
        self.container = subprocess.check_output([
            "docker", "run", "--rm", "-d", "--network", "none", "--cpus", "2",
            "--memory", "4g", "--pids-limit", "256", self.image, "sleep", "infinity",
        ], text=True).strip()
        subprocess.run(["docker", "exec", self.container, "git", "-C", "/testbed",
                        "checkout", "--quiet", "--detach", self.commit], check=True)
        subprocess.run(["docker", "exec", self.container, "ln", "-s", "/testbed", "/workspace"],
                       check=True)

    def exec(self, cmd):
        result = subprocess.run([
            "docker", "exec", "-w", "/workspace", self.container, "timeout", "-k", "5", "60",
            "bash", "-c", "export PATH=/opt/miniconda3/envs/testbed/bin:$PATH\n" + cmd,
        ], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return f"[exit={result.returncode}]\n" + result.stdout.decode(errors="replace")

    def diff(self):
        prefix = ["docker", "exec", "-w", "/testbed", self.container, "git"]
        subprocess.run([*prefix, "add", "-A"], check=True)
        return subprocess.check_output([*prefix, "diff", "--binary", "--cached", self.commit]).decode()

    def close(self):
        if self.container:
            subprocess.run(["docker", "rm", "-f", self.container], check=True,
                           stdout=subprocess.DEVNULL)


def sample_one(row, model, i):
    task_id = row["instance_id"]
    task_root = ROOT / task_id
    for name in CONTROLS:
        control = task_root / (name + ".json")
        if not control.exists() or not accepted(name, json.loads(control.read_text())):
            raise RuntimeError(f"Missing successful {name} control for {task_id}.\n")
    # Restrict the agent input to the public issue and the base repository.
    task = SimpleNamespace(task_id=task_id, issue=row["problem_statement"])
    directory = task_root / "samples"
    directory.mkdir(exist_ok=True)
    label = f"{task_id}__s{i}"
    trace = directory / (label + ".json")
    patch_file = directory / (label + ".patch")
    if not trace.exists():
        sandbox = VerifiedSandbox(row)
        try:
            agent = CodingAgent(sandbox, model)
            agent.client.chat.completions = PacedCompletions(agent.client.chat.completions,
                                                             directory / (label+".usage.jsonl"))
            agent.run(task, i, directory)
        finally:
            sandbox.close()
    trajectory = json.loads(trace.read_text(encoding="utf-8"))
    if trajectory["model"] != model:
        raise RuntimeError(f"Existing trace uses a different model: {trace}\n")
    patch = trajectory["final_patch"]
    patch_file.write_bytes(patch.encode())
    report = directory / (label + "_oracle.json")
    if report.exists():
        previous = json.loads(report.read_text(encoding="utf-8"))
        if previous["status"] in ("evaluated", "candidate_apply_failed", "candidate_syntax_error"):
            return
    result = evaluate(row, patch, directory, label + "_oracle")
    print(label, result["status"], flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, choices=range(1, 17), default=4)
    ap.add_argument("--limit", type=int, choices=range(1, 21), default=10)
    ap.add_argument("--workers", type=int, choices=range(1, 11), default=1)
    ap.add_argument("--model", default=None, help="Override MODEL from .env")
    args = ap.parse_args()
    load_dotenv(PROJECT / ".env")
    model = args.model or os.getenv("MODEL")
    if not model or not os.getenv("OPENAI_API_KEY"):
        ap.exit(2, "Configure MODEL and OPENAI_API_KEY before sampling.\n")
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    rows = {r["instance_id"]: r for r in pq.read_table(ROOT / "verified.parquet").to_pylist()}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = [pool.submit(sample_one, rows[meta["instance_id"]], model, i)
                for i in range(args.n) for meta in manifest["tasks"][:args.limit]]
        for job in as_completed(jobs):
            try:
                job.result()
            except Exception:
                for pending in jobs:
                    pending.cancel()
                raise


if __name__ == "__main__":
    main()
