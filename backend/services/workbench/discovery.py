"""Offline global search and market discovery."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import text

from .catalog import (
    DEFAULT_CORE_WATCH_UNIVERSE,
    DISCOVERY_ONLY_NOTICE_ZH,
    CANONICAL_FRONTIER_THEMES,
    CANONICAL_THEME_BY_SLUG,
    CANONICAL_STRATEGY_FAMILIES,
    DESKTOP_NAVIGATION_COMMANDS,
    INSTRUMENT_METADATA,
)
from .market_analysis import _utc_iso_now, _normalize_market_filter, _infer_instrument_info, _analyze_closed_bars
from .search_index import (
    FTS5_TABLE_NAME,
    _contains_cjk,
    _build_fts5_match_expr,
    _compute_fts5_docs_fingerprint,
    _ensure_and_sync_fts5_index,
    _query_fts5_matches,
)

logger = logging.getLogger("services.v2_workbench_service")


class DiscoveryMixin:
    # -----------------------------------------------------------------------
    # Endpoint 2: GET /api/v2/search?q=...
    # -----------------------------------------------------------------------

    def search_global(self, q: str = "", limit: int = 20) -> Dict[str, Any]:
        """Fast offline local search (<=15ms) accelerated by SQLite FTS5 + CJK hybrid matching."""
        t0 = time.perf_counter()
        raw_q = str(q or "").strip()
        ql = raw_q.lower()
        eff_limit = max(1, min(int(limit), 50))

        tables = self._existing_tables()
        local_manifests = self._discover_local_manifest_entries(interval="1d", tables=tables)

        # 1. Build symbol documents (local stored symbols prioritized, plus curated universe)
        candidate_symbols: List[str] = []
        seen_syms: set[str] = set()
        for sym in sorted(local_manifests.keys()):
            if sym not in seen_syms:
                seen_syms.add(sym)
                candidate_symbols.append(sym)
        for sym in DEFAULT_CORE_WATCH_UNIVERSE:
            if sym not in seen_syms:
                seen_syms.add(sym)
                candidate_symbols.append(sym)
        for sym in INSTRUMENT_METADATA.keys():
            if sym not in seen_syms:
                seen_syms.add(sym)
                candidate_symbols.append(sym)

        symbols_docs: List[Dict[str, Any]] = []
        for sym in candidate_symbols:
            m_entry = local_manifests.get(sym)
            info = _infer_instrument_info(sym, market_hint=m_entry["market"] if m_entry else None)
            title = f"{info['symbol']} {info['name']} {info['name_zh']}"
            subtitle = f"{info['sector']} {info['sector_zh']} {info['market']}"
            keywords = f"{info['pinyin']} {' '.join(info['themes'])}"
            symbols_docs.append(
                {
                    "entity_id": info["symbol"],
                    "title": title,
                    "subtitle": subtitle,
                    "keywords": keywords,
                    "haystack": f"{title} {subtitle} {keywords}".lower(),
                    "info": info,
                    "manifest": m_entry,
                }
            )

        # 2. Build all 9 canonical frontier theme documents (EVERY entry is_discovery_only=True)
        theme_docs: List[Dict[str, Any]] = []
        for theme in CANONICAL_FRONTIER_THEMES:
            title = f"{theme['name_zh']} {theme['name_en']}"
            subtitle = str(theme["description_zh"])
            keywords = f"{theme['slug']} {' '.join(theme['keywords'])} {' '.join(theme['symbols'])}"
            theme_docs.append(
                {
                    "entity_id": theme["slug"],
                    "title": title,
                    "subtitle": subtitle,
                    "keywords": keywords,
                    "haystack": f"{title} {subtitle} {keywords}".lower(),
                    "payload": {
                        "slug": theme["slug"],
                        "theme_id": theme["theme_id"],
                        "name_zh": theme["name_zh"],
                        "name_en": theme["name_en"],
                        "description_zh": theme["description_zh"],
                        "symbols": list(theme["symbols"]),
                        "is_discovery_only": True,
                        "discovery_only_notice_zh": DISCOVERY_ONLY_NOTICE_ZH,
                        "route": f"/market?view=themes&theme={theme['slug']}",
                    },
                }
            )

        # 3. Build 6 canonical strategy family documents
        strategy_docs: List[Dict[str, Any]] = []
        for fam in CANONICAL_STRATEGY_FAMILIES:
            title = f"{fam['name_zh']} {fam['name_en']} {fam['code']}"
            subtitle = f"{fam['representative_model']} {fam['description_zh']}"
            keywords = f"{fam['family_id']} {' '.join(fam['keywords'])}"
            strategy_docs.append(
                {
                    "entity_id": fam["family_id"],
                    "title": title,
                    "subtitle": subtitle,
                    "keywords": keywords,
                    "haystack": f"{title} {subtitle} {keywords}".lower(),
                    "payload": {
                        "family_id": fam["family_id"],
                        "code": fam["code"],
                        "name_zh": fam["name_zh"],
                        "name_en": fam["name_en"],
                        "representative_model": fam["representative_model"],
                        "holding_horizon": fam["holding_horizon"],
                        "description_zh": fam["description_zh"],
                        "route": f"/strategy?family={fam['family_id']}",
                    },
                }
            )

        # 4. Build saved hypothesis documents (from investment_hypotheses and/or rd_hypotheses)
        hypothesis_docs: List[Dict[str, Any]] = []
        if "investment_hypotheses" in tables or "rd_hypotheses" in tables:
            db = self._open_session()
            try:
                if "investment_hypotheses" in tables:
                    col_rows = db.execute(text("PRAGMA table_info(investment_hypotheses)")).fetchall()
                    col_names = {str(r[1]) for r in col_rows}
                    id_col = "hypothesis_id" if "hypothesis_id" in col_names else "id"
                    thesis_col = "thesis_markdown" if "thesis_markdown" in col_names else "thesis_text"
                    rows = db.execute(
                        text(
                            f"SELECT {id_col}, symbol, book_type, {thesis_col}, status, created_at_utc "
                            "FROM investment_hypotheses ORDER BY created_at_utc DESC LIMIT 100"
                        )
                    ).fetchall()
                    for h_id, h_sym, h_book, h_thesis, h_status, h_created in rows:
                        sym_u = str(h_sym or "").upper()
                        title_str = str(h_thesis or "")[:120]
                        subtitle_str = f"{sym_u} {h_status or 'ACTIVE'} {h_book or 'RESEARCH_ONLY'}"
                        kw_str = f"{h_id} {h_sym} {h_thesis} {h_status}"
                        hypothesis_docs.append(
                            {
                                "entity_id": f"inv:{h_id}",
                                "title": title_str,
                                "subtitle": subtitle_str,
                                "keywords": kw_str,
                                "haystack": kw_str.lower(),
                                "payload": {
                                    "hypothesis_id": str(h_id),
                                    "symbol": sym_u,
                                    "book_type": str(h_book or "RESEARCH_ONLY"),
                                    "title": title_str,
                                    "status": str(h_status or "ACTIVE"),
                                    "created_at_utc": str(h_created or ""),
                                    "source_table": "investment_hypotheses",
                                    "route": f"/stock/{sym_u}?rightTab=plan&hypothesis_id={h_id}",
                                },
                            }
                        )

                if "rd_hypotheses" in tables:
                    from models.strategy_registry import RDHypothesis

                    rd_rows = (
                        db.query(RDHypothesis)
                        .order_by(RDHypothesis.id.desc())
                        .limit(50)
                        .all()
                    )
                    for rd in rd_rows:
                        title_str = str(rd.title_zh or rd.hypothesis_uid)
                        subtitle_str = f"{rd.family or ''} {rd.verdict or 'RESEARCH'}"
                        kw_str = (
                            f"{rd.hypothesis_uid} {rd.title_zh} {rd.family} "
                            f"{rd.economic_rationale} {rd.verdict}"
                        )
                        hypothesis_docs.append(
                            {
                                "entity_id": f"rd:{rd.hypothesis_uid}",
                                "title": title_str,
                                "subtitle": subtitle_str,
                                "keywords": kw_str,
                                "haystack": kw_str.lower(),
                                "payload": {
                                    "hypothesis_id": str(rd.hypothesis_uid),
                                    "symbol": None,
                                    "book_type": "RESEARCH_ONLY",
                                    "title": title_str,
                                    "status": str(rd.verdict or "RESEARCH"),
                                    "created_at_utc": (
                                        rd.created_at.isoformat() + "Z" if rd.created_at else None
                                    ),
                                    "source_table": "rd_hypotheses",
                                    "route": f"/strategy?hypothesis={rd.hypothesis_uid}",
                                },
                            }
                        )
            finally:
                db.close()

        # 5. Build desktop navigation command documents
        command_docs: List[Dict[str, Any]] = []
        for cmd in DESKTOP_NAVIGATION_COMMANDS:
            title = str(cmd["title"])
            subtitle = f"{cmd['shortcut']} {cmd['route']} {cmd['category']}"
            keywords = f"{cmd['command_id']} {' '.join(cmd['keywords'])}"
            command_docs.append(
                {
                    "entity_id": cmd["command_id"],
                    "title": title,
                    "subtitle": subtitle,
                    "keywords": keywords,
                    "haystack": f"{cmd['command_id']} {title} {cmd['shortcut']} {cmd['route']} {' '.join(cmd['keywords'])}".lower(),
                    "payload": {
                        "command_id": cmd["command_id"],
                        "title": cmd["title"],
                        "shortcut": cmd["shortcut"],
                        "route": cmd["route"],
                        "category": cmd["category"],
                    },
                }
            )

        # 6. SQLite FTS5 sync (fingerprint-cached) & prefix MATCH query
        fts5_used = False
        fts5_scores: Dict[Tuple[str, str], float] = {}
        fts5_match_expr = _build_fts5_match_expr(raw_q) if raw_q else None
        eng = self._get_engine()
        if getattr(eng.dialect, "name", "") == "sqlite":
            fingerprint = _compute_fts5_docs_fingerprint(
                symbols_docs,
                theme_docs,
                strategy_docs,
                hypothesis_docs,
                command_docs,
            )
            eng_id = id(eng)
            fts5_limit = max(250, eff_limit * 6)
            fast_hit = (
                self._fts5_ready_engine_id == eng_id
                and self._fts5_ready_fingerprint == fingerprint
                and FTS5_TABLE_NAME in tables
            )
            if fast_hit:
                try:
                    fts5_used = True
                    if fts5_match_expr is not None:
                        with eng.connect() as conn:
                            fts5_scores = _query_fts5_matches(
                                conn, fts5_match_expr, limit=fts5_limit
                            )
                except Exception:
                    fast_hit = False
                    fts5_used = False

            if not fast_hit:
                try:
                    with eng.begin() as conn:
                        sync_res = _ensure_and_sync_fts5_index(
                            conn,
                            symbols_docs,
                            theme_docs,
                            strategy_docs,
                            hypothesis_docs,
                            command_docs,
                        )
                        if sync_res["ready"]:
                            self._fts5_ready_engine_id = eng_id
                            self._fts5_ready_fingerprint = sync_res["fingerprint"]
                            fts5_used = True
                            if fts5_match_expr is not None:
                                fts5_scores = _query_fts5_matches(
                                    conn, fts5_match_expr, limit=fts5_limit
                                )
                except Exception as exc:
                    logger.debug("SQLite FTS5 search fallback to substring scan: %s", exc)
                    fts5_used = False

        # Combine FTS5 MATCH with CJK substring matching (and fallback when query has no tokens/hits)
        has_cjk = _contains_cjk(raw_q)
        use_substring = (
            (not fts5_used)
            or has_cjk
            or (fts5_match_expr is None)
            or (bool(ql) and len(fts5_scores) == 0)
        )

        # Resolve matched symbols
        matched_symbols: List[Dict[str, Any]] = []
        for doc in symbols_docs:
            info = doc["info"]
            m_entry = doc["manifest"]
            fts_score = fts5_scores.get(("symbol", doc["entity_id"]))
            if ql:
                is_hit = (fts_score is not None) or (use_substring and ql in doc["haystack"])
                if not is_hit:
                    continue
                if info["symbol"].lower() == ql:
                    rank = 0
                elif info["symbol"].lower().startswith(ql):
                    rank = 1
                elif m_entry is not None:
                    rank = 2
                else:
                    rank = 3
            else:
                rank = 0 if m_entry is not None else 1
            matched_symbols.append(
                {
                    "_rank": rank,
                    "_bm25": fts_score if fts_score is not None else 0.0,
                    "info": info,
                    "manifest": m_entry,
                }
            )

        matched_symbols.sort(key=lambda x: (x["_rank"], x["_bm25"], x["info"]["symbol"]))
        symbol_hits: List[Dict[str, Any]] = []
        for entry in matched_symbols[:eff_limit]:
            info = entry["info"]
            m_entry = entry["manifest"]
            quote = (
                self._quick_last_price_for_symbol(info["symbol"], m_entry)
                if m_entry is not None
                else {"price": None, "change_pct": None, "as_of_date": None}
            )
            symbol_hits.append(
                {
                    "symbol": info["symbol"],
                    "name": info["name"],
                    "name_zh": info["name_zh"],
                    "market": info["market"],
                    "sector": info["sector"],
                    "themes": info["themes"],
                    "price": quote["price"],
                    "change_pct": quote["change_pct"],
                    "as_of_date": quote["as_of_date"],
                    "in_local_store": m_entry is not None,
                    "route": f"/stock/{info['symbol']}",
                }
            )

        def _collect_group(
            entity_type: str,
            docs: Sequence[Dict[str, Any]],
            *,
            cap: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            scored: List[Tuple[float, int, Dict[str, Any]]] = []
            for idx, doc in enumerate(docs):
                fts_score = fts5_scores.get((entity_type, doc["entity_id"]))
                if ql:
                    is_hit = (fts_score is not None) or (use_substring and ql in doc["haystack"])
                    if not is_hit:
                        continue
                scored.append((fts_score if fts_score is not None else 0.0, idx, doc["payload"]))
            if ql:
                scored.sort(key=lambda row: (row[0], row[1]))
            out = [row[2] for row in scored]
            return out[:cap] if cap is not None else out

        theme_hits = _collect_group("theme", theme_docs)
        strategy_hits = _collect_group("strategy", strategy_docs)
        hypothesis_hits = _collect_group("hypothesis", hypothesis_docs, cap=eff_limit)
        command_hits = _collect_group("command", command_docs)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        total_hits = (
            len(symbol_hits)
            + len(theme_hits)
            + len(strategy_hits)
            + len(hypothesis_hits)
            + len(command_hits)
        )
        return {
            "query": raw_q,
            "elapsed_ms": elapsed_ms,
            "offline_ready": True,
            "total_hits": total_hits,
            "symbols": symbol_hits,
            "themes": theme_hits,
            "strategies": strategy_hits,
            "hypotheses": hypothesis_hits,
            "commands": command_hits,
        }

    # -----------------------------------------------------------------------
    # Endpoint 3: GET /api/v2/market/discovery?market=&theme=&q=
    # -----------------------------------------------------------------------

    def get_market_discovery(
        self,
        *,
        market: Optional[str] = None,
        theme: Optional[str] = None,
        q: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Market heatmap, all 9 canonical frontier themes (is_discovery_only=True), and objective screener."""
        norm_market = _normalize_market_filter(market)
        norm_theme = str(theme or "").strip().lower() or None
        norm_q = str(q or "").strip()
        ql = norm_q.lower()

        local_manifests = self._discover_local_manifest_entries(interval="1d")

        # Build discovery universe: local stored symbols + default core watch + requested theme members
        universe_symbols: List[str] = []
        seen: set[str] = set()

        def _add_sym(s: str) -> None:
            su = str(s or "").strip().upper()
            if su and not su.startswith("^") and su not in seen:
                seen.add(su)
                universe_symbols.append(su)

        for sym in sorted(local_manifests.keys()):
            _add_sym(sym)
        for sym in DEFAULT_CORE_WATCH_UNIVERSE:
            _add_sym(sym)
        if norm_theme and norm_theme in CANONICAL_THEME_BY_SLUG:
            for sym in CANONICAL_THEME_BY_SLUG[norm_theme]["symbols"]:
                _add_sym(sym)
        if ql:
            for sym in INSTRUMENT_METADATA.keys():
                _add_sym(sym)

        # Also include all theme member symbols that exist in local_manifests for accurate theme stats
        bars_probe_set = list(universe_symbols)
        for th in CANONICAL_FRONTIER_THEMES:
            for m_sym in th["symbols"]:
                if m_sym in local_manifests and m_sym not in seen:
                    bars_probe_set.append(m_sym)

        bars_map = self._load_closed_bars_map(bars_probe_set, timeframe="1d")

        # Analyze all universe symbols once
        analyzed_by_sym: Dict[str, Dict[str, Any]] = {}
        for sym in bars_probe_set:
            m_entry = local_manifests.get(sym)
            info = _infer_instrument_info(sym, market_hint=m_entry["market"] if m_entry else None)
            stats = _analyze_closed_bars(bars_map.get(sym, ()), symbol=sym, market=info["market"])
            analyzed_by_sym[sym] = {
                "symbol": info["symbol"],
                "name": info["name"],
                "name_zh": info["name_zh"],
                "market": info["market"],
                "sector": info["sector"],
                "sector_zh": info["sector_zh"],
                "themes": info["themes"],
                "price": stats["price"],
                "change_pct": stats["change_pct"],
                "volume_ratio": stats["volume_ratio"],
                "rsi14": stats["rsi14"],
                "atr_pct": stats["atr_pct"],
                "regime": stats["regime"],
                "strategy_signals": stats["strategy_signals"],
                "sparkline": stats["sparkline"],
                "bars_count": stats["bars_count"],
                "as_of_date": stats["as_of_date"],
                "data_status": "LOCAL_CACHED" if stats["bars_count"] > 0 else "UNAVAILABLE_LOCAL",
            }

        # Filter instruments by market, theme, q
        instruments: List[Dict[str, Any]] = []
        for sym in universe_symbols:
            row = analyzed_by_sym[sym]
            if norm_market and row["market"] != norm_market:
                continue
            if norm_theme:
                if norm_theme not in CANONICAL_THEME_BY_SLUG:
                    continue
                if norm_theme not in row["themes"]:
                    continue
            if ql:
                hay = (
                    f"{row['symbol']} {row['name']} {row['name_zh']} "
                    f"{row['sector']} {row['sector_zh']} {' '.join(row['themes'])}"
                ).lower()
                if ql not in hay:
                    continue
            instruments.append(row)

        # Objective deterministic sort (cached first, then change_pct desc, then symbol asc)
        instruments.sort(
            key=lambda r: (
                0 if r["bars_count"] > 0 else 1,
                -(r["change_pct"] if r["change_pct"] is not None else -1e9),
                r["symbol"],
            )
        )

        # Group into sector heatmap from the filtered instruments
        sector_groups: Dict[str, List[Dict[str, Any]]] = {}
        for inst in instruments:
            sector_groups.setdefault(inst["sector"], []).append(inst)

        sectors: List[Dict[str, Any]] = []
        for sec_name, members in sorted(sector_groups.items()):
            changes = [m["change_pct"] for m in members if m["change_pct"] is not None]
            avg_chg = round(sum(changes) / len(changes), 2) if changes else None
            advancers = sum(1 for c in changes if c > 0.0)
            decliners = sum(1 for c in changes if c < 0.0)
            unchanged = sum(1 for c in changes if c == 0.0)
            leaders = [
                {"symbol": m["symbol"], "change_pct": m["change_pct"], "price": m["price"]}
                for m in sorted(
                    [m for m in members if m["change_pct"] is not None],
                    key=lambda item: -float(item["change_pct"]),
                )[:3]
            ]
            sectors.append(
                {
                    "sector": sec_name,
                    "sector_zh": members[0]["sector_zh"],
                    "instrument_count": len(members),
                    "priced_count": len(changes),
                    "avg_change_pct": avg_chg,
                    "advancers": advancers,
                    "decliners": decliners,
                    "unchanged": unchanged,
                    "leaders": leaders,
                    "symbols": [m["symbol"] for m in members],
                }
            )
        sectors.sort(
            key=lambda s: (
                0 if s["avg_change_pct"] is not None else 1,
                -(s["avg_change_pct"] if s["avg_change_pct"] is not None else -1e9),
                s["sector"],
            )
        )

        # Always return ALL 9 canonical frontier themes, strictly tagged is_discovery_only=True
        frontier_themes: List[Dict[str, Any]] = []
        for th in CANONICAL_FRONTIER_THEMES:
            member_syms = list(th["symbols"])
            member_changes: List[float] = []
            cached_cnt = 0
            for m_sym in member_syms:
                item = analyzed_by_sym.get(m_sym)
                if item is not None and item["bars_count"] > 0:
                    cached_cnt += 1
                    if item["change_pct"] is not None:
                        member_changes.append(float(item["change_pct"]))
            frontier_themes.append(
                {
                    "slug": th["slug"],
                    "theme_id": th["theme_id"],
                    "name_zh": th["name_zh"],
                    "name_en": th["name_en"],
                    "description_zh": th["description_zh"],
                    "is_discovery_only": True,
                    "discovery_only_notice_zh": DISCOVERY_ONLY_NOTICE_ZH,
                    "symbols": member_syms,
                    "symbol_count": len(member_syms),
                    "local_cached_count": cached_cnt,
                    "avg_change_pct": (
                        round(sum(member_changes) / len(member_changes), 2)
                        if member_changes
                        else None
                    ),
                }
            )

        return {
            "as_of_utc": _utc_iso_now(),
            "offline_ready": True,
            "filters": {
                "market": norm_market or "ALL",
                "theme": norm_theme,
                "q": norm_q,
            },
            "sectors": sectors,
            "frontier_themes": frontier_themes,
            "instruments": instruments,
            "total_instruments": len(instruments),
        }
