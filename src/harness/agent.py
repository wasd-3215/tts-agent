"""Agent loop（Part III 核心）。

单条轨迹：system prompt + issue → 循环 {模型输出 → 解析动作 → 沙箱执行 → 结果回填} → submit/超限。
每一步落盘为 trace JSONL 的一行，供后续失败模式分析（E6）。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

from openai import OpenAI

from .context import ContextManager
from .recovery import LoopGuard, format_tool_error
from ..sandbox.runner import Sandbox
from ..tasks.loader import Task

SYSTEM_PROMPT = """You are a software engineering agent. You work in a sandboxed shell environment
to resolve the given issue. You may run shell commands by wrapping them in a single
bash code block, like:

```bash
<your command here>
```

Rules:
- One command per step. Inspect files before editing.
- Use `cat`, `grep`, `sed`, `python`, `pytest` etc. to explore and modify the repo in /workspace.
- When you believe the issue is fixed, output exactly: SUBMIT
- Do not give up early; if a command fails, read the error and adapt.
"""


@dataclass
class Step:
    turn: int
    action: str
    observation: str
    tokens_prompt: int
    tokens_completion: int
    elapsed: float


@dataclass
class Trajectory:
    task_id: str
    sample_idx: int
    model: str
    steps: list[Step] = field(default_factory=list)
    submitted: bool = False
    final_patch: str = ""
    stop_reason: str = ""

    def save(self, out_dir: Path) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        p = out_dir / f"{self.task_id}__s{self.sample_idx}.json"
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        return p


class CodingAgent:
    def __init__(self, sandbox: Sandbox, model: str, max_turns: int = 30,
                 temperature: float = 1.0, max_tokens_budget: int = 200_000):
        self.sandbox = sandbox
        self.model = model
        self.max_turns = max_turns
        self.temperature = temperature
        self.max_tokens_budget = max_tokens_budget
        self.client = OpenAI()  # reads OPENAI_API_KEY / OPENAI_BASE_URL
        self.ctx = ContextManager()
        self.guard = LoopGuard(repeat_threshold=3)

    def run(self, task: Task, sample_idx: int = 0, trace_dir: Path | None = None) -> Trajectory:
        traj = Trajectory(task_id=task.task_id, sample_idx=sample_idx, model=self.model)
        self.sandbox.setup(task)
        messages = [{"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": f"Resolve this issue in /workspace:\n\n{task.issue}"}]
        total_tokens = 0

        for turn in range(self.max_turns):
            t0 = time.time()
            resp = self.client.chat.completions.create(
                model=self.model, messages=messages, temperature=self.temperature)
            msg = resp.choices[0].message.content or ""
            usage = resp.usage
            total_tokens += (usage.prompt_tokens if usage else 0) + (usage.completion_tokens if usage else 0)

            if msg.strip() == "SUBMIT":
                traj.submitted = True
                traj.stop_reason = "submit"
                traj.steps.append(Step(turn, "SUBMIT", "", usage.prompt_tokens if usage else 0,
                                       usage.completion_tokens if usage else 0, time.time() - t0))
                break

            action = self._extract_bash(msg)
            if action is None:
                obs = format_tool_error("no_bash_block",
                                        "Your reply must contain exactly one ```bash block or SUBMIT.")
            else:
                obs = self.sandbox.exec(action)
                loop_msg = self.guard.check(action)
                if loop_msg == "terminate":
                    traj.stop_reason = "dead_loop"
                    traj.steps.append(Step(turn, action, obs,
                                           usage.prompt_tokens if usage else 0,
                                           usage.completion_tokens if usage else 0,
                                           time.time() - t0))
                    break
                if loop_msg:
                    obs += "\n" + loop_msg

            traj.steps.append(Step(turn, action, obs,
                                   usage.prompt_tokens if usage else 0,
                                   usage.completion_tokens if usage else 0,
                                   time.time() - t0))
            messages = self.ctx.update(messages, msg, obs)

            if total_tokens > self.max_tokens_budget:
                traj.stop_reason = "token_budget"
                break
        else:
            traj.stop_reason = "max_turns"

        traj.final_patch = self.sandbox.diff()
        if trace_dir:
            traj.save(trace_dir)
        return traj

    @staticmethod
    def _extract_bash(text: str) -> str | None:
        if "```bash" not in text:
            return None
        try:
            return text.split("```bash")[1].split("```")[0].strip()
        except IndexError:
            return None
