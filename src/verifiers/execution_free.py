"""V2 非执行型验证器：LLM 阅读 issue + patch 直接打分。"""
from __future__ import annotations

import re

from openai import OpenAI

from .base import Verifier
from ..tasks.loader import Task

JUDGE_PROMPT = """You are a strict code reviewer. Score the candidate patch on how likely it
correctly resolves the issue, from 0.0 (wrong/irrelevant) to 1.0 (confidently correct).
Consider: does it address the root cause? Edge cases? Does it break existing behavior?

ISSUE:
{issue}

CANDIDATE PATCH:
{patch}

Reply with exactly one line: SCORE: <float>"""


class ExecutionFreeVerifier(Verifier):
    name = "free"

    def __init__(self, model: str):
        self.model = model
        self.client = OpenAI()

    def score(self, task: Task, patch: str) -> float:
        if not patch.strip():
            return 0.0
        resp = self.client.chat.completions.create(
            model=self.model, temperature=0,
            messages=[{"role": "user", "content": JUDGE_PROMPT.format(issue=task.issue, patch=patch)}])
        m = re.search(r"SCORE:\s*([0-9.]+)", resp.choices[0].message.content or "")
        return min(max(float(m.group(1)), 0.0), 1.0) if m else 0.0
