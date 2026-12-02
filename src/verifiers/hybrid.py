"""V4 混合型验证器：执行型与 rubric 型加权融合。权重是实验超参（E5 可做敏感性分析）。"""
from __future__ import annotations

from .base import Verifier
from ..tasks.loader import Task


class HybridVerifier(Verifier):
    name = "hybrid"

    def __init__(self, exec_verifier: Verifier, rubric_verifier: Verifier, w_exec: float = 0.5):
        self.v_exec = exec_verifier
        self.v_rubric = rubric_verifier
        self.w_exec = w_exec

    def score(self, task: Task, patch: str) -> float:
        return (self.w_exec * self.v_exec.score(task, patch)
                + (1 - self.w_exec) * self.v_rubric.score(task, patch))
