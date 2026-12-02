"""冒烟集自检：每个任务的 buggy 版必须 FAIL，repo_fixed 版必须 PASS。
跑实验前先跑这个，保证评测信号本身可信（呼应 BenchGuard 的教训）。

    python experiments/validate_smoke.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.tasks.loader import load_smoke_tasks  # noqa: E402


def run_tests(repo: Path, test_file: Path) -> bool:
    tmp = Path(tempfile.mkdtemp(prefix="smoke_check_"))
    shutil.copytree(repo, tmp, dirs_exist_ok=True)
    shutil.copy(test_file, tmp / test_file.name)
    r = subprocess.run([sys.executable, "-m", "pytest", test_file.name, "-q", "--tb=short"],
                       cwd=tmp, capture_output=True, text=True, timeout=120)
    return r.returncode == 0


def main() -> None:
    ok = True
    for t in load_smoke_tasks():
        buggy_passes = run_tests(t.repo_path, t.test_path)
        fixed_passes = run_tests(t.repo_fixed_path, t.test_path) if t.repo_fixed_path else None
        status = "OK" if (not buggy_passes and fixed_passes) else "BROKEN"
        if status == "BROKEN":
            ok = False
        print(f"[{status}] {t.task_id}: buggy_fails={not buggy_passes}, fixed_passes={fixed_passes}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
