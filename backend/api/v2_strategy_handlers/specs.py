"""Strategy specification validation and natural language drafts."""

from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional

import yaml
from fastapi import HTTPException, Request
from pydantic import ValidationError

from schemas.v2_quant import V2NlDraftRequest
from strategy_spec.nl_drafter import draft_strategy_spec_from_nl
from strategy_spec.schema_v2 import StrategySpecV2, compile_and_audit_spec, parse_strategy_spec_text


async def validate_strategy_spec(request: Request) -> Dict[str, Any]:
    """Validate & statically compile a JSON or YAML `StrategySpecV2` payload."""
    raw_bytes = await request.body()
    raw_text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not raw_text:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "EMPTY_SPEC_PAYLOAD",
                "valid": False,
                "message": "Request body cannot be empty; provide a JSON or YAML StrategySpecV2.",
                "violations": [],
                "violation_codes": ["EMPTY_SPEC_PAYLOAD"],
            },
        )

    spec_obj: Optional[StrategySpecV2] = None
    content_type = str(request.headers.get("content-type") or "").lower()

    try:
        if "yaml" in content_type or "text/plain" in content_type:
            spec_obj = parse_strategy_spec_text(raw_text)
        else:
            try:
                parsed = json.loads(raw_text)
            except json.JSONDecodeError:
                parsed = yaml.safe_load(raw_text)

            if isinstance(parsed, str):
                spec_obj = parse_strategy_spec_text(parsed)
            elif isinstance(parsed, Mapping):
                # Support wrapper envelopes: {"spec": {...}}, {"raw": "..."}, {"yaml": "..."}, {"spec_text": "..."}
                if "raw" in parsed and isinstance(parsed["raw"], str):
                    spec_obj = parse_strategy_spec_text(parsed["raw"])
                elif "yaml" in parsed and isinstance(parsed["yaml"], str):
                    spec_obj = parse_strategy_spec_text(parsed["yaml"])
                elif "spec_text" in parsed and isinstance(parsed["spec_text"], str):
                    spec_obj = parse_strategy_spec_text(parsed["spec_text"])
                elif "spec" in parsed:
                    inner = parsed["spec"]
                    if isinstance(inner, str):
                        spec_obj = parse_strategy_spec_text(inner)
                    elif isinstance(inner, Mapping):
                        spec_obj = StrategySpecV2.model_validate(dict(inner))
                    else:
                        raise ValueError("Envelope field 'spec' must be a mapping or JSON/YAML string")
                else:
                    spec_obj = StrategySpecV2.model_validate(dict(parsed))
            else:
                raise ValueError("StrategySpecV2 payload must be a JSON/YAML object or string")
    except (ValueError, ValidationError, yaml.YAMLError) as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "SPEC_PARSE_OR_SCHEMA_ERROR",
                "valid": False,
                "message": str(exc),
                "violations": [
                    {
                        "code": "SPEC_PARSE_OR_SCHEMA_ERROR",
                        "severity": "ERROR",
                        "field": "spec",
                        "message": str(exc),
                    }
                ],
                "violation_codes": ["SPEC_PARSE_OR_SCHEMA_ERROR"],
            },
        ) from exc

    audit = compile_and_audit_spec(spec_obj)
    if not audit.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "SPEC_AUDIT_FAILED",
                "valid": False,
                "effective_lifecycle_stage": audit.effective_lifecycle_stage,
                "formal_eligible": False,
                "nl_ai_locked_to_draft": audit.nl_ai_locked_to_draft,
                "violation_codes": [v.code for v in audit.violations],
                "violations": [v.model_dump() for v in audit.violations],
                "warnings": [w.model_dump() for w in audit.warnings],
            },
        )

    return {
        "valid": True,
        "snapshot_hash": audit.snapshot_hash,
        "effective_lifecycle_stage": audit.effective_lifecycle_stage,
        "formal_eligible": audit.formal_eligible,
        "nl_ai_locked_to_draft": audit.nl_ai_locked_to_draft,
        "compiled_ir": audit.compiled_ir.model_dump() if audit.compiled_ir else None,
        "violations": [],
        "warnings": [w.model_dump() for w in audit.warnings],
    }


def create_v2_nl_strategy_draft(req: V2NlDraftRequest) -> Dict[str, Any]:
    """Deterministically draft an L1 `dsl_ast` StrategySpec v2 from Chinese/English NL text.

    Runs full static compilation & dimensional/lookahead/cost audits and permanently locks
    `lifecycle_stage="RESEARCH_DRAFT"` (`formal_eligible=False`).
    """
    try:
        result = draft_strategy_spec_from_nl(
            prompt=req.prompt,
            symbol=req.symbol,
            timeframe=req.timeframe,
            market=req.market,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_NL_PROMPT",
                "valid": False,
                "lifecycle_stage": "RESEARCH_DRAFT",
                "formal_eligible": False,
                "nl_ai_locked_to_draft": True,
                "message": str(exc),
                "violations": [
                    {
                        "code": "INVALID_NL_PROMPT",
                        "severity": "ERROR",
                        "field": "prompt",
                        "message": str(exc),
                    }
                ],
                "violation_codes": ["INVALID_NL_PROMPT"],
            },
        ) from exc

    if not result["valid"]:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "NL_DRAFT_AUDIT_FAILED",
                "valid": False,
                "lifecycle_stage": "RESEARCH_DRAFT",
                "formal_eligible": False,
                "nl_ai_locked_to_draft": True,
                "detected_template": result["detected_template"],
                "violation_codes": [v["code"] for v in result["violations"]],
                "violations": result["violations"],
                "warnings": result["warnings"],
                "diagnostics_zh": result["diagnostics_zh"],
                "spec_yaml": result["spec_yaml"],
                "message": (
                    result["diagnostics_zh"][0]
                    if result["diagnostics_zh"]
                    else "NL draft rejected by static StrategySpec v2 auditor."
                ),
            },
        )

    return result
