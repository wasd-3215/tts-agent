"""V1 执行型验证器：生成测试 → 沙箱跑 → 按通过率打分。"""
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

from openai import OpenAI

from .base import Verifier
from ..tasks.loader import Task

GEN_TEST_PROMPT = """You are verifying a candidate fix for the issue below.

ISSUE:
{issue}

CANDIDATE PATCH:
{patch}

Write 3-5 pytest test functions that check whether the patched code correctly resolves
the issue (including edge cases). Test the public behavior, not internal functions.
Output ONLY a python test file in a single ```python block."""


class ExecutionVerifier(Verifier):
    name = "exec"

    def __init__(self, model: str):
        self.model = model
        self.client = OpenAI()

    def score(self, task: Task, patch: str) -> float:
        resp = self.client.chat.completions.create(
            model=self.model, temperature=0,
            messages=[{"role": "user", "content": GEN_TEST_PROMPT.format(issue=task.issue, patch=patch)}])
        text = resp.choices[0].message.content or ""
        m = re.search(r"```python\n(.*?)```", text, re.S)
        if not m:
            return 0.0

        # 在打了 patch 的代码副本上跑生成的测试
        tmp = Path(tempfile.mkdtemp(prefix="v1_"))
        _apply_patch_copy(task.repo_path, tmp, patch)
        test_file = tmp / "gen_tests.py"
        test_file.write_text(m.group(1))
        import subprocess
        r = subprocess.run([sys.executable, "-m", "pytest", "gen_tests.py", "-q", "--tb=no"],
                           cwd=tmp, capture_output=True, text=True, timeout=300)
        passed, failed = _parse_pytest_summary(r.stdout)
        total = passed + failed
        return passed / total if total else 0.0


def _apply_patch_copy(repo: Path, dest: Path, patch: str) -> None:
    import shutil
    import subprocess
    shutil.copytree(repo, dest, dirs_exist_ok=True)
    (dest / "candidate.patch").write_text(patch)
    subprocess.run(["git", "apply", "candidate.patch"], cwd=dest,
                   capture_output=True, text=True)


def _parse_pytest_summary(out: str) -> tuple[int, int]:
    passed = sum(int(x) for x in re.findall(r"(\d+) passed", out))
    failed = sum(int(x) for x in re.findall(r"(\d+) failed", out))
    return passed, failed
