"""Data access layer for kr-apt-school-mcp.

Loads the normalized static snapshot (data/index.json.gz, data/details.json.gz, data/meta.json)
once and answers all queries in memory (single-digit milliseconds after warm-up).
No network access, no external API keys, no personal data.
"""
from __future__ import annotations

import gzip
import json
import math
import os
import re
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import PRODUCT, __version__

SIDO_ALIASES = {
    "서울특별시": "서울특별시", "서울": "서울특별시", "서울시": "서울특별시", "seoul": "서울특별시",
    "경기도": "경기도", "경기": "경기도", "경기특별자치도": "경기도", "gyeonggi": "경기도",
    "인천광역시": "인천광역시", "인천": "인천광역시", "인천시": "인천광역시", "incheon": "인천광역시",
    "부산광역시": "부산광역시", "부산": "부산광역시", "부산시": "부산광역시", "busan": "부산광역시",
    "대구광역시": "대구광역시", "대구": "대구광역시", "대구시": "대구광역시", "daegu": "대구광역시",
    "대전광역시": "대전광역시", "대전": "대전광역시", "대전시": "대전광역시", "daejeon": "대전광역시",
    "전남광주통합특별시": "전남광주통합특별시", "광주광역시": "전남광주통합특별시", "광주": "전남광주통합특별시", "gwangju": "전남광주통합특별시",
    "울산광역시": "울산광역시", "울산": "울산광역시", "울산시": "울산광역시", "ulsan": "울산광역시",
    "세종특별자치시": "세종특별자치시", "세종": "세종특별자치시", "세종시": "세종특별자치시", "sejong": "세종특별자치시",
    "수도권": "수도권", "수도권 전체": "수도권", "metro": "수도권",
}
ALL_SIDO_VALUES = {"all", "전체", ""}
METRO_SIDOS = {"서울특별시", "경기도", "인천광역시"}


def _sido_match(filter_sido: Optional[str], sido: Optional[str]) -> bool:
    """sido 필터 일치 여부. '수도권' 은 서울·경기·인천 3개 시·도만 매칭한다."""
    if filter_sido is None:
        return True
    if filter_sido == "수도권":
        return sido in METRO_SIDOS
    return sido == filter_sido

PROFILE_FIELD_NAMES = {
    "ae": "assigned_elem_dist_m", "epc": "assigned_elem_per_class", "acad3": "academy_3km",
    "ac3": "academy_course_3km", "aa3": "academy_arts_3km", "lib": "library_dist_m", "park": "park_dist_m",
    "dc": "daycare_1km", "kc": "kinder_1km", "kdn": "kinder_nearest_m", "ped": "pediatric_clinic_1km",
    "msr": "mid_special_private_rate", "mtps": "mid_students_per_teacher", "station": "station_dist_m",
    "st3": "study_cafe_3km", "u4": "general_high_univ4y_rate", "hpc": "high_per_class",
    "elem": "elem_dist_m", "mid": "mid_dist_m", "high": "high_dist_m", "walk": "station_walk_min",
    "lines": "lines_1_5km_cnt", "stn": "stations_1_5km_cnt", "mart": "mart_convenience_500m",
    "pharm": "pharmacy_1km", "hh": "households", "yr": "built_year", "pp": "parking_per_household",
}

AXIS_KEYS = ("school", "care", "transit", "life", "housing")
PROFILE_KEYS = ("infant", "elem", "mid", "high", "plan")

# Companion-site CTA links embedded in every tool response (all free, 0 KRW).
COMPANION_CTA = {
    "hakgun": "https://hakgun.pages.dev/",
    "wizard": "https://hakgun.pages.dev/#recommendHero",
    "directory": "https://hakgun.pages.dev/region/",
    "fee_meter": "https://apt-fee-meter.pages.dev/",
    "littly": "https://litt.ly/cranbeldor",
}
PSEO_LINKS_NOTE = (
    "Every complex card carries precomputed deep links into the companion 학군 pSEO pages "
    "(url = https://hakgun.pages.dev/apt/{complex_id}/, region_url, dong_url) and, when the complex has a "
    "관리비미터 page, fee_meter_url. Top-level 'links' are CTA links for the 학군 recommendation wizard, "
    "관리비미터 and the 리틀리 store. All companion sites are free (0 KRW)."
)

SORT_KEYS = {
    "relevance": None,
    "balance": ("scores.balance", -1),
    "school": ("scores.school", -1),
    "care": ("scores.care", -1),
    "transit": ("scores.transit", -1),
    "life": ("scores.life", -1),
    "housing": ("scores.housing", -1),
    "price_asc": ("price.price_84m2_eok", 1),
    "price_desc": ("price.price_84m2_eok", -1),
    "households": ("households", -1),
    "built_year": ("built_year", -1),
    "maint_fee_asc": ("maintenance.common_maint_fee_84m2_krw", 1),
    "academy_3km": ("academy.academy_3km", -1),
    "station_walk": ("transit.station_walk_min", 1),
}


class ApiError(Exception):
    """Structured error carried to REST / MCP / CLI layers."""

    def __init__(self, code: str, message: str, status: int = 400, details: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}

    def to_dict(self) -> dict:
        d = {"code": self.code, "message": self.message}
        if self.details:
            d["details"] = self.details
        return d


_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _echo(value: Any, max_len: int = 40) -> str:
    """Sanitize untrusted input before echoing it inside an error message (no control chars, bounded)."""
    s = _CTRL_RE.sub(" ", str(value))
    s = " ".join(s.split())
    return s[:max_len] + ("\u2026" if len(s) > max_len else "")


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and not (
        isinstance(v, float) and (math.isnan(v) or math.isinf(v))
    )


def _norm_name(s: str) -> str:
    """Normalize a Korean apartment name for forgiving substring search."""
    if not s:
        return ""
    s = s.lower().strip()
    s = re.sub(r"에스\s*[-.]?\s*클래스", "s클래스", s)
    s = re.sub(r"[\s\.\-_·'\"()\[\],/]", "", s)
    return s


def _js_round(x: float) -> int:
    return int(math.floor(x + 0.5))


def _get_path(d: dict, dotted: str) -> Any:
    cur: Any = d
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def default_data_dir() -> str:
    env = os.environ.get("KR_APT_MCP_DATA_DIR")
    if env:
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(os.path.dirname(here), "data"),  # project_root/data (normal layout)
        os.path.join(here, "data"),                  # package_data fallback
        os.path.join(os.getcwd(), "data"),           # cwd/data fallback
    ]
    for c in candidates:
        if os.path.isfile(os.path.join(c, "index.json.gz")):
            return c
    return candidates[0]


class Dataset:
    """In-memory dataset with lazy full-detail loading."""

    def __init__(self, data_dir: Optional[str] = None):
        self.data_dir = data_dir or default_data_dir()
        idx_path = os.path.join(self.data_dir, "index.json.gz")
        if not os.path.isfile(idx_path):
            raise FileNotFoundError(
                f"Dataset not found at {idx_path}. Run scripts/build_data.py or set KR_APT_MCP_DATA_DIR."
            )
        t0 = time.perf_counter()
        with gzip.open(idx_path, "rt", encoding="utf-8") as f:
            idx_doc = json.load(f)
        with open(os.path.join(self.data_dir, "meta.json"), encoding="utf-8") as f:
            self.meta = json.load(f)
        try:
            with open(os.path.join(self.data_dir, "sources.json"), encoding="utf-8") as f:
                self.sources = json.load(f).get("sources", [])
        except FileNotFoundError:
            self.sources = []
        # Precomputed 학군 pSEO deep-link map (data/pseo_links.json.gz, optional):
        # complexes {id: url}, regions {id: {url, slug, dongs {dong: url}}}, fee_meter {base_url, kapt_codes}, cta.
        self.pseo: Optional[dict] = None
        pseo_path = os.path.join(self.data_dir, "pseo_links.json.gz")
        if os.path.isfile(pseo_path):
            try:
                with gzip.open(pseo_path, "rt", encoding="utf-8") as f:
                    self.pseo = json.load(f)
            except Exception:
                self.pseo = None
        self.pseo_complexes: Dict[str, str] = (self.pseo or {}).get("complexes") or {}
        self.pseo_regions: Dict[str, dict] = (self.pseo or {}).get("regions") or {}
        _fee = (self.pseo or {}).get("fee_meter") or {}
        self.pseo_fee_base: str = _fee.get("base_url") or "https://apt-fee-meter.pages.dev/complex/"
        self.pseo_fee_codes = set(_fee.get("kapt_codes") or [])
        self.pseo_cta: Dict[str, str] = {**COMPANION_CTA, **((self.pseo or {}).get("cta") or {})}
        self.regions: List[dict] = idx_doc.get("regions", [])
        self.region_by_id: Dict[str, dict] = {r["id"]: r for r in self.regions}
        self.items: List[dict] = idx_doc.get("items", [])
        self.by_id: Dict[str, dict] = {it["id"]: it for it in self.items}
        self.by_kapt: Dict[str, dict] = {
            it["kapt_code"]: it for it in self.items if it.get("kapt_code")
        }
        self._norm_names: List[Tuple[str, str, dict, float]] = [
            (it["id"], _norm_name(it.get("name") or ""), it, it.get("scores", {}).get("balance") or -1)
            for it in self.items
        ]
        self._details: Optional[Dict[str, dict]] = None
        self._details_lock = threading.Lock()
        self.load_ms = round((time.perf_counter() - t0) * 1000, 1)

    # ------------------------------------------------------------------ details
    def details(self) -> Dict[str, dict]:
        if self._details is None:
            with self._details_lock:
                if self._details is None:
                    t0 = time.perf_counter()
                    with gzip.open(os.path.join(self.data_dir, "details.json.gz"), "rt", encoding="utf-8") as f:
                        self._details = json.load(f).get("items", {})
                    self.details_load_ms = round((time.perf_counter() - t0) * 1000, 1)
        return self._details

    # ------------------------------------------------------------------ meta
    def meta_block(self) -> dict:
        return {
            "product": PRODUCT,
            "version": __version__,
            "dataset_version": self.meta.get("dataset_version"),
            "data_as_of": self.meta.get("data_as_of"),
            "price_window": self.meta.get("price_window"),
            "attribution": self.meta.get("attribution_required", []),
            "disclaimer": self.meta.get("disclaimer"),
            "licenses": self.meta.get("licenses", {}),
            "personal_data": "none",
        }

    def public_meta(self) -> dict:
        return {
            **self.meta_block(),
            "schema_version": self.meta.get("schema_version"),
            "built_at": self.meta.get("built_at"),
            "regions_count": self.meta.get("regions_count"),
            "coverage": self.meta.get("coverage", {}),
            "score_definition": self.meta.get("score_definition", {}),
            "field_dictionary": self.meta.get("field_dictionary", {}),
            "enum_dictionary": self.meta.get("enum_dictionary", {}),
            "data_quality_notes": self.meta.get("data_quality_notes", {}),
            "refresh_policy": self.meta.get("refresh_policy"),
            "no_bulk_extraction_note": self.meta.get("no_bulk_extraction_note"),
            "sources": self.sources,
            "pseo_links": {
                "note": PSEO_LINKS_NOTE,
                "counts": (self.pseo or {}).get("counts", {}),
                "patterns": (self.pseo or {}).get("patterns", {}),
                "cta": self.cta_links(),
            },
        }

    # ------------------------------------------------------------------ pSEO deep links
    def cta_links(self) -> dict:
        """Companion-site CTA links included in every tool response (학군 wizard, 관리비미터, 리틀리)."""
        return dict(self.pseo_cta)

    def region_url(self, region_id: Optional[str]) -> Optional[str]:
        if not region_id:
            return None
        return (self.pseo_regions.get(region_id) or {}).get("url")

    def _pseo_fields(self, it: dict) -> dict:
        """Exact deep links for one complex: 학군 pSEO page, region page, dong page, 관리비미터 page."""
        out: Dict[str, Any] = {}
        url = self.pseo_complexes.get(it["id"])
        if url:
            out["url"] = url
        reg = self.pseo_regions.get(it["region_id"]) or {}
        if reg.get("url"):
            out["region_url"] = reg["url"]
        dong_url = (reg.get("dongs") or {}).get(it.get("dong") or "")
        if dong_url:
            out["dong_url"] = dong_url
        kapt = it.get("kapt_code")
        if kapt and kapt in self.pseo_fee_codes:
            out["fee_meter_url"] = self.pseo_fee_base + kapt + "/"
        return out

    # ------------------------------------------------------------------ helpers
    def _resolve_sido(self, value: Any) -> Optional[str]:
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise ApiError("INVALID_ARGUMENT", "'sido' must be a string (서울특별시/경기도/인천광역시/부산광역시/대구광역시/대전광역시/전남광주통합특별시/울산광역시/세종특별자치시/수도권).")
        if _CTRL_RE.search(value):
            raise ApiError("INVALID_ARGUMENT", "'sido' contains control characters.")
        if len(value) > 20:
            raise ApiError("INVALID_ARGUMENT", "'sido' must be 20 characters or fewer.")
        s = value.strip()
        if s.lower() in ALL_SIDO_VALUES:
            return None
        key = s.lower()
        if key in SIDO_ALIASES:
            return SIDO_ALIASES[key]
        raise ApiError("INVALID_ARGUMENT", f"Unknown sido '{_echo(value)}'. Use 서울특별시/경기도/인천광역시/부산광역시/대구광역시/대전광역시/광주/울산광역시/세종특별자치시/수도권 (or aliases: 서울/경기/인천/부산/대구/대전/광주/울산/세종, or 'all').")

    def _resolve_region(self, value: Any) -> Optional[dict]:
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise ApiError("INVALID_ARGUMENT", "'region' must be a string (region id or label).")
        if _CTRL_RE.search(value):
            raise ApiError("INVALID_ARGUMENT", "'region' contains control characters.")
        if len(value) > 50:
            raise ApiError("INVALID_ARGUMENT", "'region' must be 50 characters or fewer.")
        s = value.strip()
        if s.lower() in ALL_SIDO_VALUES:
            return None
        if s in self.region_by_id:
            return self.region_by_id[s]
        for r in self.regions:
            if r.get("label") == s or r.get("label", "").split(" ")[-1] == s:
                return r
        cands = [r for r in self.regions if s in (r.get("label") or "")]
        if len(cands) == 1:
            return cands[0]
        if len(cands) > 1:
            raise ApiError(
                "INVALID_ARGUMENT",
                f"Region '{_echo(value)}' is ambiguous. Pick one of: {', '.join(r['id'] + '=' + r['label'] for r in cands[:10])}",
            )
        raise ApiError(
            "INVALID_ARGUMENT",
            f"Unknown region '{_echo(value)}'. Use list_regions to see valid region ids (e.g. bp=부평구, g41111=수원시 장안구) or a label like 부평구.",
        )

    @staticmethod
    def _parse_str(name: str, v: Any, max_len: int = 100) -> Optional[str]:
        if v is None or v == "":
            return None
        if not isinstance(v, str):
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be a string.")
        if _CTRL_RE.search(v):
            raise ApiError("INVALID_ARGUMENT", f"'{name}' contains control characters.")
        s = v.strip()
        if len(s) > max_len:
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be {max_len} characters or fewer.")
        return s

    @staticmethod
    def _parse_number(name: str, v: Any, lo: Optional[float] = None, hi: Optional[float] = None) -> Optional[float]:
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be a number.")
        try:
            f = float(v)
        except (TypeError, ValueError, OverflowError):
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be a number (got {_echo(v, 30)}).")
        if math.isnan(f) or math.isinf(f):
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be a finite number.")
        if lo is not None and f < lo:
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be >= {lo} (got {f}).")
        if hi is not None and f > hi:
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be <= {hi} (got {f}).")
        return f

    @staticmethod
    def _parse_int(name: str, v: Any, lo: Optional[int] = None, hi: Optional[int] = None) -> Optional[int]:
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be an integer.")
        try:
            f = float(v)
            if not math.isfinite(f) or f != int(f):
                raise ValueError()
            i = int(f)
        except (TypeError, ValueError, OverflowError):
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be an integer (got {_echo(v, 30)}).")
        if lo is not None and i < lo:
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be >= {lo} (got {i}).")
        if hi is not None and i > hi:
            raise ApiError("INVALID_ARGUMENT", f"'{name}' must be <= {hi} (got {i}).")
        return i

    def _card(self, it: dict) -> dict:
        """Compact result row for list queries (keeps responses token-efficient).

        Includes the exact 학군 pSEO deep links: url (complex page), region_url, dong_url, fee_meter_url.
        """
        card = {
            "id": it["id"],
            "kapt_code": it.get("kapt_code"),
            "name": it["name"],
            "sido": it["sido"],
            "region_id": it["region_id"],
            "region_label": it["region_label"],
            "gu": it["gu"],
            "dong": it["dong"],
            "road_address": it.get("road_address"),
            "lat": it.get("lat"),
            "lng": it.get("lng"),
            "coord_approx": it.get("coord_approx", False),
            "households": it.get("households"),
            "built_year": it.get("built_year"),
            "price_84m2_eok": it["price"]["price_84m2_eok"],
            "sale_median_3m_eok": it["price"]["sale_median_3m_eok"],
            "price_per_pyeong_10k_krw": it["price"]["price_per_pyeong_10k_krw"],
            "sale_count_3m": it["price"]["sale_count_3m"],
            "common_maint_fee_84m2_krw": it["maintenance"]["common_maint_fee_84m2_krw"],
            "parking_per_household": it["parking"]["parking_per_household"],
            "assigned_elem": it["school"]["assigned_elem"],
            "assigned_elem_dist_m": it["school"]["assigned_elem_dist_m"],
            "assigned_elem_per_class": it["school"]["assigned_elem_per_class"],
            "mid_special_private_rate": it["school"]["mid_special_private_rate"],
            "general_high_univ4y_rate": it["school"]["general_high_univ4y_rate"],
            "academy_3km": it["academy"]["academy_3km"],
            "station_walk_min": it["transit"]["station_walk_min"],
            "scores": it.get("scores"),
        }
        card.update(self._pseo_fields(it))
        if it.get("sido") == "인천광역시":
            card["data_quality"] = {"incheon_hira_amenities": True}
        return card

    # ------------------------------------------------------------------ search
    def search_complex(
        self,
        q: Optional[str] = None,
        sido: Optional[str] = None,
        region: Optional[str] = None,
        budget_max_eok: Optional[float] = None,
        budget_min_eok: Optional[float] = None,
        min_school_score: Optional[float] = None,
        min_balance_score: Optional[float] = None,
        max_maint_fee_84: Optional[float] = None,
        min_households: Optional[int] = None,
        built_after: Optional[int] = None,
        max_station_walk_min: Optional[float] = None,
        sort: Optional[str] = None,
        limit: Any = 20,
        offset: Any = 0,
    ) -> dict:
        sido_n = self._resolve_sido(sido)
        reg = self._resolve_region(region)
        q_s = self._parse_str("q", q, 100)
        if sort is not None and not isinstance(sort, str):
            raise ApiError("INVALID_ARGUMENT", "'sort' must be a string.")
        if isinstance(sort, str) and _CTRL_RE.search(sort):
            raise ApiError("INVALID_ARGUMENT", "'sort' contains control characters.")
        budget_max = self._parse_number("budget_max_eok", budget_max_eok, 0, 1000)
        budget_min = self._parse_number("budget_min_eok", budget_min_eok, 0, 1000)
        min_school = self._parse_number("min_school_score", min_school_score, 0, 100)
        min_balance = self._parse_number("min_balance_score", min_balance_score, 0, 100)
        max_fee = self._parse_number("max_maint_fee_84", max_maint_fee_84, 0, 10_000_000)
        min_hh = self._parse_int("min_households", min_households, 0, 100_000)
        built_after_i = self._parse_int("built_after", built_after, 1900, 2100)
        max_walk = self._parse_number("max_station_walk_min", max_station_walk_min, 0, 300)
        limit_i = self._parse_int("limit", limit if limit is not None else 20, 1, 25) or 20
        offset_i = self._parse_int("offset", offset if offset is not None else 0, 0, 250) or 0
        if budget_min is not None and budget_max is not None and budget_min > budget_max:
            raise ApiError("INVALID_ARGUMENT", "budget_min_eok cannot be greater than budget_max_eok.")
        sort_key = (sort or ("relevance" if q_s else "balance")).strip().lower()
        if sort_key not in SORT_KEYS:
            raise ApiError("INVALID_ARGUMENT", f"Unknown sort '{_echo(sort, 30)}'. Valid: {', '.join(SORT_KEYS)}.")

        q_raw = q_s or ""
        q_norm = _norm_name(q_raw)
        tokens = [_norm_name(t) for t in q_raw.split() if _norm_name(t)]
        if reg is not None and not _sido_match(sido_n, reg.get("sido")):
            raise ApiError("INVALID_ARGUMENT", f"region '{reg['label']}' is not in sido '{sido_n}'.")

        matched: List[Tuple[dict, int]] = []
        for cid, nn, it, _bal in self._norm_names:
            if not _sido_match(sido_n, it.get("sido")):
                continue
            if reg is not None and it.get("region_id") != reg["id"]:
                continue
            if tokens and not all(t in nn for t in tokens):
                continue
            p84 = it["price"]["price_84m2_eok"]
            if budget_max is not None:
                if p84 is None or p84 > budget_max + 1e-9:
                    continue
            if budget_min is not None:
                if p84 is None or p84 < budget_min - 1e-9:
                    continue
            if min_school is not None:
                sv = it["scores"].get("school")
                if sv is None or sv < min_school:
                    continue
            if min_balance is not None:
                bv = it["scores"].get("balance")
                if bv is None or bv < min_balance:
                    continue
            fee = it["maintenance"]["common_maint_fee_84m2_krw"]
            if max_fee is not None:
                if fee is None or fee > max_fee + 1e-9:
                    continue
            if min_hh is not None:
                hh = it.get("households")
                if hh is None or hh < min_hh:
                    continue
            if built_after_i is not None:
                yr = it.get("built_year")
                if yr is None or yr < built_after_i:
                    continue
            walk = it["transit"]["station_walk_min"]
            if max_walk is not None:
                if walk is None or walk > max_walk + 1e-9:
                    continue
            # relevance rank for name queries
            if q_norm:
                if nn == q_norm:
                    rank = 0
                elif nn.startswith(q_norm):
                    rank = 1
                elif q_norm in nn:
                    rank = 2
                else:
                    rank = 3
            else:
                rank = 0
            matched.append((it, rank))

        if sort_key == "relevance":
            if q_norm:
                def keyf(pair):
                    it, rank = pair
                    bal = _get_path(it, "scores.balance")
                    return (rank, -(bal if _is_num(bal) else -1), it["name"])
                matched.sort(key=keyf)
            else:
                def keyf(pair):
                    it, _ = pair
                    bal = _get_path(it, "scores.balance")
                    return (-(bal if _is_num(bal) else -1), it["name"])
                matched.sort(key=keyf)
        else:
            path, direction = SORT_KEYS[sort_key]
            def keyf(pair):
                it, _ = pair
                v = _get_path(it, path)
                if _is_num(v):
                    return (0, v * direction, it["name"])
                return (1, 0, it["name"])  # missing values last
            matched.sort(key=keyf)

        total = len(matched)
        page = matched[offset_i: offset_i + limit_i]
        rows = [self._card(it) for it, _ in page]
        return {
            "ok": True,
            "tool": "search_complex",
            "query": {
                "q": q_raw or None, "sido": sido_n, "region": reg["id"] if reg else None,
                "region_label": reg["label"] if reg else None,
                "region_url": self.region_url(reg["id"]) if reg else None,
                "budget_max_eok": budget_max, "budget_min_eok": budget_min,
                "min_school_score": min_school, "min_balance_score": min_balance,
                "max_maint_fee_84": max_fee, "min_households": min_hh, "built_after": built_after_i,
                "max_station_walk_min": max_walk, "sort": sort_key,
                "limit": limit_i, "offset": offset_i,
            },
            "total": total,
            "count": len(rows),
            "offset": offset_i,
            "limit": limit_i,
            "has_more": offset_i + len(rows) < total,
            "results": rows,
            "links": self.cta_links(),
            "meta": self.meta_block(),
        }

    # ------------------------------------------------------------------ metrics
    def _find_complex(self, complex_id: Optional[str], kapt_code: Optional[str], name: Optional[str]) -> dict:
        complex_id = self._parse_str("id", complex_id, 40)
        kapt_code = self._parse_str("kapt_code", kapt_code, 20)
        name = self._parse_str("name", name, 100)
        if complex_id:
            it = self.by_id.get(complex_id)
            if it:
                return it
            it = self.by_kapt.get(complex_id)
            if it:
                return it
            raise ApiError("NOT_FOUND", f"No complex with id '{_echo(complex_id)}'. Use search_complex to find an id.", 404)
        if kapt_code:
            it = self.by_kapt.get(kapt_code)
            if it:
                return it
            raise ApiError("NOT_FOUND", f"No complex with kapt_code '{_echo(kapt_code)}'.", 404)
        if name:
            qn = _norm_name(name)
            exact = [it for _, nn, it, _ in self._norm_names if nn == qn]
            if len(exact) == 1:
                return exact[0]
            if len(exact) > 1:
                raise ApiError(
                    "AMBIGUOUS_MATCH",
                    f"name '{_echo(name)}' matches {len(exact)} complexes. Pass id instead: " + ", ".join(x["id"] for x in exact[:10]),
                    400, {"candidates": [{"id": x["id"], "name": x["name"], "gu": x["gu"], "dong": x["dong"]} for x in exact[:10]]},
                )
            part = [(it, bal) for _, nn, it, bal in self._norm_names if qn and qn in nn]
            if len(part) == 1:
                return part[0][0]
            if len(part) > 1:
                part.sort(key=lambda x: (-(x[1] if _is_num(x[1]) else -1), x[0]["name"]))
                raise ApiError(
                    "AMBIGUOUS_MATCH",
                    f"name '{_echo(name)}' partially matches {len(part)} complexes. Pass id instead: " + ", ".join(x[0]["id"] for x in part[:10]),
                    400, {"candidates": [{"id": x[0]["id"], "name": x[0]["name"], "gu": x[0]["gu"], "dong": x[0]["dong"]} for x in part[:10]]},
                )
            raise ApiError("NOT_FOUND", f"No complex matching name '{_echo(name)}'.", 404)
        raise ApiError("INVALID_ARGUMENT", "Provide 'id' (site id or kapt_code), 'kapt_code', or 'name'.")

    def get_complex_metrics(
        self,
        id: Optional[str] = None,
        kapt_code: Optional[str] = None,
        name: Optional[str] = None,
    ) -> dict:
        it = self._find_complex(id, kapt_code, name)
        d = self.details().get(it["id"], {})
        sc = d.get("school") or {}
        ac = d.get("academy") or {}
        dc = d.get("daycare") or {}
        kd = d.get("kinder") or {}
        tr = d.get("transit") or {}
        st = d.get("study") or {}
        lf = d.get("life") or {}
        kp = d.get("kapt") or {}
        co = d.get("cost") or {}
        rt = d.get("rt") or {}
        pp = d.get("pop") or {}
        ps = d.get("pre_sale")
        krf = d.get("kinder_region_fee") or {}

        # K-apt 10 cost items -> readable English keys
        by = co.get("by") if isinstance(co.get("by"), dict) else {}
        breakdown = {}
        for src_k, dst_k in (
            ("labor", "labor_krw"), ("ofcrk", "office_supplies_krw"), ("taxdue", "taxes_and_dues_krw"),
            ("clothing", "uniforms_krw"), ("vhcle", "vehicle_maintenance_krw"), ("etc", "other_krw"),
            ("cleaning", "cleaning_krw"), ("guard", "security_guard_krw"), ("disinfection", "disinfection_krw"),
            ("elevator", "elevator_krw"),
        ):
            if src_k in by:
                breakdown[dst_k] = by.get(src_k)

        months = [f"2026-{m:02d}" for m in range(1, 13)]
        raw_series = rt.get("rt_monthly_pp") if isinstance(rt.get("rt_monthly_pp"), list) else []
        monthly_series = [
            {"month": months[i], "price_per_pyeong_10k_krw": (raw_series[i] if i < len(raw_series) else None)}
            for i in range(len(months))
        ]
        latest_ym = rt.get("rt_latest_ym")
        if not latest_ym and rt.get("rt_latest_date"):
            latest_ym = str(rt.get("rt_latest_date"))[:7]

        def _int_or_float(v):
            if not _is_num(v):
                return v
            r = round(v)
            return int(r) if abs(v - r) < 1e-9 else v

        kf = krf.get("private") if isinstance(krf.get("private"), dict) else {}
        is_incheon = it.get("sido") == "인천광역시"

        complex_obj = {
            "id": it["id"],
            "kapt_code": it.get("kapt_code"),
            "name": it["name"],
            "sido": it["sido"],
            "region_id": it["region_id"],
            "region_label": it["region_label"],
            "gu": it["gu"],
            "dong": it["dong"],
            "road_address": it.get("road_address"),
            "lat": it.get("lat"),
            "lng": it.get("lng"),
            "coord_approx": it.get("coord_approx", False),
            "is_presale_or_upcoming": bool(d.get("presale_only") or ps or d.get("move_in")),
            "move_in_month": d.get("move_in") or (ps or {}).get("move_in"),
            "basic": {
                "households": it.get("households"),
                "built_year": it.get("built_year"),
                "floors_max": it.get("floors_max"),
                "dongs": it.get("dongs"),
                "heating": kp.get("heating") or d.get("heating"),
                "hall": kp.get("hall") or d.get("hall"),
                "builder": kp.get("builder") or d.get("builder"),
                "management_type": kp.get("mgmt") or d.get("mgmt"),
                "elevators": kp.get("elevators"),
                "elevators_per_100_households": kp.get("elev_per_100hh"),
                "total_floor_area_m2": kp.get("marea"),
                "private_area_m2": kp.get("priv_area"),
            },
            "price": {
                "sale_median_3m_eok": rt.get("rt_med_3m"),
                "price_per_pyeong_10k_krw": rt.get("rt_pp_3m"),
                "price_84m2_eok": it["price"]["price_84m2_eok"],
                "latest_sale_eok": rt.get("rt_latest_man"),
                "latest_sale_ym": latest_ym,
                "low_3m_eok": rt.get("rt_low_3m"),
                "high_3m_eok": rt.get("rt_high_3m"),
                "sale_count_3m": rt.get("rt_cnt_3m"),
                "sale_count_12m": rt.get("rt_cnt_12m"),
                "change_1y_pct": rt.get("rt_chg_1y"),
                "representative_area_band": rt.get("rt_band_label"),
                "representative_area_m2": rt.get("rt_band_area"),
                "jeonse_deposit_3m_eok": rt.get("rt_jeonse_dep_3m"),
                "jeonse_count_3m": rt.get("rt_jeonse_cnt_3m"),
                "jeonse_rate_pct": it["price"]["jeonse_rate_pct"],
                "monthly_deposit_3m_eok": rt.get("rt_monthly_dep_3m"),
                "monthly_rent_3m_10k_krw": rt.get("rt_monthly_rent_3m"),
                "monthly_count_3m": rt.get("rt_monthly_cnt_3m"),
                "monthly_price_per_pyeong_series_10k_krw": monthly_series,
                "monthly_series_note": "12 monthly medians (2026-01 through 2026-12, oldest to newest; 2026-12 is partial). null = no qualifying transaction that month.",
                "price_basis_note": "All price fields are MOLIT reported transactions only (no asking prices). price_per_pyeong_10k_krw is based on EXCLUSIVE floor area per 3.3m2. price_84m2_eok = price_per_pyeong_10k_krw × 84 ÷ 3.3058 ÷ 10,000 (pyeong-based reference conversion, not an actual 84m2 transaction).",
            },
            "presale": {
                "kind": (ps or {}).get("kind") or d.get("presale_kind"),
                "median_3m_eok": (ps or {}).get("med_3m"),
                "price_per_pyeong_10k_krw": (ps or {}).get("pp_3m"),
                "count_12m": (ps or {}).get("cnt_12m"),
                "latest_eok": (ps or {}).get("latest_man"),
                "source": (ps or {}).get("src"),
            } if ps else None,
            "maintenance": {
                "month": co.get("month"),
                "common_maint_fee_84m2_krw": co.get("maint_fee_84"),
                "common_maint_fee_m2_krw": co.get("maint_fee_m2"),
                "total_common_cost_krw": co.get("total"),
                "reserve_fund_total_krw": co.get("reserve_total"),
                "reserve_fund_m2_krw": co.get("reserve_m2"),
                "reserve_fund_per_household_krw": co.get("reserve_per_hh"),
                "complete_10_items": co.get("complete"),
                "breakdown_krw": breakdown,
                "note": "K-apt common-area maintenance cost only (excludes individual utilities such as electricity/water/heating and the long-term repair reserve fund). 84m2 is based on BILLED area (부과면적; roughly exclusive 57-64m2), not exclusive floor area 84m2.",
            },
            "parking": {
                "parking_per_household": it["parking"]["parking_per_household"],
                "parking_total_spaces": kp.get("park_total"),
                "parking_ground_spaces": kp.get("park_ground"),
                "parking_underground_spaces": kp.get("park_under"),
            },
            "school": {
                "assigned_elem": sc.get("assigned_elem"),
                "assigned_elem_dist_m": sc.get("assigned_elem_dist_m"),
                "assigned_elem_hakgudo": sc.get("assigned_elem_hakgudo"),
                "assigned_elem_per_class": sc.get("assigned_elem_per_class"),
                "assigned_elem_students_per_teacher": sc.get("assigned_elem_teacher_per_student"),
                "assigned_elem_overcrowd": sc.get("assigned_elem_overcrowd_yn"),
                "assigned_elem_care_rooms": sc.get("assigned_elem_care_rooms"),
                "assigned_elem_care_students": sc.get("assigned_elem_care_students"),
                "assigned_elem_violence_prevent_min": sc.get("assigned_elem_violence_prevent_min"),
                "elem_cross_bigroad": sc.get("elem_cross_bigroad_yn"),
                "nearest_elem": sc.get("nearest_elem"), "elem_dist_m": sc.get("elem_dist_m"),
                "elem_per_class": sc.get("elem_per_class"), "elem_students": sc.get("elem_students"),
                "elem_classes": sc.get("elem_classes"), "elem_students_per_teacher": sc.get("elem_teacher_per_student"),
                "elem_cnt_1km": sc.get("elem_cnt"),
                "nearest_mid": sc.get("nearest_mid"), "mid_dist_m": sc.get("mid_dist_m"),
                "mid_cnt_1_5km": sc.get("mid_cnt"), "mid_gender": sc.get("mid_gender"),
                "mid_per_class": sc.get("mid_per_class"), "mid_students": sc.get("mid_students"),
                "mid_students_per_teacher": sc.get("mid_teacher_per_student"),
                "mid_special_private_rate": sc.get("mid_special_private_rate"),
                "mid_science_foreign_private_rate": sc.get("mid_science_foreign_private_rate"),
                "mid_violence_prevent_min": sc.get("mid_violence_prevent_min"),
                "mid_science_rate": sc.get("mid_science_rate"),
                "mid_foreign_rate": sc.get("mid_foreign_rate"),
                "mid_arts_pe_rate": sc.get("mid_arts_pe_rate"),
                "mid_meister_rate": sc.get("mid_meister_rate"),
                "mid_jasa_rate": sc.get("mid_jasa_rate"),
                "mid_jagong_rate": sc.get("mid_jagong_rate"),
                "nearest_high": sc.get("nearest_high"), "high_dist_m": sc.get("high_dist_m"),
                "high_cnt_2km": sc.get("high_cnt"), "high_gender": sc.get("high_gender"),
                "high_type": sc.get("high_type"), "high_per_class": sc.get("high_per_class"),
                "high_students": sc.get("high_students"), "high_students_per_teacher": sc.get("high_teacher_per_student"),
                "high_univ4y_rate": sc.get("high_univ4y_rate"),
                "general_high_name": sc.get("general_high_name"),
                "general_high_dist_m": sc.get("general_high_dist_m"),
                "general_high_univ4y_rate": sc.get("general_high_univ4y_rate"),
                "special_high_nearest": sc.get("special_high_nearest"),
                "special_high_cnt_3km": sc.get("special_high_cnt_3km"),
                "special_high_dist_m": sc.get("special_high_dist_m"),
                "note": "Elementary school (assigned_elem*) is the attendance-zone assignment; nearest_elem/mid/high and *_dist_m are nearest by coordinates (NOT an assignment). *_students_per_teacher = students per teacher (lower is roomier). mid_special_private_rate = nearest middle school's special-purpose/autonomous high school advancement rate (denominator differs by province: Seoul/Incheon = graduates, Gyeonggi = enrolled applicants). general_high_univ4y_rate = 4-year university share among university entrants at the nearest general high school (re-takers, employed, non-enrolled excluded from the denominator); high_univ4y_rate is the same metric regardless of high-school type.",
            },
            "academy": {
                "academy_1km": ac.get("cnt_1km"), "academy_500m": ac.get("cnt_500m"),
                "academy_3km": ac.get("cnt_3km"),
                "academy_course_3km": ac.get("course_3km"), "academy_arts_3km": ac.get("arts_3km"),
                "academy_course_1km": ac.get("course_1km"), "academy_arts_1km": ac.get("arts_1km"),
                "academy_3km_pct_sido": ac.get("cnt_3km_pct_sido"),
                "academy_registered_1km": ac.get("hakwon_1km"),
                "academy_gyoseupso_1km": ac.get("gyoseupso_1km"),
                "academy_capacity_1km": _int_or_float(ac.get("cap_1km")),
                "academy_fee_median_1km_krw": ac.get("fee_median_1km"),
                "academy_fee_samples_1km": ac.get("fee_n_1km"),
                "academy_kinds_1km": ac.get("kinds_1km"),
                "nearest_academy": ac.get("nearest_name"), "nearest_academy_m": ac.get("nearest_m"),
            },
            "childcare": {
                "daycare_1km": dc.get("cnt_1km"), "daycare_500m": dc.get("cnt_500"),
                "daycare_capacity_1km": _int_or_float(dc.get("cap_1km")), "daycare_public_1km": dc.get("pub_1km"),
                "daycare_private_1km": dc.get("priv_1km"), "daycare_home_1km": dc.get("home_1km"),
                "kinder_1km": kd.get("cnt_1km"), "kinder_500m": kd.get("cnt_500"),
                "kinder_nearest": kd.get("nearest"), "kinder_nearest_m": kd.get("nearest_dist_m"),
                "kinder_enrolled_1km": kd.get("enrolled_1km"), "kinder_public_1km": kd.get("pub_1km"),
                "kinder_private_1km": kd.get("priv_1km"), "kinder_capacity_1km": kd.get("cap_1km"),
                "kindergarten_region_fee": {
                    "private_monthly_age3_krw": kf.get("cur_m3"),
                    "private_monthly_age4_krw": kf.get("cur_m4"),
                    "private_after_school_age3_krw": kf.get("aft_m3"),
                } if kf else None,
                "kindergarten_fee_source": krf.get("src"),
            },
            "transit": {
                "station": tr.get("station"), "station_lines": tr.get("station_lines"),
                "station_dist_m": tr.get("station_dist_m"), "station_walk_min": tr.get("station_walk_min"),
                "stations_1_5km": tr.get("stations_1_5km"), "stations_1_5km_cnt": tr.get("stations_1_5km_cnt"),
                "lines_1_5km": tr.get("lines_1_5km"), "lines_1_5km_text": tr.get("lines_1_5km_text"),
                "lines_1_5km_cnt": tr.get("line_cnt_1_5km"),
            },
            "life": {
                "park_dist_m": lf.get("park_dist_m"), "hospital_dist_m": lf.get("hosp_dist_m"),
                "pediatric_clinic_dist_m": None if is_incheon else lf.get("ped_dist_m"),
                "pediatric_clinic_1km": None if is_incheon else lf.get("ped_cnt_1km"),
                "library_dist_m": lf.get("lib_dist_m"), "library_1km": lf.get("lib_cnt_1km"),
                "bigmart_dist_m": lf.get("bigmart_dist_m"), "mart_convenience_500m": lf.get("mart_cnt"),
                "pharmacy_1km": None if is_incheon else lf.get("pharm_cnt_1km"),
            },
            "study": {
                "study_cafe_1km": st.get("study_cafe_1km"), "study_only_cafe_1km": st.get("study_only_cafe_1km"),
                "study_cafe_500m": st.get("study_cafe_500m"), "study_cafe_3km": st.get("study_cafe_3km"),
                "study_only_cafe_3km": st.get("study_only_cafe_3km"),
            },
            "population": {
                "admin_dong": pp.get("admdong"), "total": pp.get("total"),
                "school_age_6_17": pp.get("school_age"), "school_age_pct": pp.get("school_age_pct"),
                "elem_age_6_11": pp.get("elem_age"), "elem_age_pct": pp.get("elem_age_pct"),
                "age_0_5_pct": pp.get("age0_5_pct"), "age_65_plus_pct": pp.get("age65_pct"),
            },
            "scores": it["scores"],
        }
        complex_obj.update(self._pseo_fields(it))
        if is_incheon:
            complex_obj["data_quality"] = {
                "incheon_hira_amenities": "pediatric_clinic_dist_m, pediatric_clinic_1km and pharmacy_1km are null for Incheon complexes because source HIRA coverage for Incheon is incomplete in this snapshot; they are excluded from the life/infant scores for Incheon."
            }
        return {
            "ok": True,
            "tool": "get_complex_metrics",
            "complex": complex_obj,
            "links": self.cta_links(),
            "meta": self.meta_block(),
        }


    # ------------------------------------------------------------------ recommend
    def recommend_by_budget(
        self,
        budget_eok: Optional[float] = None,
        sido: Optional[str] = None,
        region: Optional[str] = None,
        age_profile: str = "plan",
        school_weight: Optional[float] = None,
        weights: Optional[Dict[str, float]] = None,
        min_households: Optional[int] = None,
        built_after: Optional[int] = None,
        min_sale_count_3m: Optional[int] = None,
        limit: Any = 10,
        offset: Any = 0,
    ) -> dict:
        sido_n = self._resolve_sido(sido)
        reg = self._resolve_region(region)
        budget = self._parse_number("budget_eok", budget_eok, 0, 1000)
        sw = self._parse_number("school_weight", school_weight, 0, 1)
        min_hh = self._parse_int("min_households", min_households, 0, 100_000)
        built_after_i = self._parse_int("built_after", built_after, 1900, 2100)
        min_rt3 = self._parse_int("min_sale_count_3m", min_sale_count_3m, 0, 100_000)
        limit_i = self._parse_int("limit", limit if limit is not None else 10, 1, 20) or 10
        offset_i = self._parse_int("offset", offset if offset is not None else 0, 0, 100) or 0
        if age_profile is not None and not isinstance(age_profile, str):
            raise ApiError("INVALID_ARGUMENT", "'age_profile' must be a string.")
        profile = (age_profile or "plan").strip().lower()
        if len(profile) > 20 or _CTRL_RE.search(profile) or profile not in PROFILE_KEYS:
            raise ApiError("INVALID_ARGUMENT", f"Unknown age_profile '{_echo(age_profile, 30)}'. Valid: {', '.join(PROFILE_KEYS)}.")
        if reg is not None and not _sido_match(sido_n, reg.get("sido")):
            raise ApiError("INVALID_ARGUMENT", f"region '{reg['label']}' is not in sido '{sido_n}'.")

        axis_w: Optional[Dict[str, float]] = None
        if weights is not None:
            if not isinstance(weights, dict) or not weights:
                raise ApiError("INVALID_ARGUMENT", "weights must be a non-empty object with keys among: school, care, transit, life, housing.")
            if len(weights) > 16:
                raise ApiError("INVALID_ARGUMENT", "weights accepts at most 5 axes.")
            axis_w = {}
            for k, v in weights.items():
                if not isinstance(k, str) or k not in AXIS_KEYS:
                    raise ApiError("INVALID_ARGUMENT", f"Unknown axis '{_echo(k, 30)}' in weights. Valid: {', '.join(AXIS_KEYS)}.")
                fv = self._parse_number(f"weights.{k}", v, 0, 1000)
                if fv is not None and fv > 0:
                    axis_w[k] = fv
            if not axis_w or sum(axis_w.values()) <= 0:
                raise ApiError("INVALID_ARGUMENT", "weights must contain at least one positive axis weight.")

        excluded = {"coord_approx": 0, "no_price": 0, "over_budget": 0, "filtered_out": 0, "insufficient_data": 0}
        rows = []
        for it in self.items:
            if not _sido_match(sido_n, it.get("sido")):
                continue
            if reg is not None and it.get("region_id") != reg["id"]:
                continue
            if it.get("coord_approx"):
                excluded["coord_approx"] += 1
                continue
            p84 = it["price"]["price_84m2_eok"]
            if budget is not None:
                if p84 is None:
                    excluded["no_price"] += 1
                    continue
                if p84 > budget + 1e-9:
                    excluded["over_budget"] += 1
                    continue
            if min_hh is not None and (not _is_num(it.get("households")) or it["households"] < min_hh):
                excluded["filtered_out"] += 1
                continue
            if built_after_i is not None and (not _is_num(it.get("built_year")) or it["built_year"] < built_after_i):
                excluded["filtered_out"] += 1
                continue
            if min_rt3 is not None and (not _is_num(it["price"].get("sale_count_3m")) or it["price"]["sale_count_3m"] < min_rt3):
                excluded["filtered_out"] += 1
                continue
            scores = it["scores"]
            if axis_w is not None:
                tot = sum(axis_w.values())
                s = wsum = 0.0
                for k, w in axis_w.items():
                    av = scores.get(k)
                    if _is_num(av):
                        s += av * w
                        wsum += w
                base = _js_round(s / wsum) if tot > 0 and (wsum / tot) >= 0.5 else None
            else:
                base = scores.get("profile", {}).get(profile)
            if base is None:
                excluded["insufficient_data"] += 1
                continue
            school_axis = scores.get("school")
            final = base
            if sw is not None and sw > 0:
                if school_axis is None:
                    excluded["insufficient_data"] += 1
                    continue
                final = _js_round((1.0 - sw) * base + sw * school_axis)
            rows.append((it, base, school_axis, final))

        rows.sort(key=lambda r: (-r[3], r[0]["name"]))
        total = len(rows)
        page = rows[offset_i: offset_i + limit_i]
        results = []
        for i, (it, base, school_axis, final) in enumerate(page):
            results.append({
                "order": offset_i + i + 1,
                **self._card(it),
                "score_breakdown": {
                    "final_score": final,
                    "base_score": base,
                    "school_axis_score": school_axis,
                    "school_weight": sw,
                    "base_profile": profile if axis_w is None else "custom_axes",
                },
            })

        if axis_w is not None:
            weight_desc = {"axes": axis_w, "normalized": {k: round(v / sum(axis_w.values()), 4) for k, v in axis_w.items()}}
            base_desc = "Custom weighted average of the selected axis percentile scores (coverage must be >=50% of weights)."
        elif profile == "plan":
            weight_desc = {"balance": "round(0.6 × harmonic_mean(5 axes) + 0.4 × arithmetic_mean(5 axes))"}
            base_desc = "5-axis balance score (dataset v1.9.4 formula)."
        else:
            pd = self.meta.get("score_definition", {}).get("profiles", {}).get(profile, {})
            if isinstance(pd, dict) and isinstance(pd.get("weights"), dict):
                weights_readable = {PROFILE_FIELD_NAMES.get(k, k): w for k, w in pd["weights"].items()}
                inv_readable = [PROFILE_FIELD_NAMES.get(k, k) for k in pd.get("inverted", [])]
                weight_desc = {"weights": weights_readable, "inverted": inv_readable}
            else:
                weight_desc = pd
            base_desc = f"Weighted percentile score for age profile '{profile}' (missing indicators drop out; remaining weights renormalized; requires >=60% weight coverage)."
        if sw is not None and sw > 0:
            final_desc = f"final = round((1 - {sw}) × base + {sw} × school_axis)"
        else:
            final_desc = "final = base"

        return {
            "ok": True,
            "tool": "recommend_by_budget",
            "query": {
                "budget_eok": budget, "sido": sido_n, "region": reg["id"] if reg else None,
                "region_label": reg["label"] if reg else None,
                "region_url": self.region_url(reg["id"]) if reg else None, "age_profile": profile,
                "school_weight": sw, "weights": axis_w,
                "min_households": min_hh, "built_after": built_after_i, "min_sale_count_3m": min_rt3,
                "limit": limit_i, "offset": offset_i,
                "budget_basis": "84m2-converted reference price = price_per_pyeong_10k_krw × 84 ÷ 3.3058 ÷ 10000 (not an actual 84m2 transaction)",
            },
            "total_candidates": total,
            "count": len(results),
            "offset": offset_i,
            "limit": limit_i,
            "has_more": offset_i + len(results) < total,
            "excluded": excluded,
            "scoring": {
                "base_score": base_desc,
                "weights_used": weight_desc,
                "final_score": final_desc,
                "note": f"Sorted by user-selected weighted percentile scores (0-100 relative positions among all {len(self.items):,} monitored complexes). This is a reference sorting index, NOT a quality rating, school ranking, recommendation, or appraisal. Coordinates-approximate complexes (coord_approx=true) and complexes missing data are excluded.",
            },
            "results": results,
            "links": self.cta_links(),
            "meta": self.meta_block(),
        }


    # ------------------------------------------------------------------ regions
    def list_regions(self, sido: Optional[str] = None) -> dict:
        sido_n = self._resolve_sido(sido)
        counts: Dict[str, int] = {}
        for it in self.items:
            counts[it["region_id"]] = counts.get(it["region_id"], 0) + 1
        rows = []
        for r in self.regions:
            if not _sido_match(sido_n, r.get("sido")):
                continue
            row = {
                "region_id": r["id"], "label": r["label"], "sido": r["sido"],
                "complexes": counts.get(r["id"], 0),
            }
            pseo = self.pseo_regions.get(r["id"]) or {}
            if pseo.get("url"):
                row["url"] = pseo["url"]
                row["dong_count"] = len(pseo.get("dongs") or {})
            rows.append(row)
        return {
            "ok": True, "tool": "list_regions",
            "query": {"sido": sido_n},
            "count": len(rows),
            "results": rows,
            "links": self.cta_links(),
            "meta": self.meta_block(),
        }
