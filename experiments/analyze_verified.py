"""Enumerate every subset of the independent candidates per task."""
from collections import Counter
from itertools import combinations
import hashlib
import json
import os
import re
from statistics import mean

from verified_controls import ROOT, classify_candidate_error, write_json

METHODS = ("exec", "free", "rubric", "hybrid")
N_VALUES = tuple(int(x) for x in os.environ.get("TTS_N_VALUES", "1,2,4").split(","))
PLOT_TITLE = os.environ.get("TTS_PLOT_TITLE", "Qwen3-Coder-Flash on ten Astropy tasks")


def sample_indices(folder, key):
    ids = []
    for path in (folder / "samples").glob(f"{key}__s*.json"):
        m = re.fullmatch(rf"{re.escape(key)}__s(\d+)", path.stem)
        if m:
            ids.append(int(m.group(1)))
    return sorted(ids)


def read(path):
    return json.loads(path.read_bytes())


def analyze():
    tasks = read(ROOT / "manifest.json")["tasks"]
    candidates = {}
    bill = {name: Counter() for name in ("generation", "exec", "free", "rubric", "hybrid_extra")}
    calls = Counter()
    detail = []
    for task in tasks:
        key = task["instance_id"]
        folder = ROOT / key
        judges = folder / "judges"
        group = []
        for i in sample_indices(folder, key):
            prefix = folder / "samples" / f"{key}__s{i}"
            trajectory = read(prefix.with_suffix(".json"))
            label = read(prefix.parent / (prefix.name+"_oracle.json"))
            patch = prefix.with_suffix(".patch").read_bytes()
            if label["status"] == "incomplete_test_run":
                log = (prefix.parent / (prefix.name+"_oracle.log")).read_text(encoding="utf8", errors="replace")
                classify_candidate_error(label, patch.decode(), log)
            # tests_apply_failed = candidate conflicts with the official test patch,
            # which SWE-bench convention counts as unresolved.
            if label["status"] not in ("evaluated", "candidate_apply_failed",
                                       "candidate_syntax_error", "tests_apply_failed"):
                raise RuntimeError(f"Unresolved evaluator status for {prefix}: {label['status']}")
            score = read(judges / f"s{i}.json")
            if score["patch_sha256"] != hashlib.sha256(patch).hexdigest():
                raise ValueError(f"Patch changed for {prefix}")
            if score["model"] != trajectory["model"]:
                raise ValueError(f"Mixed models for {prefix}")
            steps = trajectory["steps"]
            inputs = sum(s["tokens_prompt"] for s in steps)
            outputs = sum(s["tokens_completion"] for s in steps)
            bill["generation"].update(input=inputs, output=outputs)
            calls["generation"] += len(steps)
            group.append(dict(sample=i, resolved=label.get("resolved", False), status=label["status"],
                              empty=not patch.strip(), stop=trajectory["stop_reason"], turns=len(steps),
                              missing_bash_blocks=sum(s["action"] is None for s in steps),
                              input_tokens=inputs, output_tokens=outputs, scores=score["scores"]))
        candidates[key] = group
        for path in judges.glob("*.json"):
            record = read(path)
            if "input_tokens" in record:
                method = "rubric" if path.name == "rubric_setup.json" else path.name.split(".")[-2]
                bill[method].update(input=record["input_tokens"], output=record["output_tokens"])
                calls[method] += 1
        for n in N_VALUES:
            for subset in combinations(group, n):
                winners = {m: max(subset, key=lambda x: (x["scores"][m], -x["sample"])) for m in METHODS}
                detail.append(dict(task=key, n=n, subset=[c["sample"] for c in subset],
                                   oracle=any(c["resolved"] for c in subset),
                                   random=mean(int(c["resolved"]) for c in subset),
                                   winner={m: w["sample"] for m, w in winners.items()},
                                   correct={m: w["resolved"] for m, w in winners.items()}))
    curves = {}
    for n in N_VALUES:
        part = [row for row in detail if row["n"] == n]
        curves[n] = {m: mean(row["correct"][m] for row in part) for m in METHODS}
        curves[n].update({m: mean(row[m] for row in part) for m in ("oracle", "random")})
    if len(set(curves[1].values())) != 1:
        raise AssertionError("All selectors must agree at N=1")
    summary = dict(curves=curves, token_usage=bill, model_calls=calls, candidates=candidates,
                   selection=detail, ties="lowest sample index", n1="exact mean over four singletons")
    ledger = [json.loads(line) for path in ROOT.glob("*/samples/*.usage.jsonl")
              for line in path.read_text(encoding="utf8").splitlines()]
    summary["recorded_rate_limits_after_pacing"] = sum(x["event"] == "rate_limit" for x in ledger)
    summary["cost_scope"] = "Completed trajectories and cached verifier replies; first-batch interrupted calls unavailable."
    write_json(ROOT / "pilot_results.json", summary)
    return summary


def plot(curves):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8.4, 4.6), layout="constrained")
    coincident = {}
    for name in ("oracle", "random", *METHODS):
        points = tuple(100 * curves[n][name] for n in N_VALUES)
        coincident.setdefault(points, []).append(name)
    for (points, names), style in zip(coincident.items(), ("o-", "s--", "^:", "D-.", "v-", "x:")):
        ax.plot(list(N_VALUES), points, style, label=", ".join(names))
    ax.set(xlabel="Candidates per task", ylabel="Resolved tasks (%)", xticks=list(N_VALUES),
           ylim=(-2, 102), title=PLOT_TITLE)
    ax.grid(axis="y", alpha=0.25)
    ax.legend(loc="upper left", ncol=1 if len(coincident) < 4 else 2)
    fig.savefig(ROOT / "scaling.png", dpi=180)
    plt.close(fig)


def report(result):
    groups = result["candidates"]
    pool = [x for group in groups.values() for x in group]
    count = len(pool)
    solved = sum(x["resolved"] for x in pool)
    empty = sum(x["empty"] for x in pool)
    n_tasks = len(groups)
    n_samples = len(next(iter(groups.values()))) if groups else 0
    n_max = max(N_VALUES)
    lines = [
        os.environ.get("TTS_REPORT_TITLE", "# Qwen 在 SWE-bench Verified 上的十题先导实验"), "",
        f"模型为 `{os.environ.get('TTS_MODEL_NAME', 'qwen3-coder-flash-2025-07-28')}`。"
        f"{n_tasks} 道 Astropy 任务各采样 {n_samples} 次，"
        f"共 {count} 条可评测轨迹。{solved} 个候选解决了对应任务，{empty} 个提交为空补丁。",
        "", "## 不同候选数量下的任务解决率", "",
        "| N | 随机选择 | Oracle 上界 | 执行测试 | 模型直评 | 检查清单 | 混合 |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for n, curve in result["curves"].items():
        lines.append("| " + " | ".join([str(n)] + [f"{curve[m]:.1%}" for m in
                     ("random", "oracle", *METHODS)]) + " |")
    lines.extend(["", f"每题枚举大小为 {'、'.join(str(n) for n in N_VALUES)} 的全部候选子集，每题等权。随机基线是均匀选择的期望值。"
                  "四种策略共享候选，平分时取较小采样编号。混合分为执行测试与检查清单分数的算术平均。",
                  "", "## 实测 token 用量", "", "| 阶段 | 已记录调用 | 输入 | 输出 |",
                  "|---|---:|---:|---:|"])
    for stage, name in (("generation","轨迹生成"),("exec","执行测试"),("free","模型直评"),
                        ("rubric","检查清单（含生成清单）"),("hybrid_extra","混合的额外调用")):
        b = result["token_usage"][stage]
        lines.append(f"| {name} | {result['model_calls'][stage]:,} | {b['input']:,} | {b['output']:,} |")
    lines.extend(["", "输入和输出按服务端响应统计。首批 HTTP 429 中断前的部分成功调用未留存用量，"
                  "表中数字涵盖完成轨迹和已缓存的评分，实际账户消耗可能更高。"
                  "混合评分复用了两项已有打分，单独部署该策略需同时承担两项的成本。",
                  "", f"## 各题 {n_max} 选一结果", "",
                  "| Astropy 任务 | 正确候选数 | 执行测试 | 模型直评 | 检查清单 | 混合 |",
                  "|---|---:|---|---|---|---|"])
    for row in result["selection"]:
        if row["n"] == n_max:
            key = row["task"]
            winner_labels = [f"s{row['winner'][m]} {'通过' if row['correct'][m] else '失败'}" for m in METHODS]
            lines.append("| " + " | ".join([key, str(sum(c["resolved"] for c in groups[key]))] + winner_labels) + " |")
    mixed = sum(0 < sum(c["resolved"] for c in group) < len(group) for group in groups.values())
    all_failed = sum(not any(c["resolved"] for c in group) for group in groups.values())
    all_pass = sum(all(c["resolved"] for c in group) for group in groups.values())
    stops = Counter(c["stop"] for c in pool)
    malformed = sum(c["missing_bash_blocks"] for c in pool)
    malformed_traces = sum(c["missing_bash_blocks"] > 0 for c in pool)
    syntax_errors = sum(c["status"] == "candidate_syntax_error" for c in pool)
    lines.extend(["", f"{all_failed} 题的候选全错，{all_pass} 题候选全对，{mixed} 题同时含有正确和错误候选。"
                  f"只有最后一类任务能在 N={n_max} 时区分验证器的选择能力。",
                  "", "按终止原因统计，" + "，".join(f"`{k}` {v} 条" for k, v in stops.most_common()) + "。",
                  f"{malformed_traces} 条轨迹出现过无法解析为 Bash 动作的回复，合计 {malformed} 轮。"
                  f"{syntax_errors} 个候选在被修改的文件中引入语法错误，pytest 无法收集指定用例。"])
    lines += ["", "每个补丁在独立官方镜像内重放，按数据集中指定的目标与回归测试判定。"
              "验证器评分不读取真实标签。执行型为每个候选生成测试；直评和清单对空补丁直接记零。"
              f"本数据集固定取数据文件中的前 {n_tasks} 道 Astropy 任务，单题占 {100/n_tasks:.0f} 个百分点。",
              "", "## 扩大实验的预算依据", ""]
    per_sample = sum(result["token_usage"]["generation"].values()) / count
    lines.append(f"完成一条轨迹平均消耗 {per_sample:,.0f} token。若新题的平均轨迹长度与本批相同，"
                 f"30 题 × 8 次的生成预算约为 {per_sample*240/1e6:.1f}M token，"
                 f"50 题 × 16 次约为 {per_sample*800/1e6:.1f}M token，均需另外计入验证器和中断重跑。")
    lines += ["", "逐候选分数、选择结果和成本见同目录下的 `pilot_results.json`。"]
    (ROOT / "pilot_report.md").write_text("\n".join(lines)+"\n", encoding="utf8")


if __name__ == "__main__":
    results = analyze()
    plot(results["curves"])
    report(results)
    print(json.dumps({k: results[k] for k in ("curves", "token_usage", "model_calls")}, indent=2))
