"""进程内评分缓存与启动预热。

为什么需要它：`/api/signals/active` 要按默认股票池逐个算三维评分，冷启动时每个标的
都要拉报价、日线、财报，实测首屏 25 秒（之后 0.3 秒）。这不是算法慢，而是"没人提前
算过"。本模块做两件事：

1. 缓存最近算过的评分（带 TTL、条目上限），让同一标的在 TTL 内只算一次；
2. 启动后在后台线程里按股票池预热，把首屏的等待从"25 秒空白"变成"打开就是缓存"。

约束：
- 只缓存进程内，不写库、不跨副本共享；多副本时每个副本各自预热，不会互相污染。
- 失败不缓存（避免把一次网络抖动固定成 2 分钟的"不可用"）；调用方仍按原逻辑报错。
- 缓存只影响"多久重算一次"，不改变任何评分公式与数据口径。
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

#: 评分基于"已收盘日线 + 财报"，盘中不会每分钟变；10 分钟缓存能把稳态首屏从
#: 5–6 秒降到毫秒级。价格与数据时间仍随每条结果返回（price_as_of / data_quality），
#: 不伪装成实时。需要立刻重算时用 ?refresh=true。
DEFAULT_TTL_SECONDS = 600.0
MAX_ENTRIES = 256

_LOCK = threading.RLock()
_CACHE: Dict[str, Dict[str, Any]] = {}
_STATE: Dict[str, Any] = {
    "running": False,
    "total": 0,
    "done": 0,
    "failed": 0,
    "started_at": None,
    "finished_at": None,
    "last_error": None,
}


def _now() -> float:
    return time.time()


def _key(symbol: str) -> str:
    return str(symbol or "").strip().upper()


def clear() -> None:
    """清空缓存与预热状态（测试与手动排障用）。"""
    with _LOCK:
        _CACHE.clear()
        _STATE.update(
            {
                "running": False,
                "total": 0,
                "done": 0,
                "failed": 0,
                "started_at": None,
                "finished_at": None,
                "last_error": None,
            }
        )


def put_score(symbol: str, payload: Dict[str, Any], *, stored_at: Optional[float] = None) -> None:
    """写入一条评分。payload 必须是 dict；非 dict 静默忽略（调用方自己保证类型）。"""
    key = _key(symbol)
    if not key or not isinstance(payload, dict):
        return
    # 行情不可用的评分不进缓存：否则一次数据源抖动会让页面在 TTL 内一直显示
    # "行情不可用"，即使数据早已恢复。失败下次请求重算。
    quality = payload.get("data_quality") or {}
    if str(quality.get("score_status") or "").upper() == "UNAVAILABLE":
        return
    if quality.get("vix_available") is False:
        # A transient VIX timeout must not freeze a different risk score for the
        # full TTL. The next consumer should retry instead of treating "provider
        # unavailable" as a normal cacheable market state.
        return
    stamp = float(stored_at) if stored_at is not None else _now()
    with _LOCK:
        if len(_CACHE) >= MAX_ENTRIES and key not in _CACHE:
            # 淘汰最旧的一条，保证内存有上限。
            oldest = min(_CACHE.items(), key=lambda item: item[1].get("stored_at", 0.0))[0]
            _CACHE.pop(oldest, None)
        _CACHE[key] = {"stored_at": stamp, "payload": payload}


def get_score(symbol: str, *, max_age_seconds: float = DEFAULT_TTL_SECONDS) -> Optional[Dict[str, Any]]:
    """取一条未过期的评分；过期或不存在返回 None（调用方重算）。"""
    key = _key(symbol)
    if not key:
        return None
    with _LOCK:
        entry = _CACHE.get(key)
        if entry is None:
            return None
        age = _now() - float(entry.get("stored_at") or 0.0)
        if age > float(max_age_seconds):
            _CACHE.pop(key, None)
            return None
        payload = entry.get("payload")
        return payload if isinstance(payload, dict) else None


def size() -> int:
    with _LOCK:
        return len(_CACHE)


def warmup_state() -> Dict[str, Any]:
    """预热进度快照：done/total/running/finished_at，供接口与健康检查展示。"""
    with _LOCK:
        return dict(_STATE)


def warm_scores(
    symbols: Iterable[str],
    *,
    evaluator: Optional[Callable[[str], Dict[str, Any]]] = None,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
    delay_seconds: float = 0.0,
    max_workers: int = 1,
) -> Dict[str, Any]:
    """按给定顺序预热评分；已有未过期缓存的标的跳过。返回进度快照。

    ``evaluator`` 默认为 `ScoreFusionEngine.evaluate_symbol(save_to_db=False)`，
    测试可注入假函数。单个标的失败只记数，不中断后续标的。
    """
    ordered: List[str] = []
    seen = set()
    for raw in symbols or []:
        key = _key(raw)
        if key and key not in seen:
            seen.add(key)
            ordered.append(key)
    if not ordered:
        return warmup_state()
    with _LOCK:
        if _STATE.get("running"):
            return dict(_STATE)
        _STATE.update(
            {
                "running": True,
                "total": len(ordered),
                "done": 0,
                "failed": 0,
                "started_at": _now(),
                "finished_at": None,
                "last_error": None,
            }
        )

    if evaluator is None:
        def evaluator(symbol: str) -> Dict[str, Any]:  # type: ignore[misc]
            from scoring.fusion import ScoreFusionEngine

            return ScoreFusionEngine.evaluate_symbol(symbol, save_to_db=False)

    ok = 0
    failed = 0
    done = 0

    def _warm_one(symbol: str) -> tuple[str, Optional[BaseException], bool]:
        if get_score(symbol, max_age_seconds=ttl_seconds) is not None:
            return symbol, None, True
        try:
            payload = evaluator(symbol)
            put_score(symbol, payload)
            if get_score(symbol, max_age_seconds=ttl_seconds) is None:
                return symbol, RuntimeError("评分结果包含不可缓存的市场风险缺失"), False
            return symbol, None, False
        except Exception as exc:  # 单个标的失败不缓存、不中断
            return symbol, exc, False

    workers = max(1, min(int(max_workers), len(ordered)))
    if workers == 1 or delay_seconds > 0:
        iterator = (_warm_one(symbol) for symbol in ordered)
    else:
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="qp-score-warm")
        futures = [pool.submit(_warm_one, symbol) for symbol in ordered]
        iterator = (future.result() for future in as_completed(futures))
    try:
        for symbol, exc, cache_hit in iterator:
            if exc is None:
                ok += 1
            else:
                failed += 1
                logger.debug("Score warmup failed for %s: %s", symbol, exc)
            done += 1
            with _LOCK:
                _STATE["done"] = done
                _STATE["failed"] = failed
                if exc is not None:
                    _STATE["last_error"] = f"{symbol}: {type(exc).__name__}"
            if delay_seconds > 0:
                time.sleep(float(delay_seconds))
    finally:
        if workers > 1 and delay_seconds <= 0:
            pool.shutdown(wait=True)

    with _LOCK:
        _STATE.update({"running": False, "finished_at": _now(), "done": len(ordered), "failed": failed})
        state = dict(_STATE)
    logger.info("Score warmup finished (%s ok / %s failed / %s total).", ok, failed, len(ordered))
    return state
