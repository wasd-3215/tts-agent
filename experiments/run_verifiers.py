"""E3/E4 入口：对已有候选 patch 跑验证器选择，并与 oracle（真实测试）对比。

用法：
    python experiments/run_verifiers.py --split smoke --methods exec free rubric hybrid
输出：
    results/verifier_results.json   # 每任务每方法：选中下标、分数、是否 oracle-correct
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
load_dotenv()

from src.tasks.loader import load_smoke_tasks            # noqa: E402
from src.verifiers.base import select                     # noqa: E402
from src.verifiers.execution_based import ExecutionVerifier   # noqa: E402
from src.verifiers.execution_free import ExecutionFreeVerifier  # noqa: E402
from src.verifiers.rubric import RubricVerifier           # noqa: E402
from src.verifiers.hybrid import HybridVerifier           # noqa: E402


def oracle_correct(task, patch: str) -> bool:
    """把 patch 打到仓库副本上，跑 ground-truth 测试（E4 的真值来源）。"""
    import shutil
    tmp = Path(tempfile.mkdtemp(prefix="oracle_"))
    shutil.copytree(task.repo_path, tmp, dirs_exist_ok=True)
    if patch.strip():
        (tmp / "cand.patch").write_text(patch)
        subprocess.run(["git", "apply", "cand.patch"], cwd=tmp, capture_output=True)
    shutil.copy(task.test_path, tmp / task.test_path.name)
    r = subprocess.run([sys.executable, "-m", "pytest", task.test_path.name, "-x", "-q"],
                       cwd=tmp, capture_output=True, text=True, timeout=300)
    return r.returncode == 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="smoke")
    ap.add_argument("--methods", nargs="+", default=["exec", "free", "rubric", "hybrid"])
    ap.add_argument("--patches", default="results/patches")
    args = ap.parse_args()

    model = os.environ.get("MODEL", "deepseek-chat")
    v_exec, v_free, v_rubric = (ExecutionVerifier(model), ExecutionFreeVerifier(model),
                                RubricVerifier(model))
    registry = {"exec": v_exec, "free": v_free, "rubric": v_rubric,
                "hybrid": HybridVerifier(v_exec, v_rubric, w_exec=0.5)}

    out = defaultdict(dict)
    for task in load_smoke_tasks():
        patch_files = sorted(Path(args.patches).glob(f"{task.task_id}__s*.patch"))
        if not patch_files:
            continue
        patches = [p.read_text() for p in patch_files]
        oracle = [oracle_correct(task, p) for p in patches]
        out[task.task_id]["oracle"] = oracle
        for name in args.methods:
            idx, score = select(task, patches, registry[name])
            out[task.task_id][name] = {"selected": idx, "score": score,
                                       "correct": oracle[idx]}
        print(f"[{task.task_id}] oracle={sum(oracle)}/{len(oracle)} " +
              " ".join(f"{n}={'OK' if out[task.task_id][n]['correct'] else 'X'}" for n in args.methods))

    Path("results").mkdir(exist_ok=True)
    Path("results/verifier_results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2))
    print("saved -> results/verifier_results.json")


if __name__ == "__main__":
    main()
