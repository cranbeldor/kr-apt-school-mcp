#!/usr/bin/env python3
"""Generate openapi.yaml (OpenAPI 3.0.3) from the live dataset and real example outputs."""
import json
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kr_apt_mcp.data import Dataset  # noqa: E402
from kr_apt_mcp import __version__ as API_VERSION  # noqa: E402

PYEONG_NOTE = (
    "84m2-converted reference price in 억원 = price_per_pyeong_10k_krw (exclusive-area median resale price per 3.3m2, "
    "in 10,000 KRW) × 84 ÷ 3.3058 ÷ 10,000. It is a pyeong-based conversion, NOT an actual 84m2 transaction."
)
SIDO_ENUM = ["서울특별시", "경기도", "인천광역시", "부산광역시", "대구광역시", "대전광역시", "전남광주통합특별시", "울산광역시", "세종특별자치시", "수도권", "서울", "경기", "인천", "부산", "대구", "대전", "광주", "울산", "세종", "all"]
SORT_ENUM = ["relevance", "balance", "school", "care", "transit", "life", "housing", "price_asc", "price_desc",
             "households", "built_year", "maint_fee_asc", "academy_3km", "station_walk"]
PROFILE_ENUM = ["infant", "elem", "mid", "high", "plan"]
AXES = ["school", "care", "transit", "life", "housing"]


class _NoAliasDumper(yaml.SafeDumper):
    """Prevent PyYAML anchors/aliases (&id001/*id001) which break RapidAPI Studio import."""

    def ignore_aliases(self, data):
        return True


def main():
    ds = Dataset()
    ex_search = ds.search_complex(q="중흥", limit=2)
    ex_metrics = ds.get_complex_metrics(id="bp-101")
    ex_reco = ds.recommend_by_budget(sido="인천광역시", region="bp", budget_eok=5, age_profile="elem", school_weight=0.5, limit=2)
    ex_regions = ds.list_regions(sido="인천광역시")
    ex_regions["count"] = 10
    ex_regions["results"] = ex_regions["results"][:2]
    c = ex_metrics["complex"]
    e1 = ex_search["results"][0]
    r1 = ex_reco["results"][0]

    N_TOTAL = ds.meta["coverage"]["complexes_total"]
    N_REGIONS = ds.meta["regions_count"]
    DS_VER = ds.meta["dataset_version"]
    AS_OF = ds.meta["data_as_of"]
    PS = (ds.pseo or {}).get("counts", {})
    N_DONG = PS.get("dongs", 0)
    N_FEE = PS.get("fee_meter_complexes", 0)

    def ref(name):
        return {"$ref": f"#/components/schemas/{name}"}

    def resp(desc, schema, example=None):
        content = {"application/json": {"schema": schema}}
        if example is not None:
            content["application/json"]["example"] = example
        return {"description": desc, "content": content}

    error_resp = lambda desc: resp(desc, ref("ErrorResponse"))
    # Use $ref to components.responses so the definitions are actually referenced (no YAML aliases).
    std_errors = {
        "400": {"$ref": "#/components/responses/BadRequest"},
        "401": {"$ref": "#/components/responses/Unauthorized"},
        "408": {"$ref": "#/components/responses/RequestTimeout"},
        "413": {"$ref": "#/components/responses/PayloadTooLarge"},
        "414": {"$ref": "#/components/responses/UriTooLong"},
        "415": {"$ref": "#/components/responses/UnsupportedMediaType"},
        "429": {"$ref": "#/components/responses/TooManyRequests"},
        "500": {"$ref": "#/components/responses/InternalError"},
        "503": {"$ref": "#/components/responses/ServiceUnavailable"},
    }
    not_found = {"$ref": "#/components/responses/NotFound"}

    params = {
        "q": {"name": "q", "in": "query", "description": "Apartment complex name keyword in Korean (spaces/hyphens/dots/parentheses ignored; 에스클래스 = S클래스).", "schema": {"type": "string", "maxLength": 100}, "example": "중흥"},
        "sido": {"name": "sido", "in": "query", "description": "Province filter (omit or all for every region; 수도권 = Seoul/Gyeonggi/Incheon). Short aliases 서울/경기/인천/부산/대구/대전/광주/울산/세종 accepted.", "schema": {"type": "string", "enum": SIDO_ENUM}, "example": "인천광역시"},
        "region": {"name": "region", "in": "query", "description": "City/district filter: region id (bp, g41111, ...) or Korean label (부평구, 수원시 장안구). See /v1/regions.", "schema": {"type": "string"}, "example": "bp"},
        "budget_max_eok": {"name": "budget_max_eok", "in": "query", "description": "Maximum " + PYEONG_NOTE, "schema": {"type": "number", "minimum": 0}, "example": 5},
        "budget_min_eok": {"name": "budget_min_eok", "in": "query", "description": "Minimum 84m2-converted reference price in 억원.", "schema": {"type": "number", "minimum": 0}, "example": 3},
        "min_school_score": {"name": "min_school_score", "in": "query", "description": "Minimum school/academy axis percentile score (0-100).", "schema": {"type": "number", "minimum": 0, "maximum": 100}, "example": 60},
        "min_balance_score": {"name": "min_balance_score", "in": "query", "description": "Minimum 5-axis balance percentile score (0-100).", "schema": {"type": "number", "minimum": 0, "maximum": 100}, "example": 50},
        "max_maint_fee_84": {"name": "max_maint_fee_84", "in": "query", "description": "Maximum monthly K-apt common-area maintenance fee for 84m2 BILLED area in KRW (excludes individual utilities and reserve fund).", "schema": {"type": "number", "minimum": 0}, "example": 90000},
        "min_households": {"name": "min_households", "in": "query", "description": "Minimum number of households.", "schema": {"type": "integer", "minimum": 0}, "example": 500},
        "built_after": {"name": "built_after", "in": "query", "description": "Minimum completion year.", "schema": {"type": "integer", "minimum": 1900, "maximum": 2100}, "example": 2015},
        "max_station_walk_min": {"name": "max_station_walk_min", "in": "query", "description": "Maximum estimated walking minutes to the nearest subway station.", "schema": {"type": "number", "minimum": 0}, "example": 10},
        "sort": {"name": "sort", "in": "query", "description": "Sort order. When omitted: relevance if q is given, otherwise balance.", "schema": {"type": "string", "enum": SORT_ENUM}},
        "limit": {"name": "limit", "in": "query", "description": "Page size (1-25).", "schema": {"type": "integer", "minimum": 1, "maximum": 25, "default": 20}},
        "offset": {"name": "offset", "in": "query", "description": "Number of results to skip (search_complex max 250).", "schema": {"type": "integer", "minimum": 0, "maximum": 250, "default": 0}},
        "budget_eok": {"name": "budget_eok", "in": "query", "description": "Maximum budget in 억원 for the 84m2-converted reference price (e.g. 5 = 5억). Omit for no budget limit. " + PYEONG_NOTE, "schema": {"type": "number", "minimum": 0}, "example": 5},
        "age_profile": {"name": "age_profile", "in": "query", "description": "Weight preset: infant | elem | mid | high | plan (5-axis balance). Ignored when weights is provided.", "schema": {"type": "string", "enum": PROFILE_ENUM, "default": "plan"}},
        "school_weight": {"name": "school_weight", "in": "query", "description": "Optional emphasis on the school/academy axis (0-1): final = round((1-w) × base + w × school_axis).", "schema": {"type": "number", "minimum": 0, "maximum": 1}, "example": 0.5},
        "weights": {"name": "weights", "in": "query", "description": "Optional JSON-encoded axis weights object, e.g. {\"school\":0.5,\"transit\":0.3,\"housing\":0.2}. Keys: school, care, transit, life, housing. Values > 0.", "schema": {"type": "string"}, "example": "{\"school\":0.5,\"transit\":0.3,\"housing\":0.2}"},
        "min_sale_count_3m": {"name": "min_sale_count_3m", "in": "query", "description": "Optional minimum 3-month resale transaction count (liquidity filter).", "schema": {"type": "integer", "minimum": 0}, "example": 3},
        "rec_limit": {"name": "limit", "in": "query", "description": "Number of results to return (1-20).", "schema": {"type": "integer", "minimum": 1, "maximum": 20, "default": 10}},
        "rec_offset": {"name": "offset", "in": "query", "description": "Number of sorted results to skip (recommend_by_budget max 100).", "schema": {"type": "integer", "minimum": 0, "maximum": 100, "default": 0}},
    }

    def P(*names):
        return [{"$ref": f"#/components/parameters/{n}"} for n in names]

    # ---------------- schema definitions ----------------
    scores = {
        "type": "object",
        "description": f"Percentile reference scores (0-100, null when data coverage rule fails). Higher = relatively more of that public indicator in the stated direction. Relative positions among the {N_TOTAL:,} monitored complexes — NOT quality ratings, school rankings, or appraisals.",
        "properties": {
            "school": {"type": "integer", "nullable": True, "minimum": 0, "maximum": 100, "description": "0.35×elem_dist_m(inv) + 0.25×mid_dist_m(inv) + 0.15×high_dist_m(inv) + 0.25×academy_3km"},
            "care": {"type": "integer", "nullable": True, "minimum": 0, "maximum": 100, "description": "0.45×daycare_1km + 0.35×kinder_1km + 0.20×kinder_nearest_m(inv)"},
            "transit": {"type": "integer", "nullable": True, "minimum": 0, "maximum": 100, "description": "0.50×station_walk_min(inv) + 0.25×lines_1_5km_cnt + 0.25×stations_1_5km_cnt (OSM-derived, ODbL 1.0)"},
            "life": {"type": "integer", "nullable": True, "minimum": 0, "maximum": 100, "description": "0.30×park_dist_m(inv) + 0.20×mart_convenience_500m + 0.20×pediatric_clinic_1km + 0.15×library_dist_m(inv) + 0.15×pharmacy_1km"},
            "housing": {"type": "integer", "nullable": True, "minimum": 0, "maximum": 100, "description": "0.50×households + 0.30×built_year + 0.20×parking_per_household"},
            "balance": {"type": "integer", "nullable": True, "minimum": 0, "maximum": 100, "description": "round(0.6 × harmonic mean(5 axis scores) + 0.4 × arithmetic mean(5 axis scores)); null unless all 5 axes exist"},
            "profile": {
                "type": "object",
                "description": "Age-profile weighted percentile scores (0-100); null when <60% of the profile weight has data. Weights are documented in /v1/meta score_definition.",
                "properties": {k: {"type": "integer", "nullable": True} for k in PROFILE_ENUM},
            },
        },
        "example": e1["scores"],
    }

    links_schema = {
        "type": "object",
        "description": "Companion-site CTA links embedded in every response (all free, 0 KRW): hakgun (https://hakgun.pages.dev/), wizard (https://hakgun.pages.dev/#recommendHero, 3-step recommendation wizard), directory (https://hakgun.pages.dev/region/), fee_meter (https://apt-fee-meter.pages.dev/, 관리비미터), littly (https://litt.ly/cranbeldor, 리틀리).",
        "properties": {
            "hakgun": {"type": "string", "example": "https://hakgun.pages.dev/"},
            "wizard": {"type": "string", "example": "https://hakgun.pages.dev/#recommendHero"},
            "directory": {"type": "string", "example": "https://hakgun.pages.dev/region/"},
            "fee_meter": {"type": "string", "example": "https://apt-fee-meter.pages.dev/"},
            "littly": {"type": "string", "example": "https://litt.ly/cranbeldor"},
        },
    }

    complex_card = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "example": e1["id"]},
            "kapt_code": {"type": "string", "nullable": True, "example": e1["kapt_code"]},
            "name": {"type": "string", "example": e1["name"]},
            "sido": {"type": "string", "example": e1["sido"]},
            "region_id": {"type": "string", "example": e1["region_id"]},
            "region_label": {"type": "string", "example": e1["region_label"]},
            "gu": {"type": "string", "example": e1["gu"]},
            "dong": {"type": "string", "example": e1["dong"]},
            "road_address": {"type": "string", "nullable": True, "example": e1["road_address"]},
            "lat": {"type": "number", "example": e1["lat"]},
            "lng": {"type": "number", "example": e1["lng"]},
            "coord_approx": {"type": "boolean", "description": "true = district-level approximate coordinates (excluded from recommend_by_budget)"},
            "households": {"type": "integer", "nullable": True},
            "built_year": {"type": "integer", "nullable": True},
            "price_84m2_eok": {"type": "number", "nullable": True, "description": PYEONG_NOTE},
            "sale_median_3m_eok": {"type": "number", "nullable": True, "description": "MOLIT 3-month median resale price (2026-10~12) in 억원"},
            "price_per_pyeong_10k_krw": {"type": "number", "nullable": True, "description": "MOLIT median resale price per 3.3m2 of EXCLUSIVE floor area (2026-10~12) in 10,000 KRW"},
            "sale_count_3m": {"type": "integer", "nullable": True},
            "common_maint_fee_84m2_krw": {"type": "integer", "nullable": True, "description": "K-apt monthly common-area maintenance fee for 84m2 BILLED area (KRW); excludes individual utilities and reserve fund"},
            "parking_per_household": {"type": "number", "nullable": True},
            "assigned_elem": {"type": "string", "nullable": True, "description": "Assigned elementary school (attendance zone)"},
            "assigned_elem_dist_m": {"type": "number", "nullable": True},
            "assigned_elem_per_class": {"type": "number", "nullable": True},
            "mid_special_private_rate": {"type": "number", "nullable": True, "description": "Nearest middle school special/autonomous high school advancement rate (%); denominator differs by province (Seoul/Incheon = graduates, Gyeonggi = enrolled applicants)"},
            "general_high_univ4y_rate": {"type": "number", "nullable": True, "description": "Nearest general high school 4-year university share among university entrants (%) — re-takers, employed, non-enrolled excluded from the denominator"},
            "academy_3km": {"type": "integer", "nullable": True},
            "station_walk_min": {"type": "number", "nullable": True, "description": "Estimated walking minutes to nearest subway station (OSM-derived, ODbL 1.0)"},
            "url": {"type": "string", "description": "Exact 학군 pSEO deep link for this complex: https://hakgun.pages.dev/apt/{complex_id}/", "example": e1.get("url")},
            "region_url": {"type": "string", "description": "Exact 학군 pSEO region page: https://hakgun.pages.dev/region/{region_slug}/", "example": e1.get("region_url")},
            "dong_url": {"type": "string", "nullable": True, "description": "Exact 학군 pSEO dong page: https://hakgun.pages.dev/region/{region_slug}/{dong_slug}/ (omitted for the 205 presale/public-sale complexes that have no dong)", "example": e1.get("dong_url")},
            "fee_meter_url": {"type": "string", "nullable": True, "description": f"관리비미터 complex page https://apt-fee-meter.pages.dev/complex/{{kapt_code}}/; present for the {N_FEE:,} covered complexes", "example": "https://apt-fee-meter.pages.dev/complex/A10023810/"},
            "scores": ref("Scores"),
            "data_quality": {"type": "object", "nullable": True, "description": "Present for Incheon complexes: {\"incheon_hira_amenities\": true} means pediatric_clinic and pharmacy indicators are null and excluded from the life/infant scores for this record.", "properties": {"incheon_hira_amenities": {"type": "boolean"}}},
        },
        "required": ["id", "name", "sido", "region_id", "region_label"],
    }

    complex_metrics = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "example": c["id"]},
            "kapt_code": {"type": "string", "nullable": True, "example": c["kapt_code"]},
            "name": {"type": "string", "example": c["name"]},
            "sido": {"type": "string", "example": c["sido"]},
            "region_id": {"type": "string", "example": c["region_id"]},
            "region_label": {"type": "string", "example": c["region_label"]},
            "gu": {"type": "string", "example": c["gu"]},
            "dong": {"type": "string", "example": c["dong"]},
            "road_address": {"type": "string", "nullable": True, "example": c["road_address"]},
            "lat": {"type": "number", "example": c["lat"]},
            "lng": {"type": "number", "example": c["lng"]},
            "coord_approx": {"type": "boolean"},
            "is_presale_or_upcoming": {"type": "boolean"},
            "move_in_month": {"type": "string", "nullable": True, "example": "2027-06"},
            "basic": {
                "type": "object",
                "properties": {
                    "households": {"type": "integer", "nullable": True}, "built_year": {"type": "integer", "nullable": True},
                    "floors_max": {"type": "integer", "nullable": True}, "dongs": {"type": "integer", "nullable": True},
                    "heating": {"type": "string", "nullable": True, "description": "Korean enum; see /v1/meta enum_dictionary.heating"},
                    "hall": {"type": "string", "nullable": True, "description": "Korean enum; see enum_dictionary.hall"},
                    "builder": {"type": "string", "nullable": True},
                    "management_type": {"type": "string", "nullable": True, "description": "Korean enum; see enum_dictionary.management_type"},
                    "elevators": {"type": "integer", "nullable": True},
                    "elevators_per_100_households": {"type": "number", "nullable": True},
                    "total_floor_area_m2": {"type": "number", "nullable": True},
                    "private_area_m2": {"type": "number", "nullable": True},
                },
            },
            "price": {
                "type": "object",
                "properties": {
                    "sale_median_3m_eok": {"type": "number", "nullable": True},
                    "price_per_pyeong_10k_krw": {"type": "number", "nullable": True, "description": "Exclusive-area 3.3m2 median resale price (10,000 KRW), 2026-10~12"},
                    "price_84m2_eok": {"type": "number", "nullable": True, "description": PYEONG_NOTE},
                    "latest_sale_eok": {"type": "number", "nullable": True},
                    "latest_sale_ym": {"type": "string", "nullable": True, "description": "YYYY-MM of the latest qualifying resale transaction"},
                    "low_3m_eok": {"type": "number", "nullable": True}, "high_3m_eok": {"type": "number", "nullable": True},
                    "sale_count_3m": {"type": "integer", "nullable": True}, "sale_count_12m": {"type": "integer", "nullable": True},
                    "change_1y_pct": {"type": "number", "nullable": True},
                    "representative_area_band": {"type": "string", "nullable": True}, "representative_area_m2": {"type": "number", "nullable": True},
                    "jeonse_deposit_3m_eok": {"type": "number", "nullable": True}, "jeonse_count_3m": {"type": "integer", "nullable": True},
                    "jeonse_rate_pct": {"type": "number", "nullable": True},
                    "monthly_deposit_3m_eok": {"type": "number", "nullable": True}, "monthly_rent_3m_10k_krw": {"type": "number", "nullable": True},
                    "monthly_count_3m": {"type": "integer", "nullable": True},
                    "monthly_price_per_pyeong_series_10k_krw": {
                        "type": "array",
                        "description": "12 monthly medians 2026-01..2026-12 (oldest → newest; 2026-12 partial). null = no qualifying transaction that month.",
                        "items": {"type": "object", "properties": {"month": {"type": "string", "example": "2026-01"}, "price_per_pyeong_10k_krw": {"type": "number", "nullable": True}}},
                    },
                    "monthly_series_note": {"type": "string"},
                    "price_basis_note": {"type": "string"},
                },
            },
            "presale": {"type": "object", "nullable": True, "description": "MOLIT presale resale (분양권) metrics, if any", "properties": {"kind": {"type": "string", "nullable": True}, "median_3m_eok": {"type": "number", "nullable": True}, "price_per_pyeong_10k_krw": {"type": "number", "nullable": True}, "count_12m": {"type": "integer", "nullable": True}, "latest_eok": {"type": "number", "nullable": True}, "source": {"type": "string", "nullable": True}}},
            "maintenance": {
                "type": "object",
                "properties": {
                    "month": {"type": "string", "nullable": True, "description": "YYYYMM of the K-apt disclosure (e.g. 202610)"},
                    "common_maint_fee_84m2_krw": {"type": "integer", "nullable": True},
                    "common_maint_fee_m2_krw": {"type": "number", "nullable": True},
                    "total_common_cost_krw": {"type": "integer", "nullable": True},
                    "reserve_fund_total_krw": {"type": "integer", "nullable": True},
                    "reserve_fund_m2_krw": {"type": "number", "nullable": True},
                    "reserve_fund_per_household_krw": {"type": "integer", "nullable": True},
                    "complete_10_items": {"type": "boolean", "nullable": True},
                    "breakdown_krw": {
                        "type": "object",
                        "description": "K-apt 10 cost items in KRW: labor_krw, office_supplies_krw, taxes_and_dues_krw, uniforms_krw, vehicle_maintenance_krw, other_krw, cleaning_krw, security_guard_krw, disinfection_krw, elevator_krw",
                        "additionalProperties": {"type": "integer", "nullable": True},
                    },
                    "note": {"type": "string", "description": "Common-area maintenance only; 84m2 is BILLED area, not exclusive floor area"},
                },
            },
            "parking": {"type": "object", "properties": {"parking_per_household": {"type": "number", "nullable": True}, "parking_total_spaces": {"type": "integer", "nullable": True}, "parking_ground_spaces": {"type": "integer", "nullable": True}, "parking_underground_spaces": {"type": "integer", "nullable": True}}},
            "school": {
                "type": "object",
                "description": "assigned_elem* = attendance-zone assignment; nearest_elem/mid/high and *_dist_m = nearest by coordinates (NOT an assignment). *_students_per_teacher = students per teacher.",
                "properties": {
                    "assigned_elem": {"type": "string", "nullable": True}, "assigned_elem_dist_m": {"type": "number", "nullable": True},
                    "assigned_elem_hakgudo": {"type": "string", "nullable": True}, "assigned_elem_per_class": {"type": "number", "nullable": True},
                    "assigned_elem_students_per_teacher": {"type": "number", "nullable": True},
                    "assigned_elem_overcrowd": {"type": "string", "nullable": True}, "assigned_elem_care_rooms": {"type": "integer", "nullable": True},
                    "assigned_elem_care_students": {"type": "integer", "nullable": True}, "assigned_elem_violence_prevent_min": {"type": "number", "nullable": True},
                    "elem_cross_bigroad": {"type": "string", "nullable": True, "description": "OSM road-crossing estimate (ODbL 1.0)"},
                    "nearest_elem": {"type": "string", "nullable": True}, "elem_dist_m": {"type": "number", "nullable": True},
                    "elem_per_class": {"type": "number", "nullable": True}, "elem_students": {"type": "integer", "nullable": True},
                    "elem_classes": {"type": "integer", "nullable": True}, "elem_students_per_teacher": {"type": "number", "nullable": True},
                    "elem_cnt_1km": {"type": "integer", "nullable": True},
                    "nearest_mid": {"type": "string", "nullable": True}, "mid_dist_m": {"type": "number", "nullable": True},
                    "mid_cnt_1_5km": {"type": "integer", "nullable": True}, "mid_gender": {"type": "string", "nullable": True},
                    "mid_per_class": {"type": "number", "nullable": True}, "mid_students": {"type": "integer", "nullable": True},
                    "mid_students_per_teacher": {"type": "number", "nullable": True},
                    "mid_special_private_rate": {"type": "number", "nullable": True, "description": "Special/autonomous high advancement rate (%) — denominator differs by province (Seoul/Incheon=graduates, Gyeonggi=enrolled applicants)"},
                    "mid_science_foreign_private_rate": {"type": "number", "nullable": True, "description": "Science/foreign-language/autonomous private high advancement rate (%) (Seoul/Incheon subset)"},
                    "mid_violence_prevent_min": {"type": "number", "nullable": True},
                    "mid_science_rate": {"type": "number", "nullable": True}, "mid_foreign_rate": {"type": "number", "nullable": True},
                    "mid_arts_pe_rate": {"type": "number", "nullable": True}, "mid_meister_rate": {"type": "number", "nullable": True},
                    "mid_jasa_rate": {"type": "number", "nullable": True}, "mid_jagong_rate": {"type": "number", "nullable": True},
                    "nearest_high": {"type": "string", "nullable": True}, "high_dist_m": {"type": "number", "nullable": True},
                    "high_cnt_2km": {"type": "integer", "nullable": True}, "high_gender": {"type": "string", "nullable": True},
                    "high_type": {"type": "string", "nullable": True, "description": "Korean enum; see enum_dictionary.high_type"},
                    "high_per_class": {"type": "number", "nullable": True}, "high_students": {"type": "integer", "nullable": True},
                    "high_students_per_teacher": {"type": "number", "nullable": True},
                    "high_univ4y_rate": {"type": "number", "nullable": True, "description": "4-year university share among university entrants at the nearest high school (any type); re-takers/employed/non-enrolled excluded"},
                    "general_high_name": {"type": "string", "nullable": True}, "general_high_dist_m": {"type": "number", "nullable": True},
                    "general_high_univ4y_rate": {"type": "number", "nullable": True, "description": "Same 4-year metric for the nearest GENERAL high school — used by the school_weight/age profiles"},
                    "special_high_nearest": {"type": "string", "nullable": True}, "special_high_cnt_3km": {"type": "integer", "nullable": True}, "special_high_dist_m": {"type": "number", "nullable": True},
                    "note": {"type": "string"},
                },
            },
            "academy": {
                "type": "object",
                "properties": {
                    "academy_1km": {"type": "integer", "nullable": True}, "academy_500m": {"type": "integer", "nullable": True},
                    "academy_3km": {"type": "integer", "nullable": True}, "academy_course_3km": {"type": "integer", "nullable": True},
                    "academy_arts_3km": {"type": "integer", "nullable": True}, "academy_course_1km": {"type": "integer", "nullable": True},
                    "academy_arts_1km": {"type": "integer", "nullable": True}, "academy_3km_pct_sido": {"type": "number", "nullable": True},
                    "academy_registered_1km": {"type": "integer", "nullable": True}, "academy_gyoseupso_1km": {"type": "integer", "nullable": True},
                    "academy_capacity_1km": {"type": "integer", "nullable": True}, "academy_fee_median_1km_krw": {"type": "integer", "nullable": True},
                    "academy_fee_samples_1km": {"type": "integer", "nullable": True}, "academy_kinds_1km": {"type": "integer", "nullable": True},
                    "nearest_academy": {"type": "string", "nullable": True}, "nearest_academy_m": {"type": "number", "nullable": True},
                },
            },
            "childcare": {
                "type": "object",
                "properties": {
                    "daycare_1km": {"type": "integer", "nullable": True}, "daycare_500m": {"type": "integer", "nullable": True},
                    "daycare_capacity_1km": {"type": "integer", "nullable": True}, "daycare_public_1km": {"type": "integer", "nullable": True},
                    "daycare_private_1km": {"type": "integer", "nullable": True}, "daycare_home_1km": {"type": "integer", "nullable": True},
                    "kinder_1km": {"type": "integer", "nullable": True}, "kinder_500m": {"type": "integer", "nullable": True},
                    "kinder_nearest": {"type": "string", "nullable": True}, "kinder_nearest_m": {"type": "number", "nullable": True},
                    "kinder_enrolled_1km": {"type": "integer", "nullable": True}, "kinder_public_1km": {"type": "integer", "nullable": True},
                    "kinder_private_1km": {"type": "integer", "nullable": True}, "kinder_capacity_1km": {"type": "integer", "nullable": True},
                    "kindergarten_region_fee": {
                        "type": "object", "nullable": True,
                        "properties": {
                            "private_monthly_age3_krw": {"type": "integer", "nullable": True},
                            "private_monthly_age4_krw": {"type": "integer", "nullable": True},
                            "private_after_school_age3_krw": {"type": "integer", "nullable": True},
                        },
                    },
                    "kindergarten_fee_source": {"type": "string", "nullable": True},
                },
            },
            "transit": {
                "type": "object",
                "properties": {
                    "station": {"type": "string", "nullable": True}, "station_lines": {"type": "array", "items": {"type": "string"}},
                    "station_dist_m": {"type": "number", "nullable": True, "description": "OSM-derived (ODbL 1.0)"},
                    "station_walk_min": {"type": "number", "nullable": True, "description": "OSM-derived (ODbL 1.0)"},
                    "stations_1_5km": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "lines": {"type": "array", "items": {"type": "string"}}, "dist_m": {"type": "number"}}}}, "stations_1_5km_cnt": {"type": "integer", "nullable": True},
                    "lines_1_5km": {"type": "array", "items": {"type": "string"}}, "lines_1_5km_text": {"type": "string", "nullable": True},
                    "lines_1_5km_cnt": {"type": "integer", "nullable": True},
                },
            },
            "life": {
                "type": "object",
                "properties": {
                    "park_dist_m": {"type": "number", "nullable": True, "description": "OSM-derived (ODbL 1.0)"},
                    "hospital_dist_m": {"type": "number", "nullable": True, "description": "HIRA"},
                    "pediatric_clinic_dist_m": {"type": "number", "nullable": True, "description": "HIRA; null for Incheon complexes (incomplete source coverage in this snapshot)"},
                    "pediatric_clinic_1km": {"type": "integer", "nullable": True, "description": "HIRA; null for Incheon complexes (incomplete source coverage in this snapshot)"},
                    "library_dist_m": {"type": "number", "nullable": True, "description": "OSM-derived (ODbL 1.0)"},
                    "library_1km": {"type": "integer", "nullable": True, "description": "OSM-derived (ODbL 1.0)"},
                    "bigmart_dist_m": {"type": "number", "nullable": True, "description": "OSM-derived (ODbL 1.0)"},
                    "mart_convenience_500m": {"type": "integer", "nullable": True, "description": "OSM-derived (ODbL 1.0)"},
                    "pharmacy_1km": {"type": "integer", "nullable": True, "description": "HIRA; null for Incheon complexes (incomplete source coverage in this snapshot)"},
                },
            },
            "study": {"type": "object", "properties": {"study_cafe_1km": {"type": "integer", "nullable": True}, "study_only_cafe_1km": {"type": "integer", "nullable": True}, "study_cafe_500m": {"type": "integer", "nullable": True}, "study_cafe_3km": {"type": "integer", "nullable": True}, "study_only_cafe_3km": {"type": "integer", "nullable": True}}},
            "population": {"type": "object", "properties": {"admin_dong": {"type": "string", "nullable": True}, "total": {"type": "integer", "nullable": True}, "school_age_6_17": {"type": "integer", "nullable": True}, "school_age_pct": {"type": "number", "nullable": True}, "elem_age_6_11": {"type": "integer", "nullable": True}, "elem_age_pct": {"type": "number", "nullable": True}, "age_0_5_pct": {"type": "number", "nullable": True}, "age_65_plus_pct": {"type": "number", "nullable": True}}},
            "url": {"type": "string", "description": "Exact 학군 pSEO deep link: https://hakgun.pages.dev/apt/{complex_id}/", "example": c.get("url")},
            "region_url": {"type": "string", "description": "Exact 학군 pSEO region page: https://hakgun.pages.dev/region/{region_slug}/", "example": c.get("region_url")},
            "dong_url": {"type": "string", "nullable": True, "description": "Exact 학군 pSEO dong page (omitted when the complex has no dong)", "example": c.get("dong_url")},
            "fee_meter_url": {"type": "string", "nullable": True, "description": f"관리비미터 complex page https://apt-fee-meter.pages.dev/complex/{{kapt_code}}/ ({N_FEE:,} covered complexes)", "example": c.get("fee_meter_url")},
            "scores": ref("Scores"),
            "data_quality": {"type": "object", "nullable": True, "description": "Present when an indicator has a known source-coverage limitation (e.g. Incheon HIRA pediatric/pharmacy counts)."},
        },
    }

    meta_schema = {
        "type": "object",
        "properties": {
            "product": {"type": "string", "example": "kr-apt-school-mcp"},
            "version": {"type": "string", "example": API_VERSION},
            "dataset_version": {"type": "string", "example": DS_VER},
            "data_as_of": {"type": "string", "example": AS_OF},
            "price_window": {"type": "string"},
            "attribution": {"type": "array", "items": {"type": "string"}},
            "disclaimer": {"type": "string"},
            "licenses": {"type": "object", "properties": {"osm_derived_fields": {"type": "string"}, "public_data": {"type": "string"}, "code": {"type": "string"}}},
            "personal_data": {"type": "string", "example": "none"},
        },
    }

    schemas = {
        "Scores": scores,
        "Links": links_schema,
        "ComplexCard": complex_card,
        "ComplexMetrics": complex_metrics,
        "Meta": meta_schema,
        "ErrorDetail": {"type": "object", "properties": {"code": {"type": "string"}, "message": {"type": "string"}, "details": {"type": "object"}}},
        "ErrorResponse": {"type": "object", "properties": {"ok": {"type": "boolean", "example": False}, "error": ref("ErrorDetail"), "meta": ref("Meta")}},
        "MetaEnvelope": {"allOf": [{"type": "object", "properties": {"ok": {"type": "boolean"}}}, ref("Meta"), {"type": "object", "properties": {"coverage": {"type": "object"}, "score_definition": {"type": "object"}, "field_dictionary": {"type": "object"}, "enum_dictionary": {"type": "object"}, "data_quality_notes": {"type": "object"}, "pseo_links": {"type": "object", "description": f"Companion 학군 pSEO deep-link coverage ({N_TOTAL:,} complex + {N_REGIONS} region + {N_DONG:,} dong pages), URL patterns and CTA links"}, "refresh_policy": {"type": "string"}, "no_bulk_extraction_note": {"type": "string"}, "attribution_required": {"type": "array", "items": {"type": "string"}}, "sources": {"type": "array", "items": {"type": "object"}}}}]},
        "SearchRequest": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "q": {"type": "string", "maxLength": 100}, "sido": {"type": "string", "enum": SIDO_ENUM},
                "region": {"type": "string"},
                "budget_max_eok": {"type": "number", "minimum": 0}, "budget_min_eok": {"type": "number", "minimum": 0},
                "min_school_score": {"type": "number", "minimum": 0, "maximum": 100}, "min_balance_score": {"type": "number", "minimum": 0, "maximum": 100},
                "max_maint_fee_84": {"type": "number", "minimum": 0}, "min_households": {"type": "integer", "minimum": 0},
                "built_after": {"type": "integer", "minimum": 1900, "maximum": 2100}, "max_station_walk_min": {"type": "number", "minimum": 0},
                "sort": {"type": "string", "enum": SORT_ENUM}, "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 20},
                "offset": {"type": "integer", "minimum": 0, "maximum": 250, "default": 0},
            },
        },
        "SearchResponse": {
            "type": "object",
            "properties": {
                "ok": {"type": "boolean"}, "tool": {"type": "string", "example": "search_complex"}, "query": {"type": "object"},
                "total": {"type": "integer"}, "count": {"type": "integer"}, "offset": {"type": "integer"}, "limit": {"type": "integer"},
                "has_more": {"type": "boolean"}, "results": {"type": "array", "items": ref("ComplexCard")}, "links": ref("Links"), "meta": ref("Meta"),
            },
        },
        "MetricsRequest": {
            "type": "object", "additionalProperties": False,
            "anyOf": [{"required": ["id"]}, {"required": ["kapt_code"]}, {"required": ["name"]}],
            "properties": {"id": {"type": "string", "description": "Complex id (bp-101) or K-apt code"}, "kapt_code": {"type": "string"}, "name": {"type": "string", "description": "Exact apartment name"}},
        },
        "MetricsResponse": {"type": "object", "properties": {"ok": {"type": "boolean"}, "tool": {"type": "string", "example": "get_complex_metrics"}, "complex": ref("ComplexMetrics"), "links": ref("Links"), "meta": ref("Meta")}},
        "RecommendRequest": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "budget_eok": {"type": "number", "minimum": 0}, "sido": {"type": "string", "enum": SIDO_ENUM}, "region": {"type": "string"},
                "age_profile": {"type": "string", "enum": PROFILE_ENUM, "default": "plan"},
                "school_weight": {"type": "number", "minimum": 0, "maximum": 1},
                "weights": {"type": "object", "description": "Custom axis weights overriding age_profile. Keys: school, care, transit, life, housing; positive numbers, normalized.", "properties": {k: {"type": "number", "minimum": 0, "exclusiveMinimum": True} for k in AXES}, "additionalProperties": False},
                "min_households": {"type": "integer", "minimum": 0}, "built_after": {"type": "integer", "minimum": 1900, "maximum": 2100},
                "min_sale_count_3m": {"type": "integer", "minimum": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 10}, "offset": {"type": "integer", "minimum": 0, "maximum": 100, "default": 0},
            },
        },
        "ScoreBreakdown": {
            "type": "object",
            "properties": {"final_score": {"type": "integer"}, "base_score": {"type": "integer"}, "school_axis_score": {"type": "integer", "nullable": True}, "school_weight": {"type": "number", "nullable": True}, "base_profile": {"type": "string"}},
        },
        "RecommendResult": {
            "allOf": [
                ref("ComplexCard"),
                {"type": "object", "required": ["order", "score_breakdown"], "properties": {"order": {"type": "integer", "description": "1-based position in the sorted list (sorting index only, not a quality ranking)"}, "score_breakdown": ref("ScoreBreakdown")}},
            ]
        },
        "RecommendResponse": {
            "type": "object",
            "properties": {
                "ok": {"type": "boolean"}, "tool": {"type": "string", "example": "recommend_by_budget"}, "query": {"type": "object"},
                "total_candidates": {"type": "integer"}, "count": {"type": "integer"}, "offset": {"type": "integer"}, "limit": {"type": "integer"},
                "has_more": {"type": "boolean"},
                "excluded": {"type": "object", "properties": {"coord_approx": {"type": "integer"}, "no_price": {"type": "integer"}, "over_budget": {"type": "integer"}, "filtered_out": {"type": "integer"}, "insufficient_data": {"type": "integer"}}},
                "scoring": {"type": "object"}, "results": {"type": "array", "items": ref("RecommendResult")}, "links": ref("Links"), "meta": ref("Meta"),
            },
        },
        "RegionItem": {"type": "object", "properties": {"region_id": {"type": "string"}, "label": {"type": "string"}, "sido": {"type": "string"}, "complexes": {"type": "integer"}, "url": {"type": "string", "description": "Exact 학군 pSEO region page: https://hakgun.pages.dev/region/{region_slug}/"}, "dong_count": {"type": "integer", "description": "Number of dong pSEO pages under this region"}}},
        "RegionsResponse": {"type": "object", "properties": {"ok": {"type": "boolean"}, "tool": {"type": "string", "example": "list_regions"}, "query": {"type": "object"}, "count": {"type": "integer"}, "results": {"type": "array", "items": ref("RegionItem")}, "links": ref("Links"), "meta": ref("Meta")}},
        "HealthResponse": {"type": "object", "properties": {"ok": {"type": "boolean"}, "status": {"type": "string"}, "product": {"type": "string"}, "version": {"type": "string"}, "dataset_version": {"type": "string"}, "data_as_of": {"type": "string"}, "complexes": {"type": "integer"}, "regions": {"type": "integer"}, "load_ms": {"type": "number"}, "charging": {"type": "object"}}},
    }

    paths = {
        "/health": {"get": {"tags": ["meta"], "operationId": "health", "summary": "Health check", "security": [], "responses": {"200": resp("Server status and dataset info", ref("HealthResponse")), "429": {"$ref": "#/components/responses/TooManyRequests"}, "500": {"$ref": "#/components/responses/InternalError"}}}},
        "/healthz": {"get": {"tags": ["meta"], "operationId": "healthz", "summary": "Health check alias (load balancers / containers)", "security": [], "responses": {"200": resp("Server status and dataset info", ref("HealthResponse")), "429": {"$ref": "#/components/responses/TooManyRequests"}, "500": {"$ref": "#/components/responses/InternalError"}}}},
        "/v1/meta": {"get": {"tags": ["meta"], "operationId": "getMeta", "summary": "Dataset metadata, coverage, score formulas, field dictionary, enum dictionary, data quality notes, sources", "responses": {"200": resp("Public metadata", ref("MetaEnvelope")), "401": {"$ref": "#/components/responses/Unauthorized"}, "429": {"$ref": "#/components/responses/TooManyRequests"}, "500": {"$ref": "#/components/responses/InternalError"}}}},
        "/v1/sources": {"get": {"tags": ["meta"], "operationId": "getSources", "summary": "Source and license registry", "responses": {"200": resp("Source registry", {"type": "object", "properties": {"ok": {"type": "boolean"}, "sources": {"type": "array", "items": {"type": "object"}}, "meta": ref("Meta")}}), "401": {"$ref": "#/components/responses/Unauthorized"}, "429": {"$ref": "#/components/responses/TooManyRequests"}, "500": {"$ref": "#/components/responses/InternalError"}}}},
        "/v1/regions": {"get": {"tags": ["meta"], "operationId": "listRegions", "summary": f"List the {N_REGIONS} covered city/district regions", "parameters": P("sido"), "responses": {"200": resp("Regions with complex counts", ref("RegionsResponse"), {"ok": True, "tool": "list_regions", "count": 10, "results": ex_regions["results"], "links": ex_regions["links"], "meta": ex_regions["meta"]}), **std_errors}}},
        "/v1/search_complex": {
            "get": {
                "tags": ["search"], "operationId": "searchComplexGet", "summary": "Search apartment complexes (query string)",
                "description": f"Search {N_TOTAL:,} complexes by Korean name keyword, province/district, budget (84m2-converted reference price in 억원), maintenance fee, households, completion year, or percentile scores. Name matching ignores spaces, hyphens, dots and parentheses; 에스클래스 and S클래스 match each other. Returns compact cards only (limit 1-25).",
                "parameters": P("q", "sido", "region", "budget_max_eok", "budget_min_eok", "min_school_score", "min_balance_score", "max_maint_fee_84", "min_households", "built_after", "max_station_walk_min", "sort", "limit", "offset"),
                "responses": {"200": resp("Matching complexes", ref("SearchResponse"), ex_search), **std_errors},
            },
            "post": {
                "tags": ["search"], "operationId": "searchComplexPost", "summary": "Search apartment complexes (JSON body)",
                "requestBody": {"required": True, "content": {"application/json": {"schema": ref("SearchRequest"), "example": {"q": "중흥", "limit": 5}}}},
                "responses": {"200": resp("Matching complexes", ref("SearchResponse")), **std_errors},
            },
        },
        "/v1/complex/{id}": {
            "get": {
                "tags": ["metrics"], "operationId": "getComplexMetricsById", "summary": "Full metrics for one complex by id (complex id or K-apt code)",
                "parameters": [{"name": "id", "in": "path", "required": True, "description": "Complex id from search_complex (e.g. bp-101) or K-apt code (e.g. A44080402)", "schema": {"type": "string"}, "example": "bp-101"}],
                "responses": {"200": resp("Complex metrics", ref("MetricsResponse"), ex_metrics), "404": not_found, **std_errors},
            }
        },
        "/v1/get_complex_metrics": {
            "get": {
                "tags": ["metrics"], "operationId": "getComplexMetricsGet", "summary": "Full metrics by id / kapt_code / name (query string)",
                "parameters": [
                    {"name": "id", "in": "query", "schema": {"type": "string"}}, {"name": "kapt_code", "in": "query", "schema": {"type": "string"}}, {"name": "name", "in": "query", "schema": {"type": "string"}},
                ],
                "responses": {"200": resp("Complex metrics", ref("MetricsResponse")), "404": not_found, **std_errors},
            },
            "post": {
                "tags": ["metrics"], "operationId": "getComplexMetricsPost", "summary": "Full metrics by id / kapt_code / exact name (JSON body)",
                "requestBody": {"required": True, "content": {"application/json": {"schema": ref("MetricsRequest"), "example": {"id": "bp-101"}}}},
                "responses": {"200": resp("Complex metrics", ref("MetricsResponse")), "404": not_found, **std_errors},
            },
        },
        "/v1/recommend_by_budget": {
            "get": {
                "tags": ["recommend"], "operationId": "recommendByBudgetGet", "summary": "Sort complexes by budget, age profile and school weight (query string)",
                "description": "Sorts complexes inside a budget and region by transparent weighted percentile scores. age_profile: infant | elem | mid | high | plan. school_weight (0-1): final = round((1-w) × base + w × school_axis). weights: custom axis weights {school, care, transit, life, housing}. Excluded counts are reported. Reference sorting only — NOT a quality rating or recommendation.",
                "parameters": P("budget_eok", "sido", "region", "age_profile", "school_weight", "weights", "min_households", "built_after", "min_sale_count_3m", "rec_limit", "rec_offset"),
                "responses": {"200": resp("Sorted complexes with score breakdown and exclusion counts", ref("RecommendResponse")), **std_errors},
            },
            "post": {
                "tags": ["recommend"], "operationId": "recommendByBudgetPost", "summary": "Sort complexes by budget, age profile and school weight (JSON body)",
                "requestBody": {"required": True, "content": {"application/json": {"schema": ref("RecommendRequest"), "example": {"sido": "인천광역시", "region": "bp", "budget_eok": 5, "age_profile": "elem", "school_weight": 0.5, "limit": 5}}}},
                "responses": {"200": resp("Sorted complexes with score breakdown and exclusion counts", ref("RecommendResponse"), ex_reco), **std_errors},
            },
        },
    }

    doc = {
        "openapi": "3.0.3",
        "info": {
            "title": "kr-apt-school-mcp — Korea Apartment & School Data API",
            "version": API_VERSION,
            "description": (
                f"REST API over a normalized public-data snapshot of **{N_TOTAL:,} apartment complexes in {N_REGIONS} city/district regions of Seoul, Gyeonggi, Incheon, Busan, Daegu, Daejeon, Gwangju, Ulsan and Sejong, South Korea** "
                f"(snapshot {AS_OF}, dataset v{DS_VER}): MOLIT real transaction prices (resale/jeonse/monthly/presale), K-apt common-area maintenance "
                "fees, reserve fund and parking, assigned elementary schools, nearest middle/high schools and schoolinfo advancement indicators, "
                "academy counts, daycare/kindergarten, subway access, living amenities, population, and transparent 0–100 percentile reference scores.\n\n"
                "**MCP endpoint (Streamable HTTP, read-only)**: `POST /mcp` — supports the **MCP 2026-07-28 stateless** protocol "
                "(`params._meta` protocol version, `server/discover`, `MCP-Protocol-Version` / `Mcp-Method` / `Mcp-Name` headers, "
                "`resultType: \"complete\"`) and legacy dual-era clients (2025-11-25 / 2025-06-18 / 2025-03-26 / 2024-11-05). "
                "`GET /mcp` returns 405. Health check: `GET /health` or `GET /healthz`.\n\n"
                "**Guards**: per-IP rate limit (default 120 req/min), 64 KB body cap, 15 s read timeout, 64 concurrent connections, "
                "strict JSON + schema validation, sanitized error messages.\n\n"
                "**Tools / endpoints**\n"
                "- `search_complex` — GET/POST `/v1/search_complex`\n"
                "- `get_complex_metrics` — GET `/v1/complex/{id}` or GET/POST `/v1/get_complex_metrics`\n"
                "- `recommend_by_budget` — GET/POST `/v1/recommend_by_budget`\n"
                "- `list_regions` — GET `/v1/regions`\n\n"
                "**Companion pSEO deep links (학군 ↔ MCP)**: every complex card/metrics object carries `url` (exact 학군 pSEO page "
                "`https://hakgun.pages.dev/apt/{complex_id}/`), `region_url` (`https://hakgun.pages.dev/region/{region_slug}/`), "
                "`dong_url` (`https://hakgun.pages.dev/region/{region_slug}/{dong_slug}/`) and `fee_meter_url` "
                f"(`https://apt-fee-meter.pages.dev/complex/{{kapt_code}}/`, {N_FEE:,} covered complexes). Every response carries a top-level "
                "`links` object with CTA links: recommendation wizard `https://hakgun.pages.dev/#recommendHero`, 관리비미터 "
                "`https://apt-fee-meter.pages.dev/`, 리틀리 `https://litt.ly/cranbeldor`. All companion sites are free (0 KRW).\n\n"
                "**Properties**: 100% local normalized JSON snapshot (no upstream calls, sub-50 ms warm queries, no personal data). "
                "Attribution: MOLIT Real Transaction Public System, K-apt / MOLIT common maintenance fee data, schoolinfo (KERIS) · Ministry of Education, "
                "Korea Educational Environments Protection Agency (attendance zones & school locations), Incheon/Gyeonggi/Seoul education offices, "
                "Small Enterprise and Market Service commercial district data, HIRA, MOIS, and © OpenStreetMap contributors (ODbL 1.0 — OSM-derived "
                "fields: station/park/library/big-mart distances and counts, road-crossing estimate, some district-approximate coordinates, the "
                "transit/life score components, and the combined balance/profile scores).\n\n"
                f"**Disclaimer**: percentile scores (0–100) are relative positions among the {N_TOTAL:,} monitored complexes — reference sorting indices, "
                "NOT quality ratings, school rankings, recommendations, or appraisals. Prices are reported transactions only (no asking prices). "
                "`price_84m2_eok` is a pyeong-based conversion (exclusive-area median per 3.3m2 × 84 ÷ 3.3058 ÷ 10,000), not an actual 84m2 "
                "transaction. Common maintenance fee 84m2 uses BILLED area, not exclusive floor area. Verify with original sources before "
                "housing or financial decisions. Bulk extraction or redistribution of non-OSM data requires a written license; OSM-derived data is "
                "available under the ODbL 1.0 share-alike terms (ODbL §§4.4/4.6), and this note does not limit rights granted by the ODbL (§4.7). "
                "For Incheon complexes, pediatric_clinic and pharmacy indicators are null due to incomplete source coverage (see data_quality)."
            ),
            "contact": {"name": "kr-apt-school-mcp", "url": "https://apify.com/"},
            "license": {"name": "MIT", "url": "https://opensource.org/licenses/MIT"},
        },
        "servers": [{"url": "https://{host}", "description": "Deployed kr-apt-school-mcp host. Default is the free live instance https://kr-apt-school-mcp.onrender.com (Render free tier: sleeps when idle). Substitute your own HTTPS domain or an Apify Server Actor host if self-hosting. For RapidAPI, the RapidAPI proxy URL is used instead of this server entry.", "variables": {"host": {"default": "kr-apt-school-mcp.onrender.com", "description": "Host of the deployed kr-apt-school-mcp server (live: kr-apt-school-mcp.onrender.com)"}}}, {"url": "http://localhost:8787", "description": "Local development server (python -m kr_apt_mcp serve)"}],
        "tags": [{"name": "search", "description": "Search apartment complexes"}, {"name": "metrics", "description": "Full metrics for one complex"}, {"name": "recommend", "description": "Sort complexes by budget and weights"}, {"name": "meta", "description": "Dataset metadata, sources, regions"}],
        "security": [{"RapidApiKey": []}, {"ApiKeyAuth": []}, {}],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "RapidApiKey": {"type": "apiKey", "in": "header", "name": "x-rapidapi-key", "description": "Subscription key sent by RapidAPI clients to the RapidAPI proxy (injected by the RapidAPI proxy on the request to the origin; not used when calling the origin directly)."},
                "ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "x-api-key", "description": "Optional shared key when the server is started with KR_APT_MCP_API_KEY."},
            },
            "parameters": params,
            "responses": {
                "BadRequest": error_resp("Invalid argument"),
                "Unauthorized": error_resp("Missing or invalid API key / RapidAPI proxy secret"),
                "NotFound": error_resp("Complex or resource not found"),
                "RequestTimeout": error_resp("Request body read timed out (KR_APT_MCP_REQUEST_TIMEOUT_S)"),
                "PayloadTooLarge": error_resp("Request body exceeds 64 KB"),
                "UriTooLong": error_resp("Request URI exceeds 2048 characters"),
                "UnsupportedMediaType": error_resp("Content-Type must be application/json"),
                "TooManyRequests": error_resp("Rate limit exceeded (Retry-After: 60)"),
                "InternalError": error_resp("Internal error (sanitized; ref id only)"),
                "ServiceUnavailable": error_resp("Too many concurrent connections (Retry-After: 5)"),
            },
            "schemas": schemas,
        },
    }

    out_path = os.path.join(ROOT, "openapi.yaml")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("# OpenAPI 3.0.3 — generated by scripts/build_openapi.py from live dataset examples\n")
        yaml.dump(doc, f, Dumper=_NoAliasDumper, allow_unicode=True, sort_keys=False, default_flow_style=False, width=120)
    print("wrote", out_path, os.path.getsize(out_path), "bytes; schemas:", len(schemas), "paths:", len(paths))


if __name__ == "__main__":
    main()
