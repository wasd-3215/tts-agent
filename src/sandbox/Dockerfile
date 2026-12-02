FROM python:3.11-slim

# 沙箱基础环境：pytest 跑测试，git 出 diff，ripgrep 供代码检索
RUN apt-get update && apt-get install -y --no-install-recommends \
    git ripgrep ca-certificates && \
    rm -rf /var/lib/apt/lists/* && \
    pip install --no-cache-dir pytest

WORKDIR /workspace
# 约定：setup 时任务代码拷入 /workspace 并 git init + commit，
# agent 最终 patch 由 `git add -A && git diff --cached` 得到（标准 a/ b/ 路径）。
# 评测在 /eval 副本里跑，避免测试文件污染 diff。
CMD ["sleep", "infinity"]
