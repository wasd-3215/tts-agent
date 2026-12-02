"""验证器基类与选择逻辑（Part II 核心：sampling and search with verifiers）。

四种策略（对应计划书 4.2 节）：
- V1 ExecutionVerifier：为候选 patch 生成测试 → 沙箱执行 → 通过数作为分数
- V2 ExecutionFreeVerifier：LLM 阅读 issue+diff 直接打分
- V3 RubricVerifier：先生成代码库专属检查清单，再逐条核对（Agentic Rubrics, ACL 2026）
- V4 HybridVerifier：V1 与 V3 加权融合

每个验证器实现 score(task, patch) -> float；select() 统一做 best-of-N 选择。
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..tasks.loader import Task


class Verifier(ABC):
    name: str = "base"

    @abstractmethod
    def score(self, task: Task, patch: str) -> float:
        """给候选 patch 打 0-1 分；越高越好。"""


def select(task: Task, patches: list[str], verifier: Verifier) -> tuple[int, float]:
    """返回 (最优 patch 下标, 其分数)。分数并列时取下标最小的，保证可复现。"""
    scores = [verifier.score(task, p) for p in patches]
    best = max(range(len(scores)), key=lambda i: (scores[i], -i))
    return best, scores[best]
