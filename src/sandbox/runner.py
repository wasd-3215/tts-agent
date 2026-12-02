"""沙箱执行后端。

- LocalSandbox：本地子进程（优先用 bash，兼容 Windows 开发机），供 smoke 集快速开发。
- DockerSandbox：每任务独立容器，SWE-bench 阶段的默认后端（需先启动 Docker Desktop）。

统一接口：setup(task) / exec(cmd) / diff() / eval(task) -> bool（跑 Fail-to-Pass 测试）。
工作区在 setup 时初始化为 git 仓库，diff() 即标准 a/ b/ 相对路径 patch，
可直接被 verifiers 里的 `git apply` 使用。
"""
from __future__ import annotations

import shutil
import sys
import subprocess
import tempfile
from pathlib import Path

from ..tasks.loader import Task

EXEC_TIMEOUT = 60  # 单条命令最长执行秒数


def _run_shell(cmd: str, cwd: Path, timeout: int = EXEC_TIMEOUT) -> str:
    """优先走 bash（Linux/macOS/Windows Git Bash 均可），退化为系统默认 shell。"""
    bash = shutil.which("bash")
    argv = [bash, "-c", cmd] if bash else cmd
    try:
        r = subprocess.run(argv, shell=bash is None, cwd=cwd, capture_output=True,
                           text=True, timeout=timeout)
        out = (r.stdout + r.stderr).strip()
        return f"[exit={r.returncode}]\n{out}" if out else f"[exit={r.returncode}]"
    except subprocess.TimeoutExpired:
        return f"[TOOL_ERROR type=timeout] command exceeded {timeout}s"


class LocalSandbox:
    def __init__(self):
        self.workdir = Path(tempfile.mkdtemp(prefix="tts_agent_"))

    def setup(self, task: Task) -> None:
        shutil.rmtree(self.workdir, ignore_errors=True)
        shutil.copytree(task.repo_path, self.workdir)
        for c in ("init -q", "add -A", "-c user.email=agent@local -c user.name=agent commit -qm init"):
            subprocess.run(["git"] + c.split(), cwd=self.workdir, capture_output=True)

    def exec(self, cmd: str) -> str:
        return _run_shell(cmd, self.workdir)

    def diff(self) -> str:
        subprocess.run(["git", "add", "-A"], cwd=self.workdir, capture_output=True)
        r = subprocess.run(["git", "diff", "--cached"], cwd=self.workdir,
                           capture_output=True, text=True)
        return r.stdout

    def eval(self, task: Task) -> bool:
        """把工作区拷到独立目录跑 ground-truth 测试，避免测试文件污染 diff。"""
        tmp = Path(tempfile.mkdtemp(prefix="tts_eval_"))
        shutil.copytree(self.workdir, tmp, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".git"))
        shutil.copy(task.test_path, tmp / task.test_path.name)
        r = subprocess.run([sys.executable, "-m", "pytest", task.test_path.name, "-x", "-q"],
                           cwd=tmp, capture_output=True, text=True, timeout=300)
        return r.returncode == 0


class DockerSandbox:
    IMAGE = "tts-agent-sandbox"

    def __init__(self, docker_client=None):
        import docker
        self.client = docker_client or docker.from_env()
        self.container = None

    @classmethod
    def build_image(cls, dockerfile_dir: Path) -> None:
        import docker
        docker.from_env().images.build(path=str(dockerfile_dir), tag=cls.IMAGE)

    def setup(self, task: Task) -> None:
        self.down()
        self.container = self.client.containers.run(
            self.IMAGE, command="sleep infinity", detach=True, working_dir="/workspace",
            mem_limit="2g", nano_cpus=1_000_000_000, network_mode="none")
        subprocess.run(["docker", "cp", f"{task.repo_path}/.", f"{self.container.id}:/workspace"], check=True)
        self.exec("git init -q && git add -A && git -c user.email=agent@local -c user.name=agent commit -qm init")

    def exec(self, cmd: str) -> str:
        r = self.container.exec_run(["bash", "-c", cmd], workdir="/workspace", demux=True)
        out = ((r.output[0] or b"") + (r.output[1] or b"")).decode(errors="replace").strip()
        return f"[exit={r.exit_code}]\n{out}" if out else f"[exit={r.exit_code}]"

    def diff(self) -> str:
        self.exec("git add -A")
        r = self.container.exec_run(["git", "diff", "--cached"], workdir="/workspace")
        return r.output.decode(errors="replace")

    def eval(self, task: Task) -> bool:
        self.exec("mkdir -p /eval && cp -r /workspace/. /eval/ && rm -rf /eval/.git")
        subprocess.run(["docker", "cp", str(task.test_path), f"{self.container.id}:/eval/"], check=True)
        r = self.container.exec_run([sys.executable, "-m", "pytest", task.test_path.name, "-x", "-q"],
                                    workdir="/eval")
        return r.exit_code == 0

    def down(self) -> None:
        if self.container is not None:
            self.container.remove(force=True)
            self.container = None


# agent.py 类型标注用的统一别名
Sandbox = LocalSandbox | DockerSandbox
