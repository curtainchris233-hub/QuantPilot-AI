"""Clean-Room Python Orderflow Lens (`v3.6` Track C).

Provides honest 3-tier delta provenance (`TRUE` crypto taker-buy / aggTrades ->
`LTF_PROXY` lower-timeframe sub-bar direction -> `BAR_PROXY` OHLCV CLV fallback),
session-anchored Cumulative Volume Delta (CVD) with classic & absorption divergence,
z-score Delta Pulse heatmap/climax/absorption prints, and active-leg net-delta profile
(`POC` & `dPOC`) — all strictly causal (zero look-ahead leakage).

Mathematical concepts inspired by Robwhitlow3/tradingview-orderflow-indicators (MIT),
implemented natively in vectorized Python/NumPy.
"""

from orderflow.service import (
    OrderflowDataUnavailableError,
    analyze_symbol_orderflow,
    compute_orderflow_bundle,
)
from orderflow.sources import DELTA_SOURCE_META, DeltaSourceTier

__all__ = [
    "DELTA_SOURCE_META",
    "DeltaSourceTier",
    "OrderflowDataUnavailableError",
    "analyze_symbol_orderflow",
    "compute_orderflow_bundle",
]
