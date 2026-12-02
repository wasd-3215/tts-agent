"""任务加载。

smoke 任务目录约定：
tasks_data/smoke/<task_id>/
├── task.json      # {"task_id", "issue"}
├── repo/          # 带 bug 的初始代码（agent 可见）
├── repo_fixed/    # 参考修复（仅 validate_smoke 用，agent 不可见）
└── test_task.py   # Fail-to-Pass 测试（评测时才注入，agent 不可见）
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

SMOKE_ROOT = Path(__file__).resolve().parents[2] / "tasks_data" / "smoke"


@dataclass
class Task:
    task_id: str
    issue: str
    repo_path: Path
    test_path: Path
    repo_fixed_path: Path | None = None


def load_smoke_tasks(root: Path = SMOKE_ROOT) -> list[Task]:
    tasks = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        meta = json.loads((d / "task.json").read_text(encoding="utf-8"))
        tasks.append(Task(task_id=meta["task_id"], issue=meta["issue"],
                          repo_path=d / "repo", test_path=d / "test_task.py",
                          repo_fixed_path=d / "repo_fixed"))
    return tasks


def load_swebench_subset(path: Path) -> list[Task]:
    """Week 1 里程碑：从 SWE-bench Verified 抽 30-50 题，落成同一 Task 接口。
    每题需要官方镜像环境（DockerSandbox），repo_path 指向本地缓存的仓库快照。
    TODO: 用 swebench 官方包按 instance_id 拉取并缓存。
    """
    raise NotImplementedError("Week 1 milestone: wire up SWE-bench Verified subset")
