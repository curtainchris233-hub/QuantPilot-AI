"""QuantPilot 唯一量化计算核心（quant_core）。

设计目标：**同一份计算只存在一处实现，所有入口共用它。**

    行情数据 → 数据质量校验 → 指标/因子 → 市场状态 → 策略决策 → 交易信号
    → 组合分配 → 风险校验 → 模拟执行 → 交易账本 → 绩效分析

模块清单：
- `quant_core.indicators`：唯一指标真源（严格因果、预热期诚实、与第三方库可对账）。
- `quant_core.markets`：市场标识、年化因子、无风险利率。
- `quant_core.causality`：未来函数独立校验（前缀截断 / 未来扰动）。
- `quant_core.quality`：行情数据质量闸门（脏数据 fail-closed）。
- `quant_core.portfolio`：策略决策 → 组合目标仓位（权重方案、约束、多策略净额、换手控制）。
- `quant_core.strategy`：统一策略协议与既有策略目录的适配器。
- `quant_core.backtest`：统一回测入口（复用 backtest.engine 的撮合模型）。
- `quant_core.ledger`：可重放的模拟交易账本。
- `quant_core.decision`：统一决策与仓位管理（回测/扫描/模拟交易共用）。

禁止在其它模块另写指标、撮合、仓位或绩效实现；发现重复实现应改为调用本包。
`INDICATOR_VERSION` 与 `QUANT_CORE_VERSION` 是策略版本身份的一部分：任何会改变
历史数值的修改都必须升版本，并对已固化策略版本重新验证。
"""

from __future__ import annotations

from quant_core.indicators import INDICATOR_VERSION

QUANT_CORE_VERSION = "1.0.0"

__all__ = ["QUANT_CORE_VERSION", "INDICATOR_VERSION"]
