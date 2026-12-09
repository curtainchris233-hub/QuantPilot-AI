#!/usr/bin/env python3
"""评分档位唯一性闸门（AGENTS 计算口径硬规则 5）。

档位只能在 `frontend/src/lib/scoreBands.ts` 定义。其它页面里出现
`score >= 70`、`timing_score <= 40` 这类比较就是又造了一张分界表，
同一支股票在不同页面会被判成不同等级。

历史遗留登记为只减不增的基线。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "scripts" / "score_bands_baseline.json"
SCAN = ROOT / "frontend" / "src"
ALLOWED = {"frontend/src/lib/scoreBands.ts"}
PATTERN = re.compile(r"\b(score|composite|investment_score|timing_score|risk_score)\s*(>=|<=|>|<)\s*\d{2,3}\b")


def scan() -> dict[str, int]:
    counts: dict[str, int] = {}
    for path in SCAN.rglob("*"):
        if path.suffix not in (".ts", ".tsx") or not path.is_file():
            continue
        try:
            rel = path.relative_to(ROOT).as_posix()
        except ValueError:
            # 测试会把 SCAN 指向临时目录；此时用绝对路径标识即可。
            rel = path.as_posix()
        if rel in ALLOWED or "__tests__" in rel:
            continue
        hits = len(PATTERN.findall(path.read_text(encoding="utf-8", errors="ignore")))
        if hits:
            counts[rel] = hits
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="评分档位唯一性闸门")
    parser.add_argument("--bootstrap", action="store_true")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    current = scan()
    if args.bootstrap:
        BASELINE.write_text(json.dumps(dict(sorted(current.items())), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"基线已建立：{len(current)} 个文件、{sum(current.values())} 处内联分界")
        return 0
    baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    problems = []
    for path, hits in sorted(current.items()):
        allowed = int(baseline.get(path, 0))
        if path not in baseline:
            problems.append(f"新增内联分界：{path}（{hits} 处）→ 应改用 src/lib/scoreBands.ts")
        elif hits > allowed:
            problems.append(f"内联分界变多：{path} {allowed} → {hits}")
    if problems:
        print("评分档位唯一性校验未通过：")
        for item in problems:
            print("  ! " + item)
        return 1
    print(f"评分档位校验通过：{len(current)} 个历史文件、{sum(current.values())} 处；基线只减不增。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
