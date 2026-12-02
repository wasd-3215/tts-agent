"""错误恢复与防死循环（工程亮点，呼应 E6 失败模式分析）。

- LoopGuard：同一动作出现 threshold 次 → 注入反思提示；再次出现 → 判定死循环终止轨迹。
- format_tool_error：结构化错误回传，降低模型误读 stderr 的概率。
"""
from __future__ import annotations

from collections import Counter


class LoopGuard:
    def __init__(self, repeat_threshold: int = 3):
        self.threshold = repeat_threshold
        self.history: Counter[str] = Counter()
        self.warned: set[str] = set()

    def check(self, action: str) -> str | None:
        """返回 None=正常 / str=注入提示 / 'terminate'=终止。"""
        self.history[action] += 1
        count = self.history[action]
        if count >= self.threshold + 1 and action in self.warned:
            return "terminate"
        if count >= self.threshold:
            self.warned.add(action)
            return ("SYSTEM WARNING: You have run this exact command "
                    f"{count} times with the same result. Stop and reconsider: "
                    "inspect different files, or try a different approach.")
        return None


def format_tool_error(kind: str, detail: str) -> str:
    return f"[TOOL_ERROR type={kind}]\n{detail}\nFix the issue and try a different command."
