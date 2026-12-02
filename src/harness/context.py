"""上下文管理：三级压缩（报告 4.1 节）。

L1 工具输出截断 → L2 旧轮次折叠为摘要占位 → L3 关键状态保留（issue + 最近 k 轮原文）。
Week 1 先实现 L1/L3 的朴素版，L2 的 LLM 摘要留到 Week 2 按实验需要再加。
"""
from __future__ import annotations

MAX_OBS_CHARS = 4000        # L1：单次工具输出最多回填这么多字符
KEEP_RECENT_TURNS = 6       # L3：最近 k 轮保留原文
FOLDED_PLACEHOLDER = "[earlier turns folded: {n} steps, last action was `{action}`]"


class ContextManager:
    def update(self, messages: list[dict], assistant_msg: str, observation: str) -> list[dict]:
        obs = observation[:MAX_OBS_CHARS]
        if len(observation) > MAX_OBS_CHARS:
            obs += f"\n... [truncated {len(observation) - MAX_OBS_CHARS} chars]"

        messages = messages + [{"role": "assistant", "content": assistant_msg},
                               {"role": "user", "content": obs}]

        # L3：只保留 system + 首条 issue + 最近 KEEP_RECENT_TURNS*2 条消息，中间折叠
        head, tail = messages[:2], messages[2:]
        if len(tail) > KEEP_RECENT_TURNS * 2:
            fold = tail[:-KEEP_RECENT_TURNS * 2]
            n_steps = sum(1 for m in fold if m["role"] == "assistant")
            last_action = next((m["content"][:80] for m in reversed(fold) if m["role"] == "assistant"), "?")
            tail = [{"role": "user", "content": FOLDED_PLACEHOLDER.format(n=n_steps, action=last_action)}
                    ] + tail[-KEEP_RECENT_TURNS * 2:]
        return head + tail
