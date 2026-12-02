"""V3 Rubric 型验证器（Agentic Rubrics 思路）：先生成检查清单，再逐条核对。"""
from __future__ import annotations

import re

from openai import OpenAI

from .base import Verifier
from ..tasks.loader import Task

RUBRIC_GEN_PROMPT = """Read the issue and the repository files below, then write a checklist of
5-8 concrete, independently verifiable requirements that a correct fix must satisfy
(e.g. "handles empty input", "does not change behavior X"). One requirement per line,
prefixed with '-'.

ISSUE:
{issue}

REPO FILES:
{repo_snapshot}"""

RUBRIC_CHECK_PROMPT = """You are checking a candidate patch against a requirements checklist.
For EACH requirement, answer YES (satisfied) or NO (not satisfied / cannot tell).

ISSUE:
{issue}

CANDIDATE PATCH:
{patch}

CHECKLIST:
{rubric}

Reply in the exact format:
- [YES|NO] <requirement text>
(one line per requirement, in the same order)"""


class RubricVerifier(Verifier):
    name = "rubric"

    def __init__(self, model: str, max_repo_chars: int = 8000):
        self.model = model
        self.client = OpenAI()
        self.max_repo_chars = max_repo_chars

    def _gen_rubric(self, task: Task) -> str:
        snapshot = "\n\n".join(
            f"# {p.name}\n{p.read_text(errors='replace')}"
            for p in sorted(task.repo_path.rglob("*.py")))[: self.max_repo_chars]
        resp = self.client.chat.completions.create(
            model=self.model, temperature=0,
            messages=[{"role": "user", "content": RUBRIC_GEN_PROMPT.format(
                issue=task.issue, repo_snapshot=snapshot)}])
        return resp.choices[0].message.content or ""

    def score(self, task: Task, patch: str) -> float:
        if not patch.strip():
            return 0.0
        rubric = self._gen_rubric(task)
        resp = self.client.chat.completions.create(
            model=self.model, temperature=0,
            messages=[{"role": "user", "content": RUBRIC_CHECK_PROMPT.format(
                issue=task.issue, patch=patch, rubric=rubric)}])
        verdicts = re.findall(r"-\s*\[(YES|NO)\]", resp.choices[0].message.content or "", re.I)
        if not verdicts:
            return 0.0
        return sum(1 for v in verdicts if v.upper() == "YES") / len(verdicts)
