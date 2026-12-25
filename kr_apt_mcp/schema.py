"""Tool definitions (MCP tools/list JSON Schema + outputSchema), strict argument validation,
and dispatcher. Every tool is strictly read-only."""
from __future__ import annotations

import json
import math
import re
from typing import Any, Dict

from .data import ApiError, Dataset

TOOL_NAMES = ("search_complex", "get_complex_metrics", "recommend_by_budget", "list_regions")

# Strict input bounds applied before any tool runs (defense in depth on top of data.py checks).
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
MAX_ARG_KEYS = 16
MAX_STRING_LEN = {
    "q": 100, "sido": 20, "region": 50, "sort": 30, "age_profile": 20,
    "id": 40, "kapt_code": 20, "name": 100,
}
AXIS_KEYS = ("school", "care", "transit", "life", "housing")


def sanitize_text(value: Any, max_len: int = 60) -> str:
    """Remove control characters and truncate untrusted text before echoing it in an error message."""
    s = _CTRL_RE.sub(" ", str(value))
    s = " ".join(s.split())
    return s[:max_len] + ("\u2026" if len(s) > max_len else "")

_META_PROP = {"type": "object", "description": "Dataset metadata: version, data_as_of, attribution, licenses, disclaimer."}
_LINKS_PROP = {
    "type": "object",
    "description": (
        "Companion-site CTA links (all free, 0 KRW): hakgun (https://hakgun.pages.dev/), wizard "
        "(https://hakgun.pages.dev/#recommendHero, 3-step recommendation wizard), directory "
        "(https://hakgun.pages.dev/region/), fee_meter (https://apt-fee-meter.pages.dev/, 관리비미터), "
        "littly (https://litt.ly/cranbeldor). Every complex card also carries url (= 학군 pSEO page "
        "https://hakgun.pages.dev/apt/{complex_id}/), region_url, dong_url and, when available, fee_meter_url."
    ),
}

SEARCH_COMPLEX_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "q": {"type": "string", "maxLength": 100, "description": "Apartment complex name keyword in Korean (spaces/hyphens/dots/parentheses ignored; 에스클래스 = S클래스). Example: 중흥, 래미안, 힐스테이트."},
        "sido": {"type": "string", "description": "Province filter: 서울특별시 | 경기도 | 인천광역시 | 부산광역시 | 대구광역시 | 대전광역시 | 전남광주통합특별시(광주) | 울산광역시 | 세종특별자치시 | 수도권 (aliases: 서울, 경기, 인천, 부산, 대구, 대전, 광주, 울산, 세종; omit or 'all' for every region)."},
        "region": {"type": "string", "description": "City/district filter: region id (e.g. bp, g41111) or label (e.g. 부평구, 수원시 장안구). Use list_regions for ids."},
        "budget_max_eok": {"type": "number", "minimum": 0, "description": "Maximum 84m2-converted reference price in 억원 (100 million KRW), e.g. 5 = 5억. Basis: exclusive-area median resale price per 3.3m2 (10,000 KRW) × 84 ÷ 3.3058 ÷ 10,000. Not an actual 84m2 transaction."},
        "budget_min_eok": {"type": "number", "minimum": 0, "description": "Minimum 84m2-converted reference price in 억원."},
        "min_school_score": {"type": "number", "minimum": 0, "maximum": 100, "description": "Minimum school/academy axis percentile score (0-100)."},
        "min_balance_score": {"type": "number", "minimum": 0, "maximum": 100, "description": "Minimum 5-axis balance percentile score (0-100)."},
        "max_maint_fee_84": {"type": "number", "minimum": 0, "description": "Maximum monthly common-area maintenance fee for 84m2 BILLED area in KRW (K-apt; excludes individual utilities and reserve fund). Example: 90000."},
        "min_households": {"type": "integer", "minimum": 0, "description": "Minimum number of households."},
        "built_after": {"type": "integer", "minimum": 1900, "maximum": 2100, "description": "Minimum completion year (e.g. 2015)."},
        "max_station_walk_min": {"type": "number", "minimum": 0, "description": "Maximum estimated walking minutes to the nearest subway station."},
        "sort": {"type": "string", "enum": ["relevance", "balance", "school", "care", "transit", "life", "housing", "price_asc", "price_desc", "households", "built_year", "maint_fee_asc", "academy_3km", "station_walk"], "description": "Sort order. Default: relevance when q is given, otherwise balance."},
        "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 20, "description": "Page size (1-25)."},
        "offset": {"type": "integer", "minimum": 0, "default": 0, "description": "Number of results to skip."},
    },
    "additionalProperties": False,
}

GET_COMPLEX_METRICS_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "description": "Complex id from search_complex (e.g. bp-101) or K-apt code (e.g. A44080402)."},
        "kapt_code": {"type": "string", "description": "K-apt complex code (alternative to id)."},
        "name": {"type": "string", "description": "Exact apartment complex name (alternative to id; ambiguous names return candidate ids)."},
    },
    "additionalProperties": False,
}

RECOMMEND_BY_BUDGET_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "budget_eok": {"type": "number", "minimum": 0, "description": "Maximum budget in 억원 for the 84m2-converted reference price (e.g. 5 = 5억, 10 = 10억). Omit for no budget limit."},
        "sido": {"type": "string", "description": "Province filter: 서울특별시 | 경기도 | 인천광역시 | 부산광역시 | 대구광역시 | 대전광역시 | 전남광주통합특별시(광주) | 울산광역시 | 세종특별자치시 | 수도권 (aliases: 서울, 경기, 인천, 부산, 대구, 대전, 광주, 울산, 세종, or all)."},
        "region": {"type": "string", "description": "City/district filter: region id (e.g. bp) or label (e.g. 부평구)."},
        "age_profile": {"type": "string", "enum": ["infant", "elem", "mid", "high", "plan"], "default": "plan", "description": "Weight preset: infant (toddler), elem (elementary), mid (middle school), high (high school), plan (5-axis balance). Ignored when weights is provided."},
        "school_weight": {"type": "number", "minimum": 0, "maximum": 1, "description": "Optional emphasis on the school/academy axis (0-1). final = round((1-school_weight) × base_score + school_weight × school_axis_score). Example: 0.5."},
        "weights": {
            "type": "object",
            "description": "Optional custom axis weights overriding age_profile, e.g. {\"school\":0.5,\"transit\":0.3,\"housing\":0.2}. Keys: school, care, transit, life, housing. Values > 0; normalized automatically.",
            "properties": {k: {"type": "number", "minimum": 0, "exclusiveMinimum": True} for k in ("school", "care", "transit", "life", "housing")},
            "additionalProperties": False,
        },
        "min_households": {"type": "integer", "minimum": 0, "description": "Optional minimum households filter."},
        "built_after": {"type": "integer", "minimum": 1900, "maximum": 2100, "description": "Optional minimum completion year filter."},
        "min_sale_count_3m": {"type": "integer", "minimum": 0, "description": "Optional minimum 3-month resale transaction count filter (liquidity)."},
        "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 10, "description": "Number of results to return (1-20)."},
        "offset": {"type": "integer", "minimum": 0, "default": 0, "description": "Number of sorted results to skip."},
    },
    "additionalProperties": False,
}

LIST_REGIONS_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "sido": {"type": "string", "description": "Optional province filter: 서울특별시 | 경기도 | 인천광역시 | 부산광역시 | 대구광역시 | 대전광역시 | 전남광주통합특별시(광주) | 울산광역시 | 세종특별자치시 | 수도권."},
    },
    "additionalProperties": False,
}

_SEARCH_OUTPUT = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean"}, "tool": {"type": "string"}, "query": {"type": "object"},
        "total": {"type": "integer"}, "count": {"type": "integer"}, "offset": {"type": "integer"},
        "limit": {"type": "integer"}, "has_more": {"type": "boolean"},
        "results": {"type": "array", "items": {"type": "object"}},
        "links": _LINKS_PROP,
        "meta": _META_PROP,
    },
    "required": ["ok", "tool", "total", "count", "results"],
}
_METRICS_OUTPUT = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}, "tool": {"type": "string"}, "complex": {"type": "object"}, "links": _LINKS_PROP, "meta": _META_PROP},
    "required": ["ok", "tool", "complex"],
}
_RECOMMEND_OUTPUT = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean"}, "tool": {"type": "string"}, "query": {"type": "object"},
        "total_candidates": {"type": "integer"}, "count": {"type": "integer"},
        "excluded": {"type": "object"}, "scoring": {"type": "object"},
        "results": {"type": "array", "items": {"type": "object"}}, "links": _LINKS_PROP, "meta": _META_PROP,
    },
    "required": ["ok", "tool", "total_candidates", "results"],
}
_REGIONS_OUTPUT = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}, "tool": {"type": "string"}, "count": {"type": "integer"}, "results": {"type": "array", "items": {"type": "object"}}, "links": _LINKS_PROP, "meta": _META_PROP},
    "required": ["ok", "tool", "count", "results"],
}

TOOLS = [
    {
        "name": "search_complex",
        "description": (
            "Search 12,501 apartment complexes in 93 city/district regions of Seoul, Gyeonggi, Incheon, Busan, Daegu, Daejeon, Gwangju, Ulsan and Sejong (South Korea) by Korean name, province/district, "
            "budget (84m2-converted reference price in 억원), maintenance fee, households, completion year, or percentile scores. "
            "Returns compact cards with MOLIT resale price, K-apt maintenance fee/parking, assigned elementary school, "
            "school/academy indicators, and 0-100 reference scores. Every card includes exact 학군 pSEO deep links: "
            "url (https://hakgun.pages.dev/apt/{id}/), region_url, dong_url, and fee_meter_url (관리비미터) when available; "
            "the response carries CTA links (recommendation wizard https://hakgun.pages.dev/#recommendHero, 관리비미터, "
            "리틀리 https://litt.ly/cranbeldor). Snapshot 2026-12-23."
        ),
        "inputSchema": SEARCH_COMPLEX_SCHEMA,
        "outputSchema": _SEARCH_OUTPUT,
        "annotations": {"title": "Search Korean apartment complexes", "readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "get_complex_metrics",
        "description": (
            "Get full metrics for one Korean apartment complex: MOLIT resale/jeonse/monthly transactions, K-apt common "
            "maintenance fee and reserve fund (84m2 billed-area basis), parking, school indicators (assigned elementary "
            "school, nearest middle/high school, advancement rates), academies, childcare, transit, living amenities, "
            "population, presale info, and percentile scores. Accepts complex id, K-apt code, or exact name. "
            "Includes exact 학군 pSEO deep links (url https://hakgun.pages.dev/apt/{id}/, region_url, dong_url, "
            "fee_meter_url when available) and CTA links in the response. Snapshot 2026-12-23."
        ),
        "inputSchema": GET_COMPLEX_METRICS_SCHEMA,
        "outputSchema": _METRICS_OUTPUT,
        "annotations": {"title": "Get one complex's full metrics", "readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "recommend_by_budget",
        "description": (
            "Sort apartment complexes within a budget and region by user-weighted percentile scores (a reference sorting tool, "
            "not a quality rating or recommendation). Choose an age profile (infant / elem / mid / high / plan) and optionally "
            "emphasize the school/academy axis with school_weight (0-1) or supply custom axis weights. Returns each item's "
            "order, score_breakdown, 84m2-converted price, maintenance fee, assigned school, exclusion counts, and exact "
            "학군 pSEO deep links (url https://hakgun.pages.dev/apt/{id}/, region_url, dong_url, fee_meter_url); "
            "the response carries CTA links (recommendation wizard, 관리비미터, 리틀리). Snapshot 2026-12-23."
        ),
        "inputSchema": RECOMMEND_BY_BUDGET_SCHEMA,
        "outputSchema": _RECOMMEND_OUTPUT,
        "annotations": {"title": "Sort complexes by budget and school weight", "readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "list_regions",
        "description": (
            "List the 93 city/district regions (region_id, Korean label, province) covered by the dataset, with the "
            "number of complexes in each, plus the exact 학군 pSEO region page url (https://hakgun.pages.dev/region/{region_slug}/) "
            "and dong_count. Use the returned region_id or label with search_complex and recommend_by_budget. "
            "The response carries CTA links (recommendation wizard, 관리비미터, 리틀리)."
        ),
        "inputSchema": LIST_REGIONS_SCHEMA,
        "outputSchema": _REGIONS_OUTPUT,
        "annotations": {"title": "List covered regions", "readOnlyHint": True, "idempotentHint": True, "openWorldHint": False},
    },
]


def tool_result_content(payload: dict) -> list:
    """MCP CallToolResult.content block: JSON text for maximum client compatibility."""
    return [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]


TOOL_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "search_complex": SEARCH_COMPLEX_SCHEMA,
    "get_complex_metrics": GET_COMPLEX_METRICS_SCHEMA,
    "recommend_by_budget": RECOMMEND_BY_BUDGET_SCHEMA,
    "list_regions": LIST_REGIONS_SCHEMA,
}


def _reject(name: str, message: str) -> None:
    raise ApiError("INVALID_ARGUMENT", f"'{name}' {message}", 400)


def validate_tool_arguments(name: str, arguments: Any) -> Dict[str, Any]:
    """Strictly validate tool arguments against the declared input schema.

    * unknown properties are rejected (additionalProperties: false)
    * types are exact (no implicit str()/float() coercion; bool is never a number)
    * strings: length cap, no control characters, trimmed
    * numbers: finite only; integer fields require JSON integers
    * weights: at most the 5 documented axes, finite numbers in [0, 1000], at least one > 0
    """
    if name not in TOOL_SCHEMAS:
        raise ApiError("UNKNOWN_TOOL", f"Unknown tool '{sanitize_text(name, 40)}'. Available: {', '.join(TOOL_NAMES)}.", 400)
    props = TOOL_SCHEMAS[name]["properties"]
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ApiError("INVALID_ARGUMENT", "arguments must be a JSON object.", 400)
    if len(arguments) > MAX_ARG_KEYS:
        raise ApiError("INVALID_ARGUMENT", f"Too many arguments (max {MAX_ARG_KEYS}).", 400)
    unknown = [k for k in arguments if k not in props]
    if unknown:
        shown = ", ".join(sanitize_text(k, 30) for k in sorted(unknown, key=str)[:5])
        raise ApiError("INVALID_ARGUMENT", f"Unknown argument(s): {shown}. Allowed: {', '.join(props)}.", 400)
    out: Dict[str, Any] = {}
    for k, v in arguments.items():
        if v is None:
            continue
        spec = props[k]
        typ = spec.get("type")
        if typ == "string":
            if not isinstance(v, str):
                _reject(k, "must be a string.")
            if _CTRL_RE.search(v):
                _reject(k, "contains control characters.")
            v = v.strip()
            max_len = spec.get("maxLength") or MAX_STRING_LEN.get(k, 100)
            if len(v) > max_len:
                _reject(k, f"must be {max_len} characters or fewer.")
            out[k] = v
        elif typ == "number":
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                _reject(k, "must be a number.")
            if not math.isfinite(v):
                _reject(k, "must be a finite number.")
            out[k] = v
        elif typ == "integer":
            if isinstance(v, bool) or not isinstance(v, int):
                _reject(k, "must be an integer.")
            out[k] = v
        elif typ == "object":
            if k != "weights":
                _reject(k, "must be an object.")
            if not isinstance(v, dict) or not v:
                _reject(k, "must be a non-empty object with keys among: school, care, transit, life, housing.")
            if len(v) > MAX_ARG_KEYS:
                _reject(k, f"accepts at most {len(AXIS_KEYS)} axes.")
            clean_w: Dict[str, float] = {}
            for ak, av in v.items():
                if not isinstance(ak, str) or ak not in AXIS_KEYS:
                    raise ApiError(
                        "INVALID_ARGUMENT",
                        f"Unknown axis '{sanitize_text(ak, 30)}' in weights. Valid: {', '.join(AXIS_KEYS)}.",
                        400,
                    )
                if isinstance(av, bool) or not isinstance(av, (int, float)) or not math.isfinite(av):
                    _reject(f"weights.{ak}", "must be a finite number.")
                if av < 0 or av > 1000:
                    _reject(f"weights.{ak}", "must be between 0 and 1000.")
                clean_w[ak] = av
            if not any(x > 0 for x in clean_w.values()):
                _reject(k, "must contain at least one positive axis weight.")
            out[k] = clean_w
        else:  # pragma: no cover - defensive
            _reject(k, "has an unsupported schema type.")
    return out


def call_tool(ds: Dataset, name: str, arguments: Dict[str, Any] | None) -> dict:
    args = validate_tool_arguments(name, arguments)
    if name == "search_complex":
        return ds.search_complex(**args)
    if name == "get_complex_metrics":
        return ds.get_complex_metrics(**args)
    if name == "recommend_by_budget":
        return ds.recommend_by_budget(**args)
    if name == "list_regions":
        return ds.list_regions(**args)
    raise ApiError("UNKNOWN_TOOL", f"Unknown tool '{name}'. Available: {', '.join(TOOL_NAMES)}.", 400)
