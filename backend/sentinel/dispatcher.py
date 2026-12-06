import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from config import settings
from database import SessionLocal
from decision.matrix import DecisionMatrixEngine
from scoring.fusion import ScoreFusionEngine
from sentinel.delivery_status import (
    DELIVERED,
    FAILED,
    NOT_CONFIGURED,
    PROVIDER_ACCEPTED,
    is_accepted_delivery,
)
from sentinel.email_providers import (
    parse_recipients,
    resolve_alert_recipients,
    resolve_resend_from,
    sanitize_provider_error,
)
from engine.email_vault import resolve_effective_resend_credentials
from sentinel.ledger import AlertLedgerService, build_dedupe_key
from sentinel.provider_responses import (
    ProviderAcceptance,
    validate_discord,
    validate_pushplus,
    validate_resend,
)

logger = logging.getLogger(__name__)

SUPPORTED_CHANNELS = ("resend", "pushplus", "discord")


class AlertDispatcher:
    """Multi-channel Sentinel alert dispatcher with idempotent ledger deduplication.

    Never logs secrets, API keys, tokens, or webhook URLs.
    """

    def __init__(self, timeout: float = 6.0):
        self.timeout = timeout

    @staticmethod
    def configured_channels() -> Dict[str, bool]:
        resend = resolve_effective_resend_credentials()
        has_recipients = bool(
            parse_recipients(settings.ALERT_EMAIL_TO)
            or parse_recipients(settings.DAILY_REPORT_RECIPIENTS)
            or resolve_alert_recipients()
        )
        return {
            "resend": bool(str(resend.get("api_key") or "").strip() and has_recipients),
            "pushplus": bool((settings.PUSHPLUS_TOKEN or "").strip()),
            "discord": bool((settings.DISCORD_WEBHOOK_URL or "").strip()),
        }

    @staticmethod
    def _result(
        provider: str,
        acceptance: ProviderAcceptance,
        latency_ms: float,
    ) -> Dict[str, Any]:
        return {
            "ok": acceptance.ok,
            "status": acceptance.status,
            "provider": provider,
            "message_id": acceptance.message_id,
            "error": sanitize_provider_error(acceptance.error) if acceptance.error else None,
            "latency_ms": latency_ms,
            "delivery_stage": PROVIDER_ACCEPTED if acceptance.ok else FAILED,
        }

    def _send_resend(self, title: str, body: str) -> Dict[str, Any]:
        recipients = resolve_alert_recipients()
        t0 = time.perf_counter()
        resp = httpx.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {settings.RESEND_API_KEY.strip()}",
                "Content-Type": "application/json",
            },
            json={
                "from": resolve_resend_from(),
                "to": recipients,
                "subject": title,
                "text": body,
            },
            timeout=self.timeout,
        )
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        return self._result("resend", validate_resend(resp), latency)

    def _send_pushplus(self, title: str, body: str) -> Dict[str, Any]:
        t0 = time.perf_counter()
        resp = httpx.post(
            "https://www.pushplus.plus/send",
            json={
                "token": settings.PUSHPLUS_TOKEN.strip(),
                "title": title,
                "content": body,
                "template": "markdown",
            },
            timeout=self.timeout,
        )
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        return self._result("pushplus", validate_pushplus(resp), latency)

    def _send_discord(self, title: str, body: str) -> Dict[str, Any]:
        content = f"**{title}**\n{body}"[:1900]
        t0 = time.perf_counter()
        resp = httpx.post(
            settings.DISCORD_WEBHOOK_URL.strip(),
            json={"content": content},
            timeout=self.timeout,
        )
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        return self._result("discord", validate_discord(resp), latency)

    def _send_channel(self, channel: str, title: str, body: str) -> Dict[str, Any]:
        if channel == "resend":
            return self._send_resend(title, body)
        if channel == "pushplus":
            return self._send_pushplus(title, body)
        if channel == "discord":
            return self._send_discord(title, body)
        raise ValueError(f"Unsupported alert channel: {channel}")

    def dispatch_alert(
        self,
        symbol: str,
        alert_type: str,
        title: str,
        body: str,
        market_date: Optional[str] = None,
        channels: Optional[List[str]] = None,
        dedupe: bool = True,
    ) -> Dict[str, Any]:
        date_str = market_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        sym_norm = symbol.strip().upper()
        type_norm = alert_type.strip().upper()
        target_channels = [
            c.strip().lower()
            for c in (channels or list(SUPPORTED_CHANNELS))
            if c.strip().lower() in SUPPORTED_CHANNELS
        ]
        configured = self.configured_channels()

        db = SessionLocal()
        results: List[Dict[str, Any]] = []
        try:
            for ch in target_channels:
                dedupe_key = build_dedupe_key(date_str, sym_norm, type_norm, ch)
                if not configured.get(ch):
                    results.append(
                        {
                            "channel": ch,
                            "dedupe_key": dedupe_key,
                            "status": NOT_CONFIGURED,
                            "message_id": None,
                            "deduped": False,
                        }
                    )
                    continue

                record = None
                if dedupe:
                    claimed, record = AlertLedgerService.claim_slot(
                        db,
                        market_date=date_str,
                        symbol=sym_norm,
                        alert_type=type_norm,
                        channel=ch,
                        title=title,
                        payload_summary=body[:500],
                    )
                    if not claimed:
                        results.append(
                            {
                                "channel": ch,
                                "dedupe_key": dedupe_key,
                                "status": "DEDUPED",
                                "deduped": True,
                            }
                        )
                        continue

                try:
                    send_result = self._send_channel(ch, title, body)
                except Exception as exc:
                    safe_err = sanitize_provider_error(
                        f"{type(exc).__name__}" if isinstance(exc, httpx.HTTPError) else str(exc)
                    )
                    send_result = {
                        "ok": False,
                        "status": FAILED,
                        "provider": ch,
                        "message_id": None,
                        "error": safe_err,
                        "latency_ms": None,
                        "delivery_stage": FAILED,
                    }

                if send_result.get("ok") and is_accepted_delivery(
                    send_result.get("status"),
                    provider_message_id=send_result.get("message_id"),
                ):
                    if record is not None:
                        AlertLedgerService.mark_provider_accepted(db, record)
                    logger.info(
                        "Alert provider accepted channel=%s symbol=%s type=%s",
                        ch,
                        sym_norm,
                        type_norm,
                    )
                    results.append(
                        {
                            "channel": ch,
                            "dedupe_key": dedupe_key,
                            "status": send_result["status"],
                            "provider": send_result.get("provider") or ch,
                            "message_id": send_result.get("message_id"),
                            "delivery_stage": send_result.get("delivery_stage"),
                            "latency_ms": send_result.get("latency_ms"),
                            "deduped": False,
                        }
                    )
                    continue

                safe_err = sanitize_provider_error(
                    send_result.get("error") or "供应商响应未确认受理"
                )
                if record is not None:
                    AlertLedgerService.mark_failed(db, record, safe_err)
                logger.warning(
                    "Alert dispatch failed channel=%s symbol=%s err=%s",
                    ch,
                    sym_norm,
                    safe_err,
                )
                results.append(
                    {
                        "channel": ch,
                        "dedupe_key": dedupe_key,
                        "status": FAILED,
                        "provider": send_result.get("provider") or ch,
                        "message_id": None,
                        "error": safe_err,
                        "latency_ms": send_result.get("latency_ms"),
                        "deduped": False,
                    }
                )
        finally:
            db.close()

        accepted_count = sum(
            1
            for row in results
            if is_accepted_delivery(
                row.get("status"),
                provider_message_id=row.get("message_id"),
            )
        )
        provider_accepted_count = sum(
            1 for row in results if row.get("status") == PROVIDER_ACCEPTED
        )
        delivered_count = sum(1 for row in results if row.get("status") == DELIVERED)
        unconfigured_count = sum(
            1 for row in results if row.get("status") == NOT_CONFIGURED
        )
        return {
            "market_date": date_str,
            "symbol": sym_norm,
            "alert_type": type_norm,
            "results": results,
            # Kept for callers that used sent_count as "provider accepted".
            "sent_count": accepted_count,
            "provider_accepted_count": provider_accepted_count,
            "delivered_count": delivered_count,
            "deduped_count": sum(1 for r in results if r["status"] == "DEDUPED"),
            "skipped_count": unconfigured_count,
            "unconfigured_count": unconfigured_count,
            "failed_count": sum(1 for r in results if r["status"] == "FAILED"),
        }

    def dispatch_test_alert(
        self,
        symbol: str = "NVDA",
        channels: Optional[List[str]] = None,
        dedupe: bool = True,
        alert_type: str = "TEST_ALERT",
    ) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        title = f"[QuantPilot AI] 测试告警 · {symbol.upper()}"
        body = (
            f"这是一条由管理员触发的 Sentinel 测试告警。\n"
            f"标的: {symbol.upper()}\n"
            f"时间 (UTC): {now_iso}"
        )
        return self.dispatch_alert(
            symbol=symbol,
            alert_type=alert_type,
            title=title,
            body=body,
            channels=channels,
            dedupe=dedupe,
        )

    def scan_and_dispatch_signals(
        self,
        market_date: Optional[str] = None,
        include_cn: bool = True,
    ) -> Dict[str, Any]:
        from runtime_config import get_runtime_config

        cfg = get_runtime_config()
        universe = list(cfg.get("default_universe") or settings.DEFAULT_UNIVERSE)
        if include_cn:
            for s in cfg.get("cn_universe") or settings.DEFAULT_CN_UNIVERSE:
                if s not in universe:
                    universe.append(s)

        date_str = market_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        dispatched: List[Dict[str, Any]] = []
        errors: List[Dict[str, str]] = []

        for sym in universe:
            try:
                scores = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
                if scores.get("data_quality", {}).get("score_status") == "UNAVAILABLE":
                    continue
                decision = DecisionMatrixEngine.evaluate(sym, scores)
                level = decision.get("level")
                if level in ("L1", "L2"):
                    alert_type = f"{level}_{decision.get('type', 'SIGNAL')}"
                    title = decision.get("title") or f"{level} · {sym}"
                    body = (
                        f"{decision.get('rationale')}\n"
                        f"价格: {scores.get('price')} {scores.get('currency') or 'USD'} | "
                        f"价值:{scores['investment_score']} 时机:{scores['timing_score']} 风险:{scores['risk_score']}"
                    )
                    res = self.dispatch_alert(
                        symbol=sym,
                        alert_type=alert_type,
                        title=title,
                        body=body,
                        market_date=date_str,
                        dedupe=True,
                    )
                    dispatched.append(res)
            except Exception as e:
                errors.append({"symbol": sym, "error": type(e).__name__})

        return {
            "market_date": date_str,
            "scanned_count": len(universe),
            "triggered_count": len(dispatched),
            "dispatched": dispatched,
            "errors": errors,
        }


dispatcher = AlertDispatcher()
