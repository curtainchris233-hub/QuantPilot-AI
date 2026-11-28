#!/usr/bin/env python3
"""Deterministic OpenAPI 3.1 -> TypeScript 5.7 strict client & types generator (v4.5 E02 / A39).

Zero external npm/pip codegen dependencies. Preserves nullable unions (`| null`, never coercing
`null` to `0`), extensible string enum unions (`"REACHABLE" | ... | (string & {})`), safe UI enum
degradation helpers, and typed `AbortSignal`-aware request helpers.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
_IDENT_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


def _fmt_prop_key(name: str) -> str:
    return name if _IDENT_RE.match(name) else json.dumps(name, ensure_ascii=False)


def _dedupe_preserve_order(items: Sequence[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def schema_to_ts(schema: Any, indent: int = 0) -> str:
    """Convert an OpenAPI 3.1 / JSON Schema 2020-12 node into a strict TypeScript type expression."""
    if not isinstance(schema, dict) or not schema:
        return "unknown"

    if "$ref" in schema:
        ref = str(schema["$ref"])
        prefix = "#/components/schemas/"
        if ref.startswith(prefix):
            model_name = ref[len(prefix) :]
            return f'components["schemas"][{json.dumps(model_name)}]'
        return "unknown"

    if "const" in schema:
        return json.dumps(schema["const"], ensure_ascii=False)

    if "enum" in schema and isinstance(schema["enum"], list):
        vals = [json.dumps(v, ensure_ascii=False) for v in schema["enum"]]
        return " | ".join(_dedupe_preserve_order(vals)) if vals else "never"

    for union_kw in ("anyOf", "oneOf"):
        branches = schema.get(union_kw)
        if isinstance(branches, list) and branches:
            has_string_enum = any(
                isinstance(b, dict)
                and (b.get("type") == "string" or isinstance(b.get("enum"), list))
                and isinstance(b.get("enum"), list)
                and all(isinstance(x, str) for x in b["enum"])
                for b in branches
            )
            rendered_branches: List[str] = []
            for b in branches:
                if (
                    has_string_enum
                    and isinstance(b, dict)
                    and b.get("type") == "string"
                    and "enum" not in b
                    and "const" not in b
                ):
                    rendered_branches.append("(string & {})")
                else:
                    rendered_branches.append(schema_to_ts(b, indent=indent))
            deduped = _dedupe_preserve_order(rendered_branches)
            return " | ".join(deduped) if deduped else "unknown"

    if "allOf" in schema and isinstance(schema["allOf"], list) and schema["allOf"]:
        parts = _dedupe_preserve_order([schema_to_ts(b, indent=indent) for b in schema["allOf"]])
        return " & ".join(f"({p})" if " | " in p else p for p in parts)

    raw_type = schema.get("type")
    if isinstance(raw_type, list):
        sub_types: List[str] = []
        for t in raw_type:
            sub_schema = dict(schema)
            sub_schema["type"] = t
            sub_types.append(schema_to_ts(sub_schema, indent=indent))
        return " | ".join(_dedupe_preserve_order(sub_types))

    if raw_type == "null":
        return "null"
    if raw_type == "boolean":
        return "boolean"
    if raw_type in ("integer", "number"):
        return "number"
    if raw_type == "string":
        return "string"

    if raw_type == "array" or "items" in schema or "prefixItems" in schema:
        if isinstance(schema.get("prefixItems"), list):
            tuple_items = ", ".join(schema_to_ts(x, indent=indent) for x in schema["prefixItems"])
            return f"[{tuple_items}]"
        items_schema = schema.get("items")
        item_ts = schema_to_ts(items_schema, indent=indent) if items_schema is not None else "unknown"
        return f"Array<{item_ts}>"

    props = schema.get("properties")
    addl = schema.get("additionalProperties")
    if raw_type == "object" or isinstance(props, dict) or addl is not None:
        if isinstance(props, dict) and props:
            req_set = set(schema.get("required") or [])
            pad = " " * (indent + 2)
            close_pad = " " * indent
            lines = ["{"]
            for prop_name in sorted(props.keys()):
                prop_schema = props[prop_name]
                is_req = (prop_name in req_set) and not (
                    isinstance(prop_schema, dict) and "default" in prop_schema
                )
                opt_mark = "" if is_req else "?"
                prop_ts = schema_to_ts(prop_schema, indent=indent + 2)
                lines.append(f"{pad}{_fmt_prop_key(prop_name)}{opt_mark}: {prop_ts};")
            if addl is True:
                lines.append(f"{pad}[key: string]: unknown;")
            elif isinstance(addl, dict) and addl:
                addl_ts = schema_to_ts(addl, indent=indent + 2)
                lines.append(f"{pad}[key: string]: {addl_ts} | unknown;")
            lines.append(f"{close_pad}}}")
            return "\n".join(lines)

        if isinstance(addl, dict):
            val_ts = schema_to_ts(addl, indent=indent)
            return f"Record<string, {val_ts}>"
        return "Record<string, unknown>"

    return "unknown"


def _render_operation_parameters(params: Sequence[Dict[str, Any]], indent: int) -> str:
    grouped: Dict[str, List[Dict[str, Any]]] = {"path": [], "query": [], "header": []}
    for p in params:
        if not isinstance(p, dict):
            continue
        loc = str(p.get("in") or "")
        if loc in grouped:
            grouped[loc].append(p)

    pad = " " * indent
    lines = [f"{pad}parameters: {{"]
    for loc in ("path", "query", "header"):
        entries = grouped[loc]
        if not entries:
            lines.append(f"{pad}  {loc}?: never;")
            continue
        all_optional = all(not bool(e.get("required", False)) for e in entries)
        loc_opt = "?" if all_optional else ""
        lines.append(f"{pad}  {loc}{loc_opt}: {{")
        for e in sorted(entries, key=lambda x: str(x.get("name") or "")):
            pname = str(e.get("name") or "")
            preq = bool(e.get("required", False))
            pschema = e.get("schema") or {}
            pts = schema_to_ts(pschema, indent=indent + 4)
            lines.append(f"{pad}    {_fmt_prop_key(pname)}{'' if preq else '?'}: {pts};")
        lines.append(f"{pad}  }};")
    lines.append(f"{pad}}};")
    return "\n".join(lines)


def _render_request_body(req_body: Any, indent: int) -> str:
    pad = " " * indent
    if not isinstance(req_body, dict):
        return f"{pad}requestBody?: never;"
    content = req_body.get("content")
    if not isinstance(content, dict) or not content:
        return f"{pad}requestBody?: never;"
    required = bool(req_body.get("required", False))
    opt = "" if required else "?"
    lines = [f"{pad}requestBody{opt}: {{", f"{pad}  content: {{"]
    for media_type in sorted(content.keys()):
        media_obj = content[media_type] or {}
        m_ts = schema_to_ts(media_obj.get("schema") or {}, indent=indent + 4)
        lines.append(f"{pad}    {_fmt_prop_key(media_type)}: {m_ts};")
    lines.append(f"{pad}  }};")
    lines.append(f"{pad}}};")
    return "\n".join(lines)


def _render_responses(responses: Any, indent: int) -> str:
    pad = " " * indent
    if not isinstance(responses, dict) or not responses:
        return f"{pad}responses: Record<string, unknown>;"
    lines = [f"{pad}responses: {{"]
    for status_code in sorted(responses.keys(), key=str):
        resp_obj = responses[status_code] or {}
        content = resp_obj.get("content") if isinstance(resp_obj, dict) else None
        lines.append(f"{pad}  {_fmt_prop_key(str(status_code))}: {{")
        if isinstance(content, dict) and content:
            lines.append(f"{pad}    content: {{")
            for media_type in sorted(content.keys()):
                media_obj = content[media_type] or {}
                m_ts = schema_to_ts(media_obj.get("schema") or {}, indent=indent + 6)
                lines.append(f"{pad}      {_fmt_prop_key(media_type)}: {m_ts};")
            lines.append(f"{pad}    }};")
        else:
            lines.append(f"{pad}    content?: never;")
        lines.append(f"{pad}  }};")
    lines.append(f"{pad}}};")
    return "\n".join(lines)


def render_typescript_client(spec: Dict[str, Any]) -> str:
    """Deterministically generate frontend/src/lib/generated/openapi.ts from parsed OpenAPI dict."""
    openapi_ver = str(spec.get("openapi") or "3.1.0")
    info = spec.get("info") or {}
    schemas: Dict[str, Any] = ((spec.get("components") or {}).get("schemas") or {})
    paths_obj: Dict[str, Any] = spec.get("paths") or {}

    out: List[str] = [
        "/* eslint-disable */",
        "/* AUTO-GENERATED FROM openapi/openapi.json — DO NOT EDIT MANUALLY */",
        "",
        f"export const OPENAPI_VERSION = {json.dumps(openapi_ver)} as const;",
        "export const OPENAPI_INFO = {",
        f"  title: {json.dumps(str(info.get('title') or 'QuantPilot AI'), ensure_ascii=False)},",
        f"  version: {json.dumps(str(info.get('version') or '4.4.0'), ensure_ascii=False)},",
        "} as const;",
        "",
        "export interface components {",
        "  schemas: {",
    ]

    sorted_schema_names = sorted(schemas.keys())
    for sname in sorted_schema_names:
        sbody = schemas[sname]
        ts_expr = schema_to_ts(sbody, indent=4)
        out.append(f"    {_fmt_prop_key(sname)}: {ts_expr};")
    out.extend(
        [
            "  };",
            "}",
            "",
        ]
    )

    for sname in sorted_schema_names:
        if _IDENT_RE.match(sname):
            out.append(f'export type {sname} = components["schemas"][{json.dumps(sname)}];')
    out.append("")

    operations_map: List[tuple[str, Dict[str, Any]]] = []
    path_method_ops: Dict[str, List[tuple[str, str]]] = {}

    for path_key in sorted(paths_obj.keys()):
        path_item = paths_obj[path_key]
        if not isinstance(path_item, dict):
            continue
        shared_params = path_item.get("parameters") if isinstance(path_item.get("parameters"), list) else []
        method_entries: List[tuple[str, str]] = []
        for method in _HTTP_METHODS:
            op = path_item.get(method)
            if not isinstance(op, dict):
                continue
            raw_op_id = str(op.get("operationId") or f"{method}_{path_key}")
            merged_op = dict(op)
            op_params = op.get("parameters") if isinstance(op.get("parameters"), list) else []
            merged_op["_merged_parameters"] = [*shared_params, *op_params]
            operations_map.append((raw_op_id, merged_op))
            method_entries.append((method, raw_op_id))
        path_method_ops[path_key] = method_entries

    out.append("export interface operations {")
    for op_id, op_obj in sorted(operations_map, key=lambda item: item[0]):
        out.append(f"  {_fmt_prop_key(op_id)}: {{")
        out.append(_render_operation_parameters(op_obj.get("_merged_parameters") or [], indent=4))
        out.append(_render_request_body(op_obj.get("requestBody"), indent=4))
        out.append(_render_responses(op_obj.get("responses"), indent=4))
        out.append("  };")
    out.extend(["}", ""])

    out.append("export interface paths {")
    for path_key in sorted(path_method_ops.keys()):
        out.append(f"  {json.dumps(path_key)}: {{")
        for method, op_id in path_method_ops[path_key]:
            out.append(f'    {method}: operations[{json.dumps(op_id)}];')
        out.append("  };")
    out.extend(["}", ""])

    out.extend(
        [
            'export type Schema<K extends keyof components["schemas"]> = components["schemas"][K];',
            "",
            "type JsonResponseOf<Op> = Op extends { responses: infer R }",
            '  ? "200" extends keyof R',
            '    ? R["200"] extends { content: { "application/json": infer J } }',
            "      ? J",
            "      : unknown",
            '    : "201" extends keyof R',
            '      ? R["201"] extends { content: { "application/json": infer J2 } }',
            "        ? J2",
            "        : unknown",
            "      : unknown",
            "  : unknown;",
            "",
            "export type ApiJsonResponse<",
            "  P extends keyof paths,",
            "  M extends keyof paths[P],",
            "> = JsonResponseOf<paths[P][M]>;",
            "",
            "/**",
            " * Safely narrow or degrade unknown enum values in UI rendering without throwing (A39).",
            " * Formal execution callers should still reject `" + "UNKNOWN" + "` explicitly.",
            " */",
            "export function coerceKnownEnum<const T extends readonly string[]>(",
            "  value: string | null | undefined,",
            "  allowed: T,",
            '  fallback: T[number] | "UNKNOWN" = "UNKNOWN",',
            '): T[number] | "UNKNOWN" {',
            "  if (typeof value === \"string\" && (allowed as readonly string[]).includes(value)) {",
            "    return value as T[number];",
            "  }",
            "  return fallback;",
            "}",
            "",
            "/**",
            " * Preserve nullable numbers strictly (`null` stays `null`, never coerced to `0` — A39).",
            " */",
            "export function preserveNullableNumber(value: unknown): number | null {",
            "  if (value === null || value === undefined) return null;",
            "  if (typeof value === \"number\" && Number.isFinite(value)) return value;",
            "  return null;",
            "}",
            "",
            "export class OpenApiClientError extends Error {",
            "  readonly status: number;",
            "  readonly code: string;",
            "  readonly detail: unknown;",
            "  readonly payload: unknown;",
            "",
            "  constructor(status: number, code: string, message: string, detail?: unknown, payload?: unknown) {",
            "    super(message);",
            "    this.name = \"OpenApiClientError\";",
            "    this.status = status;",
            "    this.code = code;",
            "    this.detail = detail;",
            "    this.payload = payload;",
            "  }",
            "}",
            "",
            "export function buildOpenApiPath(",
            "  pathTemplate: string,",
            "  pathParams?: Record<string, string | number>,",
            "  query?: Record<string, string | number | boolean | null | undefined>,",
            "): string {",
            "  let resolved = pathTemplate;",
            "  if (pathParams) {",
            "    for (const [k, v] of Object.entries(pathParams)) {",
            "      resolved = resolved.replace(`{${k}}`, encodeURIComponent(String(v)));",
            "    }",
            "  }",
            "  if (query) {",
            "    const sp = new URLSearchParams();",
            "    for (const [k, v] of Object.entries(query)) {",
            "      if (v !== undefined && v !== null) {",
            "        sp.set(k, String(v));",
            "      }",
            "    }",
            "    const qs = sp.toString();",
            "    if (qs) resolved = `${resolved}?${qs}`;",
            "  }",
            "  return resolved;",
            "}",
            "",
            "export interface OpenApiRequestOptions {",
            "  baseUrl?: string;",
            "  mapToBffGateway?: boolean;",
            "  pathParams?: Record<string, string | number>;",
            "  query?: Record<string, string | number | boolean | null | undefined>;",
            "  body?: unknown;",
            "  headers?: HeadersInit;",
            "  signal?: AbortSignal;",
            "  fetchImpl?: typeof fetch;",
            "}",
            "",
            "export async function openapiFetch<",
            "  P extends keyof paths & string,",
            "  M extends keyof paths[P] & string,",
            ">(",
            "  path: P,",
            "  method: M,",
            "  options: OpenApiRequestOptions = {},",
            "): Promise<ApiJsonResponse<P, M>> {",
            "  const fetchFn = options.fetchImpl ?? fetch;",
            "  const rawPath = buildOpenApiPath(path, options.pathParams, options.query);",
            "  const useBff = options.mapToBffGateway ?? !options.baseUrl;",
            "  const finalUrl = useBff && rawPath.startsWith(\"/api/\")",
            "    ? `/api/qp/${rawPath.slice(5)}`",
            "    : `${(options.baseUrl ?? \"\").replace(/\\/+$/, \"\")}${rawPath}`;",
            "",
            "  const headers = new Headers(options.headers);",
            "  let serializedBody: BodyInit | undefined;",
            "  if (options.body !== undefined) {",
            "    if (!headers.has(\"content-type\")) {",
            "      headers.set(\"content-type\", \"application/json\");",
            "    }",
            "    serializedBody = JSON.stringify(options.body);",
            "  }",
            "",
            "  const resp = await fetchFn(finalUrl, {",
            "    method: method.toUpperCase(),",
            "    headers,",
            "    body: serializedBody,",
            "    cache: \"no-store\",",
            "    signal: options.signal,",
            "  });",
            "",
            "  const contentType = resp.headers.get(\"content-type\") || \"\";",
            "  const data: unknown = contentType.includes(\"application/json\")",
            "    ? await resp.json()",
            "    : await resp.text();",
            "",
            "  if (!resp.ok) {",
            "    const obj = typeof data === \"object\" && data !== null ? (data as Record<string, unknown>) : {};",
            "    const detail = obj.detail;",
            "    const detailObj =",
            "      typeof detail === \"object\" && detail !== null ? (detail as Record<string, unknown>) : null;",
            "    const code =",
            "      (typeof obj.code === \"string\" && obj.code) ||",
            "      (detailObj && typeof detailObj.code === \"string\" ? detailObj.code : \"HTTP_ERROR\");",
            "    const msg =",
            "      (detailObj && typeof detailObj.message === \"string\" && detailObj.message) ||",
            "      (typeof detail === \"string\" && detail) ||",
            "      `HTTP ${resp.status}`;",
            "    throw new OpenApiClientError(resp.status, code, msg, detail, data);",
            "  }",
            "",
            "  return data as ApiJsonResponse<P, M>;",
            "}",
            "",
            "export function createQuantPilotOpenApiClient(defaults: Omit<OpenApiRequestOptions, \"pathParams\" | \"query\" | \"body\" | \"signal\"> = {}) {",
            "  return {",
            "    request<P extends keyof paths & string, M extends keyof paths[P] & string>(",
            "      path: P,",
            "      method: M,",
            "      options: OpenApiRequestOptions = {},",
            "    ): Promise<ApiJsonResponse<P, M>> {",
            "      return openapiFetch(path, method, { ...defaults, ...options });",
            "    },",
            "  };",
            "}",
            "",
        ]
    )

    return "\n".join(out)


def generate_ts_file(openapi_path: Path, out_path: Path) -> Path:
    spec = json.loads(openapi_path.read_text(encoding="utf-8"))
    rendered = render_typescript_client(spec)
    resolved = out_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = resolved.parent / f".{resolved.name}.tmp"
    tmp_path.write_text(rendered, encoding="utf-8")
    os.replace(tmp_path, resolved)
    return resolved


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Generate TypeScript types & client from OpenAPI JSON.")
    parser.add_argument(
        "--openapi",
        default=str(REPO_ROOT / "openapi" / "openapi.json"),
        help="Input OpenAPI 3.1 JSON path (default: openapi/openapi.json)",
    )
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / "frontend" / "src" / "lib" / "generated" / "openapi.ts"),
        help="Output TypeScript file path (default: frontend/src/lib/generated/openapi.ts)",
    )
    args = parser.parse_args()
    in_path = Path(args.openapi)
    if not in_path.is_absolute():
        in_path = (Path.cwd() / in_path).resolve()
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = (Path.cwd() / out_path).resolve()

    written = generate_ts_file(in_path, out_path)
    print(f"Generated TypeScript OpenAPI client -> {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
