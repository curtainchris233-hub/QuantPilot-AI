"""QuantPilot AI 2.0 — Unified Quantitative Engine Package (`quant_engine`).

Houses the A09 Unified Signal Hub, deterministic proximity evaluator, and
strategy mortality cascade interlocks.
"""

from __future__ import annotations

from quant_engine.a09_signal_hub import (
    A09PermissionError,
    A09SignalHub,
    compute_a09_idempotency_key,
    evaluate_near_proximity,
)

__all__ = [
    "A09PermissionError",
    "A09SignalHub",
    "compute_a09_idempotency_key",
    "evaluate_near_proximity",
]
