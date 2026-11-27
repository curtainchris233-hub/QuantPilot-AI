"""Columnar Parquet Lake & In-Process DuckDB Query Engine (`pyarrow` + `duckdb`).

Stores multi-year OHLCV panels as zstd-compressed `float32` Parquet objects inside
Cloudflare R2 (zero egress, 10 GB free tier) or local `r2_local/` fallback so
transactional Supabase PostgreSQL (500 MB free cap) never stores bulk historical bars.
"""

from __future__ import annotations

import io
import logging
from typing import Any, Dict, Iterable, List, Optional, Sequence

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from storage.r2_client import R2StorageClient, r2_client

logger = logging.getLogger(__name__)

DEFAULT_PANEL_KEY = "panels/bars_5y.parquet"

PANEL_ARROW_SCHEMA = pa.schema(
    [
        pa.field("date", pa.string()),
        pa.field("symbol", pa.string()),
        pa.field("market", pa.string()),
        pa.field("sector", pa.string()),
        pa.field("open", pa.float32()),
        pa.field("high", pa.float32()),
        pa.field("low", pa.float32()),
        pa.field("close", pa.float32()),
        pa.field("volume", pa.float32()),
    ]
)


def normalize_bars_to_panel_df(
    symbol_bars: Dict[str, Sequence[Dict[str, Any]]],
    *,
    market_map: Optional[Dict[str, str]] = None,
    sector_map: Optional[Dict[str, str]] = None,
) -> pd.DataFrame:
    """Normalize per-symbol bar lists into a deduplicated, sorted long-format `float32` DataFrame."""
    rows: List[Dict[str, Any]] = []
    m_map = market_map or {}
    s_map = sector_map or {}

    for raw_sym, bars in (symbol_bars or {}).items():
        sym = str(raw_sym or "").strip().upper()
        if not sym or not bars:
            continue
        mkt = str(m_map.get(sym) or _infer_market_tag(sym))
        sec = str(s_map.get(sym) or "GENERAL")
        for b in bars:
            if not isinstance(b, dict):
                continue
            d = str(b.get("date") or b.get("time") or "")[:10]
            c = b.get("close")
            if not d or c is None:
                continue
            try:
                close_f = float(c)
                if not np.isfinite(close_f) or close_f <= 0:
                    continue
                open_f = float(b.get("open") or close_f)
                high_f = float(b.get("high") or max(open_f, close_f))
                low_f = float(b.get("low") or min(open_f, close_f))
                vol_raw = b.get("volume")
                vol_f = float(vol_raw) if vol_raw is not None and np.isfinite(float(vol_raw)) else 0.0
            except (TypeError, ValueError):
                continue
            rows.append(
                {
                    "date": d,
                    "symbol": sym,
                    "market": mkt,
                    "sector": sec,
                    "open": np.float32(open_f if open_f > 0 else close_f),
                    "high": np.float32(high_f if high_f > 0 else close_f),
                    "low": np.float32(low_f if low_f > 0 else close_f),
                    "close": np.float32(close_f),
                    "volume": np.float32(max(0.0, vol_f)),
                }
            )

    if not rows:
        return pd.DataFrame(
            columns=["date", "symbol", "market", "sector", "open", "high", "low", "close", "volume"]
        )

    df = pd.DataFrame(rows)
    df = df.drop_duplicates(subset=["symbol", "date"], keep="last")
    df = df.sort_values(["symbol", "date"], kind="mergesort").reset_index(drop=True)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = df[col].astype(np.float32)
    return df


def _infer_market_tag(symbol: str) -> str:
    s = symbol.upper()
    if s.endswith((".SH", ".SZ", ".SS", ".BJ")):
        return "CN"
    if s.endswith(".HK"):
        return "HK"
    if s.endswith(("-USD", "-USDT", "-USDC")):
        return "CRYPTO"
    return "US"


class ParquetLake:
    """Zero-copy Arrow/Parquet lake over R2StorageClient with DuckDB SQL analytics."""

    def __init__(self, storage: Optional[R2StorageClient] = None):
        self.storage = storage or r2_client

    def write_panel(
        self,
        df: pd.DataFrame,
        key: str = DEFAULT_PANEL_KEY,
        *,
        merge_existing: bool = True,
    ) -> Dict[str, Any]:
        """Write or upsert a long-format OHLCV DataFrame into a zstd-compressed float32 Parquet object."""
        merged = df.copy()
        if merge_existing:
            existing = self.read_panel(key)
            if existing is not None and not existing.empty and not merged.empty:
                overlap = existing[["symbol", "date", "close"]].merge(
                    merged[["symbol", "date", "close"]],
                    on=["symbol", "date"],
                    suffixes=("_old", "_new"),
                )
                if not overlap.empty:
                    rel_diff = (overlap["close_new"] - overlap["close_old"]).abs() / overlap["close_old"].clip(lower=1e-6)
                    revised_syms = set(overlap.loc[rel_diff > 0.015, "symbol"].unique())
                    if revised_syms:
                        existing = existing[~existing["symbol"].isin(revised_syms)]
                merged = pd.concat([existing, merged], ignore_index=True)
                merged = merged.drop_duplicates(subset=["symbol", "date"], keep="last")
                merged = merged.sort_values(["symbol", "date"], kind="mergesort").reset_index(drop=True)

        for col in ("open", "high", "low", "close", "volume"):
            if col in merged.columns:
                merged[col] = merged[col].astype(np.float32)

        table = pa.Table.from_pandas(merged, schema=PANEL_ARROW_SCHEMA, preserve_index=False)
        buf = io.BytesIO()
        pq.write_table(table, buf, compression="zstd")
        payload = buf.getvalue()
        meta = self.storage.put_bytes(key, payload, content_type="application/vnd.apache.parquet")
        return {
            **meta,
            "available": not merged.empty,
            "exists": True,
            "size_bytes": len(payload),
            "rows": int(len(merged)),
            "symbols_count": int(merged["symbol"].nunique()) if not merged.empty else 0,
            "date_min": str(merged["date"].min()) if not merged.empty else None,
            "date_max": str(merged["date"].max()) if not merged.empty else None,
        }

    def read_panel(self, key: str = DEFAULT_PANEL_KEY) -> Optional[pd.DataFrame]:
        """Read a Parquet panel from R2 / local fallback into a DataFrame."""
        raw = self.storage.get_bytes(key)
        if not raw:
            return None
        table = pq.read_table(io.BytesIO(raw))
        return table.to_pandas()

    def query_panel(
        self,
        *,
        key: str = DEFAULT_PANEL_KEY,
        symbols: Optional[Iterable[str]] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        columns: Optional[Sequence[str]] = None,
    ) -> pd.DataFrame:
        """Execute sub-millisecond column/row-pruned query via in-process DuckDB."""
        allowed_cols = list(PANEL_ARROW_SCHEMA.names)
        if columns:
            sel_cols = [c for c in columns if c in allowed_cols]
            if not sel_cols:
                sel_cols = allowed_cols
        else:
            sel_cols = allowed_cols

        raw = self.storage.get_bytes(key)
        if not raw:
            return pd.DataFrame(columns=sel_cols)

        arrow_tbl = pq.read_table(io.BytesIO(raw))
        con = duckdb.connect(":memory:")
        try:
            con.register("bars_panel", arrow_tbl)
            clauses: List[str] = []
            params: List[Any] = []
            if symbols:
                sym_list = [str(s).strip().upper() for s in symbols if str(s).strip()]
                if sym_list:
                    placeholders = ", ".join(["?"] * len(sym_list))
                    clauses.append(f"symbol IN ({placeholders})")
                    params.extend(sym_list)
            if start_date:
                clauses.append("date >= ?")
                params.append(str(start_date)[:10])
            if end_date:
                clauses.append("date <= ?")
                params.append(str(end_date)[:10])

            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            col_sql = ", ".join(sel_cols)
            sql = f"SELECT {col_sql} FROM bars_panel {where_sql} ORDER BY symbol ASC, date ASC"
            return con.execute(sql, params).df()
        finally:
            con.close()

    def panel_summary(self, key: str = DEFAULT_PANEL_KEY) -> Dict[str, Any]:
        """Return DuckDB summary statistics over the stored Parquet panel."""
        raw = self.storage.get_bytes(key)
        if not raw:
            return {
                "available": False,
                "exists": False,
                "rows": 0,
                "symbols_count": 0,
                "min_date": None,
                "max_date": None,
                "date_min": None,
                "date_max": None,
            }

        arrow_tbl = pq.read_table(io.BytesIO(raw))
        con = duckdb.connect(":memory:")
        try:
            con.register("bars_panel", arrow_tbl)
            row = con.execute(
                "SELECT COUNT(*), COUNT(DISTINCT symbol), MIN(date), MAX(date) FROM bars_panel"
            ).fetchone()
            return {
                "available": int(row[0] or 0) > 0,
                "exists": True,
                "storage": self.storage.backend_name,
                "size_bytes": len(raw),
                "rows": int(row[0] or 0),
                "symbols_count": int(row[1] or 0),
                "min_date": row[2],
                "max_date": row[3],
                "date_min": row[2],
                "date_max": row[3],
            }
        finally:
            con.close()


parquet_lake = ParquetLake()
