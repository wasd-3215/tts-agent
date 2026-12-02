"""E1/E2 入口：对任务集跑 best-of-N 采样，轨迹与 patch 落盘。

用法：
    python experiments/run_sampling.py --split smoke --n 16 --out traces/
输出：
    traces/<task_id>__s<i>.json     轨迹
    results/patches/<task_id>__s<i>.patch  候选 patch（验证器阶段的输入）
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
load_dotenv()

from src.harness.agent import CodingAgent          # noqa: E402
from src.sandbox.runner import LocalSandbox        # noqa: E402
from src.tasks.loader import load_smoke_tasks      # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="smoke", choices=["smoke"])
    ap.add_argument("--n", type=int, default=1, help="每任务采样轨迹数（E2 用 16）")
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--temperature", type=float, default=1.0)
    ap.add_argument("--out", default="traces")
    args = ap.parse_args()

    tasks = load_smoke_tasks()
    model = os.environ.get("MODEL", "deepseek-chat")
    trace_dir = Path(args.out)
    patch_dir = Path("results/patches")
    patch_dir.mkdir(parents=True, exist_ok=True)

    for task in tasks:
        for i in range(args.n):
            patch_path = patch_dir / f"{task.task_id}__s{i}.patch"
            if patch_path.exists():          # 断点续跑
                print(f"[skip] {patch_path} exists")
                continue
            agent = CodingAgent(LocalSandbox(), model=model,
                                max_turns=args.max_turns, temperature=args.temperature)
            traj = agent.run(task, sample_idx=i, trace_dir=trace_dir)
            patch_path.write_text(traj.final_patch)
            resolved = agent.sandbox.eval(task)
            print(f"[{task.task_id} s{i}] stop={traj.stop_reason} "
                  f"turns={len(traj.steps)} resolved={resolved}")


if __name__ == "__main__":
    main()
