"""Structural validation for outbound provider responses.

HTTP 2xx only means a provider answered. These validators decide whether the
payload proves acceptance, extract only real upstream message identifiers, and
let callers persist an explicit failure for malformed or contradictory bodies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from sentinel.delivery_status import FAILED, PROVIDER_ACCEPTED


@dataclass(frozen=True)
class ProviderAcceptance:
    status: str
    message_id: Optional[str] = None
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.status == PROVIDER_ACCEPTED


def _accepted(message_id: Any = None) -> ProviderAcceptance:
    return ProviderAcceptance(PROVIDER_ACCEPTED, _message_id(message_id))


def _failed(error: str) -> ProviderAcceptance:
    return ProviderAcceptance(FAILED, None, error)


def _message_id(value: Any) -> Optional[str]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (str, int)):
        text = str(value).strip()
        return text[:128] if text else None
    return None


def _nested_message_id(data: Any) -> Optional[str]:
    if not isinstance(data, dict):
        return None
    direct = _message_id(data.get("id")) or _message_id(data.get("message_id"))
    if direct:
        return direct
    for key in ("data", "result"):
        nested = data.get(key)
        if isinstance(nested, dict):
            found = _message_id(nested.get("id")) or _message_id(nested.get("message_id"))
            if found:
                return found
        else:
            found = _message_id(nested)
            if found:
                return found
    return None


def _json_body(resp: Any) -> tuple[bool, Any, Optional[str]]:
    try:
        body = resp.json()
    except Exception as exc:
        text = getattr(resp, "text", "")
        if isinstance(text, str) and not text.strip():
            return True, None, None
        return False, None, f"响应不是合法 JSON（{type(exc).__name__}）"
    if body is None:
        return True, None, None
    if not isinstance(body, (dict, list)):
        return False, None, "响应 JSON 顶层必须是对象或数组"
    return True, body, None


def _error_detail(body: Any) -> str:
    if isinstance(body, dict):
        for key in ("message", "msg", "error", "description", "errmsg", "StatusMessage"):
            value = body.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:240]
    return ""


def _http_failure(provider: str, resp: Any, body: Any = None) -> ProviderAcceptance:
    status_code = getattr(resp, "status_code", "unknown")
    detail = _error_detail(body)
    suffix = f": {detail}" if detail else ""
    return _failed(f"{provider} HTTP {status_code}{suffix}")


def validate_resend(resp: Any) -> ProviderAcceptance:
    status_code = int(getattr(resp, "status_code", 0) or 0)
    ok_json, body, json_error = _json_body(resp)
    if not 200 <= status_code < 300:
        return _http_failure("Resend", resp, body if ok_json else None)
    if not ok_json:
        return _failed(f"Resend {json_error}")
    message_id = _nested_message_id(body)
    if not isinstance(body, dict) or not message_id:
        return _failed("Resend 响应缺少真实 message id，按失败处理")
    return _accepted(message_id)


def validate_pushplus(resp: Any) -> ProviderAcceptance:
    status_code = int(getattr(resp, "status_code", 0) or 0)
    ok_json, body, json_error = _json_body(resp)
    if not 200 <= status_code < 300:
        return _http_failure("PushPlus", resp, body if ok_json else None)
    if not ok_json:
        return _failed(f"PushPlus {json_error}")
    if not isinstance(body, dict) or "code" not in body:
        return _failed("PushPlus 响应缺少 code 字段，按失败处理")
    if body.get("code") not in (200, "200"):
        detail = _error_detail(body)
        suffix = f": {detail}" if detail else ""
        return _failed(f"PushPlus code {body.get('code')}{suffix}")
    return _accepted(_nested_message_id(body))


def validate_discord(resp: Any) -> ProviderAcceptance:
    status_code = int(getattr(resp, "status_code", 0) or 0)
    if not 200 <= status_code < 300:
        ok_json, body, _ = _json_body(resp)
        return _http_failure("Discord", resp, body if ok_json else None)
    if status_code == 204:
        return _accepted()
    ok_json, body, json_error = _json_body(resp)
    if not ok_json:
        return _failed(f"Discord {json_error}")
    if body is None:
        return _failed("Discord 2xx 响应为空，按结构异常处理")
    if not isinstance(body, dict):
        return _failed("Discord 响应 JSON 顶层必须是对象")
    return _accepted(_nested_message_id(body))


def _validate_bark_body(body: Any) -> ProviderAcceptance:
    if not isinstance(body, dict) or "code" not in body:
        return _failed("Bark 响应缺少 code 字段，按失败处理")
    if body.get("code") not in (200, "200"):
        detail = _error_detail(body)
        suffix = f": {detail}" if detail else ""
        return _failed(f"Bark code {body.get('code')}{suffix}")
    return _accepted(_nested_message_id(body))


def validate_bark(resp: Any) -> ProviderAcceptance:
    status_code = int(getattr(resp, "status_code", 0) or 0)
    ok_json, body, json_error = _json_body(resp)
    if not 200 <= status_code < 300:
        return _http_failure("Bark", resp, body if ok_json else None)
    if not ok_json:
        return _failed(f"Bark {json_error}")
    return _validate_bark_body(body)


def validate_telegram(resp: Any) -> ProviderAcceptance:
    status_code = int(getattr(resp, "status_code", 0) or 0)
    ok_json, body, json_error = _json_body(resp)
    if not 200 <= status_code < 300:
        return _http_failure("Telegram", resp, body if ok_json else None)
    if not ok_json:
        return _failed(f"Telegram {json_error}")
    if not isinstance(body, dict) or body.get("ok") is not True:
        detail = _error_detail(body)
        suffix = f": {detail}" if detail else ""
        return _failed(f"Telegram 响应未确认成功{suffix}")
    result = body.get("result")
    message_id = _nested_message_id(result if isinstance(result, dict) else body)
    if not message_id:
        return _failed("Telegram 响应缺少真实 message_id，按失败处理")
    return _accepted(message_id)


def _validate_feishu(body: Any) -> ProviderAcceptance:
    if not isinstance(body, dict):
        return _failed("飞书 Webhook 响应 JSON 顶层必须是对象")
    if "code" in body:
        code = body.get("code")
    elif "StatusCode" in body:
        code = body.get("StatusCode")
    else:
        return _failed("飞书 Webhook 响应缺少 code/StatusCode 字段")
    if code not in (0, "0", 200, "200"):
        detail = _error_detail(body)
        suffix = f": {detail}" if detail else ""
        return _failed(f"飞书 Webhook 返回错误码 {code}{suffix}")
    return _accepted(_nested_message_id(body))


def _validate_dingtalk(body: Any) -> ProviderAcceptance:
    if not isinstance(body, dict) or "errcode" not in body:
        return _failed("钉钉 Webhook 响应缺少 errcode 字段")
    if body.get("errcode") not in (0, "0"):
        detail = _error_detail(body)
        suffix = f": {detail}" if detail else ""
        return _failed(f"钉钉 Webhook 返回错误码 {body.get('errcode')}{suffix}")
    return _accepted(_nested_message_id(body))


def _validate_generic(body: Any) -> ProviderAcceptance:
    if not isinstance(body, (dict, list)):
        return _failed("通用 Webhook 响应 JSON 顶层必须是对象或数组")
    if isinstance(body, dict):
        if body.get("ok") is False or body.get("success") is False:
            return _failed("通用 Webhook 明确返回失败")
        if "errcode" in body and body.get("errcode") not in (0, "0"):
            return _failed(f"通用 Webhook 返回错误码 {body.get('errcode')}")
        if "code" in body and body.get("code") not in (0, "0", 200, "200"):
            return _failed(f"通用 Webhook 返回错误码 {body.get('code')}")
    return _accepted(_nested_message_id(body))


def validate_saved_webhook(provider: str, resp: Any) -> ProviderAcceptance:
    provider_norm = str(provider or "generic_json").strip().lower()
    status_code = int(getattr(resp, "status_code", 0) or 0)
    ok_json, body, json_error = _json_body(resp)
    if not 200 <= status_code < 300:
        return _http_failure(f"{provider_norm} Webhook", resp, body if ok_json else None)
    if not ok_json:
        return _failed(f"{provider_norm} Webhook {json_error}")
    if body is None:
        if provider_norm == "generic_json":
            return _accepted()
        return _failed(f"{provider_norm} Webhook 响应为空，缺少必要状态字段")
    if provider_norm == "feishu":
        return _validate_feishu(body)
    if provider_norm == "dingtalk":
        return _validate_dingtalk(body)
    if provider_norm == "bark":
        return _validate_bark_body(body)
    if provider_norm == "telegram":
        return validate_telegram(resp)
    return _validate_generic(body)
