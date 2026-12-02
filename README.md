# TTS-Agent

DASE7506 Final Project — Test-Time Scaling for Coding Agents: A Comparative Study of Verifier Strategies.

在自研 coding agent harness 上，研究 best-of-N 采样 + 不同验证器策略（execution-based / execution-free / rubric / hybrid）的推理时扩展效果。对应课程 Part III（Agents）× Part II（Reasoning）。

## 目录结构

```
tts-agent/
├── src/
│   ├── harness/        # Part III：agent loop、工具、上下文管理、错误恢复/防死循环
│   ├── sandbox/        # Docker 沙箱 + 本地执行后端
│   ├── verifiers/      # Part II：采样选择（V1-V4 验证器）
│   └── tasks/          # 任务加载（smoke / SWE-bench 子集）
├── tasks_data/smoke/   # 手写冒烟任务集（开发调试用，不花 API 钱）
├── experiments/        # 实验入口脚本（采样、验证、分析）
├── traces/             # 轨迹落盘（JSONL）
└── results/            # 实验结果与图表
```

## Quickstart

```bash
pip install -r requirements.txt
cp .env.example .env   # 填入 API key / base url / model

# 验证冒烟任务集本身是正确的（buggy 版应失败，fixed 版应通过）
python experiments/validate_smoke.py

# 在冒烟集上跑单条轨迹（agent 基线，E1 的开发版）
python experiments/run_sampling.py --split smoke --n 1

# best-of-N 采样（E2）
python experiments/run_sampling.py --split smoke --n 16

# 跑验证器选择（E3）
python experiments/run_verifiers.py --split smoke --methods exec free rubric hybrid
```

## SWE-bench Verified 先导实验

从 `tts-agent` 目录运行。十题清单固定为数据文件中最先出现的十道 Astropy 任务。
复现需要 Linux Docker 引擎、Python 和 pyarrow。下面是本机 PowerShell 命令。

```powershell
New-Item -ItemType Directory -Force results/verified_pilot | Out-Null
curl.exe -fLsS -o results/verified_pilot/verified.parquet https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified/resolve/c104f840cc67f8b6eec6f759ebc8b2693d585d4a/data/test-00000-of-00001.parquet
.\.venv\Scripts\python.exe experiments/verified_controls.py
```

加 `--limit 1` 只执行首题，加 `--summary-only` 从磁盘结果重建摘要。已通过的对照会跳过。
实验在各题官方镜像内检出基准提交，分别运行原始版本、参考修复和格式无效的补丁。
前两组均注入数据集的测试补丁，并用 pytest 运行指定标签所在文件。结果按数据集列出的
FAIL_TO_PASS 与 PASS_TO_PASS 清单逐项核对，完整测试文件的退出码另行保存。
结果与原始日志位于 `results/verified_pilot/<instance_id>/`。该流程使用项目自写的逐项判定器。

在 `.env` 中配置模型之后，运行以下命令生成 40 条独立轨迹。每个样本在新的断网容器中
开始，补丁在另一个容器里独立评测。轨迹、补丁和逐项结果保存在每题的 `samples` 目录。

```powershell
.\.venv\Scripts\python.exe experiments/sample_verified.py --n 4
```

采样支持 `--workers 4`。同一进程共享请求节流，遇到临时 HTTP 429 时保留当前轨迹并重试该轮请求。
占用多个终端同时写同一批次可能重复计费。验证器按题缓存生成的清单和各候选评分。以下命令从
已落盘的候选生成逐项选择结果、不同 N 的成功率曲线和 token 表。分析需要 Matplotlib。

```powershell
.\.venv\Scripts\python.exe experiments/judge_verified.py --workers 1
python experiments/analyze_verified.py
```

结果在 `results/verified_pilot/pilot_report.md`、`pilot_results.json` 和 `scaling.png`。
逐候选模型回复和生成测试的日志在每题的 `judges` 目录。执行型验证器在另一个断网容器中
运行自己的测试，不注入真实测试。直接评分、检查清单和混合策略共享同一批候选。

## 上游项目与计划

- `../mini-swe-agent/`：SWE-agent 官方最小实现（只读参考，不要修改）
- `../project_plan.md`：完整项目计划书（RQ、实验矩阵、时间线）
