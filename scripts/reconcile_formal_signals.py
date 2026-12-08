#!/usr/bin/env python3
"""把"正式信号分级"与"服务端策略评级"对齐的一次性对账脚本（Phase 0）。

背景：历史版本表里的 `verdict` 可能来自客户端写入或旧口径；审计发现 10 个
"PASS" 版本里有 9 个的独立保留区 Sharpe 为负，却仍在产出 FORMAL 信号。
本脚本用服务端 `engine.strategy_verdict` 重新评级，并把不合格版本产出的
历史正式信号降级为 RESEARCH_OBSERVE。

默认 dry-run，只打印将发生的变化；加 `--apply` 才写库。
不会删除任何行，只更新 verdict / verdict_summary_zh / classification。

用法：
    cd backend && .venv/bin/python ../scripts/reconcile_formal_signals.py            # 预览
    cd backend && .venv/bin/python ../scripts/reconcile_formal_signals.py --apply    # 执行
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/backend")

import database  # noqa: E402
from engine.strategy_verdict import evaluate_version_row  # noqa: E402
from models.engine_models import EngineDeployment, EngineFormalSignal, EngineStrategyVersion  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile formal signal classification with server-side verdicts")
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    args = parser.parse_args()

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        versions = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.is_archived.is_(False)).all()
        changes = []
        for ver in versions:
            evidence = evaluate_version_row(ver)
            new_verdict = evidence["verdict"]
            eligible = evidence["formal_eligible"]
            formal_signals = (
                db.query(EngineFormalSignal)
                .filter(EngineFormalSignal.version_id == ver.id, EngineFormalSignal.classification == "FORMAL")
                .count()
            )
            deployments = db.query(EngineDeployment).filter(EngineDeployment.version_id == ver.id).count()
            if ver.verdict != new_verdict or not eligible:
                changes.append(
                    {
                        "version_id": ver.id,
                        "name_zh": ver.name_zh,
                        "stored_verdict": ver.verdict,
                        "server_verdict": new_verdict,
                        "formal_eligible": eligible,
                        "deployments": deployments,
                        "formal_signals_to_downgrade": formal_signals if not eligible else 0,
                        "summary_zh": evidence["summary_zh"],
                        "row": ver,
                    }
                )

        print(f"扫描 {len(versions)} 个未归档策略版本，发现 {len(changes)} 个需要对齐：\n")
        total_downgrade = 0
        for ch in changes:
            total_downgrade += ch["formal_signals_to_downgrade"]
            print(
                f"[{ch['version_id']}] {ch['name_zh']}\n"
                f"    库里评级 {ch['stored_verdict']} -> 服务端 {ch['server_verdict']}"
                f"（正式准入：{'是' if ch['formal_eligible'] else '否'}）\n"
                f"    关联部署 {ch['deployments']} 个，待降级正式信号 {ch['formal_signals_to_downgrade']} 条\n"
                f"    理由：{ch['summary_zh']}"
            )
        print(f"\n合计待降级正式信号：{total_downgrade} 条")

        if not args.apply:
            print("\n[dry-run] 未写入。确认无误后加 --apply 执行。")
            return 0

        for ch in changes:
            ver = ch["row"]
            ver.verdict = ch["server_verdict"]
            ver.verdict_summary_zh = ch["summary_zh"]
            if not ch["formal_eligible"]:
                (
                    db.query(EngineFormalSignal)
                    .filter(
                        EngineFormalSignal.version_id == ver.id,
                        EngineFormalSignal.classification == "FORMAL",
                    )
                    .update(
                        {
                            EngineFormalSignal.classification: "RESEARCH_OBSERVE",
                            EngineFormalSignal.reason_zh: EngineFormalSignal.reason_zh,
                        },
                        synchronize_session=False,
                    )
                )
        db.commit()
        print(f"\n[applied] 已更新 {len(changes)} 个版本评级，降级 {total_downgrade} 条正式信号。")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
