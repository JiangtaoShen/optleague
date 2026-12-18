"""Writes ../reports/三个agent提示词.md: exactly what each agent receives, taken from a finished round of a run.

  python tools/render_prompts.py RUN ROUND [RUN ROUND ...]      # later rounds only add agents the earlier ones lack
"""
import pathlib
import sys
import tarfile

ROOT = pathlib.Path(__file__).parents[1]
NAMES = {"meta": "Meta-Agent", "problem_generator": "Problem Generator", "algorithm_generator": "Algorithm Generator",
         "problem_generator_repair": "Problem Generator（修复）", "algorithm_generator_repair": "Algorithm Generator（修复）",
         "problem_reflect": "Problem Generator（赛后复盘）", "algorithm_reflect": "Algorithm Generator（赛后复盘）"}

calls, sources = {}, [(run, int(t)) for run, t in zip(sys.argv[1::2], sys.argv[2::2])]
for run, t in sources:
    found = {}
    with tarfile.open(ROOT / "runs" / run / "archive" / f"round_{t:05d}.tar.gz") as tar:
        for m in tar.getmembers():
            parts = m.name.split("/")
            if parts[-1] in ("system.md", "task.md"):
                found.setdefault(parts[1][3:], {})[parts[-1]] = tar.extractfile(m).read().decode().strip()
    calls = found | calls
common = (ROOT / "prompts" / "common.md").read_text(encoding="utf-8").strip()
out = ["# 三个 agent 的完整提示词", "",
       f"取自{'、'.join(f'运行 `{run}` 第 {t} 轮' for run, t in sources)}的存档，原文照录，没有模拟内容。每个 agent 收到的内容 = 共用规则 + 角色与信念"
       "（系统提示，运行中不变）+ 本轮任务（每轮由代码填写）。", "", "## 0. 共用规则（三个 agent 都有）", "", "~~~text", common, "~~~"]
for n, (key, name) in enumerate([x for x in NAMES.items() if x[0] in calls], 1):
    role = calls[key]["system.md"].removeprefix(common).strip()
    out += ["", f"## {n}. {name}", ""]
    if key in ("meta", "problem_generator", "algorithm_generator"):
        out += ["### 角色与信念", "", "~~~text", role, "~~~", ""]
    out += ["### 本轮任务", "", "~~~text", calls[key]["task.md"], "~~~"]
(ROOT.parent / "reports" / "三个agent提示词.md").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
