"""Declarative `# @param` parser and canonical code/parameter fingerprinting.

Inspired by QuantDinger's comment-based parameter metadata convention (Apache-2.0)
and extended with Chinese user-facing labels and descriptions so the frontend can
automatically render sliders, selectors, and optimization grids with zero hardcoding.

Supported header syntax::

    # @param bb_len int 20 range=10:80:5 label=布林周期 desc=计算均线和标准差的K线根数
    # @param bb_mult float 2.0 range=1.2:3.2:0.2 label=布林倍数
    # @param use_vol bool true label=开启放量确认
    # @param mode choice trend choices=trend,reversion label=运行模式
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from engine.contracts import ParamSpec, ParamType

_PARAM_LINE_RE = re.compile(r"^\s*#\s*@param\s+(.+)$")
_VALID_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,47}$")


def compute_code_hash(source_code: str) -> str:
    """Whitespace-normalized SHA-256 fingerprint for strategy/indicator sources."""
    normalized = str(source_code or "").strip().replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compute_params_signature(params: Optional[Mapping[str, Any]]) -> str:
    """Deterministic SHA-256 hash of effective parameter values."""
    canonical = json.dumps(dict(params or {}), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _parse_bool_literal(raw: str) -> bool:
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def _parse_range_token(raw: str) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    parts = [p.strip() for p in raw.split(":")]
    if len(parts) < 2:
        return None, None, None
    try:
        lo = float(parts[0])
        hi = float(parts[1])
        step = float(parts[2]) if len(parts) >= 3 and parts[2] else None
        if hi < lo:
            lo, hi = hi, lo
        if step is not None and step <= 0:
            step = None
        return lo, hi, step
    except ValueError:
        return None, None, None


def parse_param_headers(source_code: str) -> Tuple[ParamSpec, ...]:
    """Extract all `# @param` declarations from Python source code in declaration order."""
    specs: List[ParamSpec] = []
    seen = set()

    for line in str(source_code or "").splitlines():
        m = _PARAM_LINE_RE.match(line)
        if not m:
            continue
        body = m.group(1).strip()
        # Split first 3 mandatory tokens: name, type, default
        tokens = body.split()
        if len(tokens) < 3:
            continue
        name = tokens[0].strip()
        raw_type = tokens[1].strip().lower()
        raw_default = tokens[2].strip()
        if not _VALID_NAME_RE.match(name) or name in seen:
            continue
        if raw_type not in ("int", "float", "bool", "choice"):
            continue
        ptype: ParamType = raw_type  # type: ignore[assignment]

        # Extract optional key=value metadata while allowing spaces inside label/desc
        remainder = body[len(tokens[0]):].lstrip()
        remainder = remainder[len(tokens[1]):].lstrip()
        remainder = remainder[len(tokens[2]):].lstrip()

        meta: Dict[str, str] = {}
        key_matches = list(re.finditer(r"(?:^|\s)(range|choices|label|desc|optimizable)=", remainder))
        for idx, km in enumerate(key_matches):
            k = km.group(1)
            val_start = km.end()
            val_end = key_matches[idx + 1].start() if idx + 1 < len(key_matches) else len(remainder)
            meta[k] = remainder[val_start:val_end].strip().strip("\"'")

        min_val: Optional[float] = None
        max_val: Optional[float] = None
        step: Optional[float] = None
        choices: Tuple[Any, ...] = ()

        if "range" in meta:
            min_val, max_val, step = _parse_range_token(meta["range"])
        if "choices" in meta:
            choices = tuple(c.strip() for c in meta["choices"].split(",") if c.strip())

        try:
            if ptype == "int":
                default_val: Any = int(round(float(raw_default)))
            elif ptype == "float":
                default_val = float(raw_default)
            elif ptype == "bool":
                default_val = _parse_bool_literal(raw_default)
            else:
                default_val = raw_default
                if choices and default_val not in choices:
                    choices = (default_val, *choices)
        except ValueError:
            continue

        label_zh = meta.get("label") or name
        desc_zh = meta.get("desc") or ""
        optimizable = True
        if "optimizable" in meta:
            optimizable = _parse_bool_literal(meta["optimizable"])
        elif ptype == "bool":
            optimizable = True

        seen.add(name)
        specs.append(
            ParamSpec(
                name=name,
                param_type=ptype,
                default=default_val,
                label_zh=label_zh,
                description_zh=desc_zh,
                min_val=min_val,
                max_val=max_val,
                step=step,
                choices=choices,
                optimizable=optimizable,
            )
        )
    return tuple(specs)


def merge_and_coerce_params(
    specs: Sequence[ParamSpec],
    overrides: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Merge user overrides onto declared defaults with strict type & range clamping."""
    raw_map = dict(overrides or {})
    out: Dict[str, Any] = {}
    for spec in specs:
        if spec.name in raw_map:
            out[spec.name] = spec.coerce(raw_map[spec.name])
        else:
            out[spec.name] = spec.default
    return out


def expand_param_grid(
    specs: Sequence[ParamSpec],
    param_names: Optional[Sequence[str]] = None,
    *,
    max_points_per_param: int = 7,
) -> Dict[str, List[Any]]:
    """Expand declared parameter ranges into bounded candidate lists for Walk-Forward tuning."""
    wanted = set(param_names) if param_names else None
    grid: Dict[str, List[Any]] = {}
    for spec in specs:
        if wanted is not None and spec.name not in wanted:
            continue
        if not spec.optimizable:
            continue
        if spec.param_type == "bool":
            grid[spec.name] = [False, True]
            continue
        if spec.param_type == "choice" and spec.choices:
            grid[spec.name] = list(spec.choices)[:max_points_per_param]
            continue
        if spec.min_val is not None and spec.max_val is not None and spec.max_val > spec.min_val:
            lo = float(spec.min_val)
            hi = float(spec.max_val)
            step = float(spec.step) if spec.step else (hi - lo) / max(1, max_points_per_param - 1)
            pts: List[Any] = []
            cur = lo
            guard = 0
            while cur <= hi + 1e-9 and guard < 200:
                pts.append(int(round(cur)) if spec.param_type == "int" else round(cur, 4))
                cur += step
                guard += 1
            if len(pts) > max_points_per_param:
                # Evenly sample across full span while preserving endpoints and default
                indices = [
                    int(round(i * (len(pts) - 1) / (max_points_per_param - 1)))
                    for i in range(max_points_per_param)
                ]
                pts = [pts[i] for i in sorted(set(indices))]
            if spec.default not in pts:
                pts.append(spec.default)
                pts = sorted(set(pts))
            grid[spec.name] = pts
        else:
            grid[spec.name] = [spec.default]
    return grid
