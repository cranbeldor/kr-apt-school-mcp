#!/usr/bin/env python3
"""Build the self-contained, normalized data pack for kr-apt-school-mcp.

Source (READ-ONLY):
    work/school_district_site/data/index.json
    work/school_district_site/data/osm_index.json
    work/school_district_site/data/regions/*.json
    work/school_district_site/data/metrics_schema.json

Output:
    work/kr_public_mcp/data/index.json.gz    -> lightweight searchable summaries + scores
    work/kr_public_mcp/data/details.json.gz  -> full nested metrics per complex (lazy loaded)
    work/kr_public_mcp/data/meta.json        -> dataset metadata, sources, attribution, coverage
    work/kr_public_mcp/data/sources.json     -> source/license registry
    work/kr_public_mcp/data/regions.json     -> 93 region labels

Nothing in work/school_district_site is modified.

Scoring (percentile 0..100, higher = relatively more of that public indicator):
  * 5 axis scores replicate the public site's 5-axis radar logic (same as site v2.2)
      school(학군·학원), care(보육), transit(교통), life(생활), housing(주거)
  * balance = round(0.6 * harmonic_mean(5 axes) + 0.4 * arithmetic_mean(5 axes))
  * age-profile weighted percentile scores replicate the site recommendation wizard.
These are transparent *relative percentile indices*, not school/community quality ratings.
"""
from __future__ import annotations

import bisect
import glob
import gzip
import json
import math
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PKG_ROOT = os.path.dirname(HERE)
WS_ROOT = os.path.dirname(os.path.dirname(PKG_ROOT))
SITE_DATA = os.path.join(WS_ROOT, "work", "school_district_site", "data")
OUT_DIR = os.path.join(PKG_ROOT, "data")

PYEONG_M2 = 3.3058  # one pyeong in m^2 (1평 = 3.3058㎡)

# Axes from school_district_pipeline/v20/top_summary_expected_v180.py
AXES = [
    ("school", "학군·학원", [("elem", 0.35, True), ("mid", 0.25, True), ("high", 0.15, True), ("acad3", 0.25, False)]),
    ("care", "보육", [("dc", 0.45, False), ("kc", 0.35, False), ("kdn", 0.20, True)]),
    ("transit", "교통", [("walk", 0.50, True), ("lines", 0.25, False), ("stn", 0.25, False)]),
    ("life", "생활", [("park", 0.30, True), ("mart", 0.20, False), ("ped", 0.20, False), ("lib", 0.15, True), ("pharm", 0.15, False)]),
    ("housing", "주거", [("hh", 0.50, False), ("yr", 0.30, False), ("pp", 0.20, False)]),
]

# Age profiles from school_district_site/app.js (WIZ_AGES)
PROFILES = {
    "infant": {
        "label_ko": "미취학·영유아",
        "w": {"dc": 0.28, "kc": 0.18, "kdn": 0.14, "park": 0.20, "ae": 0.12, "ped": 0.08},
        "inv": {"kdn", "park", "ae"},
    },
    "elem": {
        "label_ko": "초등학생",
        "w": {"ae": 0.28, "epc": 0.18, "acad3": 0.18, "ac3": 0.08, "lib": 0.10, "park": 0.10, "dc": 0.08},
        "inv": {"ae", "epc", "lib", "park"},
    },
    "mid": {
        "label_ko": "중학생",
        "w": {"msr": 0.30, "ac3": 0.18, "acad3": 0.18, "mtps": 0.12, "station": 0.12, "lib": 0.10},
        "inv": {"mtps", "station", "lib"},
    },
    "high": {
        "label_ko": "고등학생",
        "w": {"u4": 0.30, "st3": 0.18, "acad3": 0.14, "station": 0.14, "lib": 0.12, "hpc": 0.12},
        "inv": {"station", "lib", "hpc"},
    },
    "plan": {"label_ko": "자녀 계획·기타(5축 밸런스)", "w": None, "inv": set()},
}

# Light OSM-derived keys merged into the index (same rule as the website: only fill when missing)
OSM_KEYS = ["elem", "mid", "high", "walk", "lines", "stn", "park", "mart", "ped", "lib", "pharm"]

# Field dictionary for the summary record (key -> [Korean label, unit, source group])
FIELD_DICTIONARY = {
    "price.sale_median_3m_eok": ["최근 3개월 중위 매매 실거래가", "억원", "molit_trade"],
    "price.price_per_pyeong_10k_krw": ["전용면적 3.3㎡당 중위 실거래가(3개월, 전용면적 기준)", "만원", "molit_trade"],
    "price.price_84m2_eok": ["84㎡ 환산 참고가 = 전용 3.3㎡당 실거래가 × 84 ÷ 3.3058 ÷ 10,000", "억원", "molit_trade"],
    "price.sale_count_3m": ["최근 3개월 매매 거래 건수", "건", "molit_trade"],
    "price.sale_count_12m": ["최근 1년 매매 거래 건수", "건", "molit_trade"],
    "price.jeonse_rate_pct": ["전세가율(전세보증금/매매중위×100, 참고)", "%", "molit_trade"],
    "price.jeonse_count_3m": ["최근 3개월 신규 전세 건수", "건", "molit_trade"],
    "maintenance.common_maint_fee_84m2_krw": ["공용관리비 84㎡(부과면적 기준, 개별사용료·장충금 제외)", "원/월", "kapt_cost"],
    "maintenance.common_maint_fee_m2_krw": ["공용관리비 ㎡당", "원/㎡", "kapt_cost"],
    "maintenance.reserve_fund_m2_krw": ["장기수선충당금 ㎡당", "원/㎡", "kapt_cost"],
    "maintenance.reserve_fund_per_household_krw": ["세대당 장기수선충당금", "원/월", "kapt_cost"],
    "parking.parking_per_household": ["세대당 주차대수", "대/세대", "kapt"],
    "parking.parking_total_spaces": ["주차면수 합계", "면", "kapt"],
    "school.assigned_elem": ["배정 초등학교(통학구역)", "", "school_zone"],
    "school.assigned_elem_dist_m": ["배정초까지 직선거리", "m", "school_location"],
    "school.assigned_elem_per_class": ["배정초 학급당 학생 수", "명", "schoolinfo"],
    "school.assigned_elem_students_per_teacher": ["배정초 교원 1인당 학생 수(학생수÷교원수, 낮을수록 여유)", "명/교원", "schoolinfo"],
    "school.elem_cross_bigroad": ["통학길 큰길 교차(직선 추정)", "", "osm"],
    "school.assigned_elem_care_rooms": ["배정초 초등돌봄교실(오후)", "실", "schoolinfo"],
    "school.elem_violence_prevent_min": ["배정초 학교폭력 예방교육 시간(학급당)", "분", "schoolinfo"],
    "school.mid_special_private_rate": ["최근접 중학교 특목·자율고 진학률(서울·인천=졸업자 대비, 경기=진학자계 대비)", "%", "schoolinfo"],
    "school.general_high_univ4y_rate": ["최근접 일반고 진학자 중 4년제 비중(재수·취업·미진학은 분모 제외)", "%", "schoolinfo"],
    "school.high_univ4y_rate": ["가까운 고교 진학자 중 4년제 비중(유형 무관)", "%", "schoolinfo"],
    "school.mid_students_per_teacher": ["가까운 중학교 교원 1인당 학생 수", "명/교원", "schoolinfo"],
    "school.high_per_class": ["가까운 고등학교 학급당 학생 수", "명", "schoolinfo"],
    "school.high_students_per_teacher": ["가까운 고등학교 교원 1인당 학생 수", "명/교원", "schoolinfo"],
    "school.nearest_elem": ["최근접 초등학교(배정 아님)", "", "school_location"],
    "school.elem_dist_m": ["최근접 초교까지 직선거리(배정 아님)", "m", "school_location"],
    "school.nearest_mid": ["최근접 중학교(배정 아님)", "", "school_location"],
    "school.mid_dist_m": ["최근접 중학교까지 직선거리(배정 아님)", "m", "school_location"],
    "school.nearest_high": ["최근접 고등학교(배정 아님)", "", "school_location"],
    "school.high_dist_m": ["최근접 고교까지 직선거리(배정 아님)", "m", "school_location"],
    "academy.academy_1km": ["반경 1km 학원·교습소", "곳", "academy"],
    "academy.academy_3km": ["반경 3km 학원·교습소", "곳", "academy"],
    "academy.academy_course_3km": ["반경 3km 교과 중심 학원", "곳", "academy"],
    "academy.academy_arts_3km": ["반경 3km 예체능 학원", "곳", "academy"],
    "academy.academy_3km_pct_sido": ["학원 3km 시·도 백분위", "%", "academy"],
    "childcare.daycare_1km": ["반경 1km 어린이집", "곳", "daycare"],
    "childcare.kinder_1km": ["반경 1km 유치원", "곳", "kinder"],
    "childcare.kinder_nearest_m": ["최근접 유치원까지", "m", "kinder"],
    "transit.station_name": ["최근접 지하철역", "", "osm"],
    "transit.station_dist_m": ["최근접 역까지", "m", "osm"],
    "transit.station_walk_min": ["최근접 역 도보 추정", "분", "osm"],
    "transit.lines_1_5km_cnt": ["반경 1.5km 지하철 노선 수", "개", "osm"],
    "transit.stations_1_5km_cnt": ["반경 1.5km 역 수", "곳", "osm"],
    "life.park_dist_m": ["가까운 공원까지", "m", "osm"],
    "life.mart_convenience_500m": ["반경 500m 마트·편의점", "곳", "osm"],
    "life.pediatric_clinic_1km": ["반경 1km 소아청소년과", "곳", "hira"],
    "life.library_dist_m": ["가까운 도서관까지", "m", "osm"],
    "life.library_1km": ["반경 1km 도서관", "곳", "osm"],
    "life.pharmacy_1km": ["반경 1km 약국", "곳", "hira"],
    "life.bigmart_dist_m": ["가까운 대형마트까지", "m", "osm"],
    "life.hospital_dist_m": ["가까운 병원까지", "m", "hira"],
    "life.pediatric_clinic_dist_m": ["가까운 소아청소년과까지", "m", "hira"],
    "study.study_cafe_1km": ["반경 1km 독서실·스터디카페", "곳", "academy"],
    "study.study_cafe_3km": ["반경 3km 독서실·스터디카페", "곳", "academy"],
    "scores.school": ["학군·학원 축 백분위(0~100)", "점", "derived"],
    "scores.care": ["보육 축 백분위(0~100)", "점", "derived"],
    "scores.transit": ["교통 축 백분위(0~100)", "점", "derived"],
    "scores.life": ["생활 축 백분위(0~100)", "점", "derived"],
    "scores.housing": ["주거 축 백분위(0~100)", "점", "derived"],
    "scores.balance": ["5축 밸런스 점수(0~100)", "점", "derived"],
    "scores.profile.infant": ["영유아 가중 백분위 점수(0~100)", "점", "derived"],
    "scores.profile.elem": ["초등 가중 백분위 점수(0~100)", "점", "derived"],
    "scores.profile.mid": ["중등 가중 백분위 점수(0~100)", "점", "derived"],
    "scores.profile.high": ["고등 가중 백분위 점수(0~100)", "점", "derived"],
}

# Readable public field names for the internal lightweight index codes used by score profiles.
PROFILE_FIELD_NAMES = {
    "ae": "assigned_elem_dist_m",
    "epc": "assigned_elem_per_class",
    "acad3": "academy_3km",
    "ac3": "academy_course_3km",
    "aa3": "academy_arts_3km",
    "lib": "library_dist_m",
    "park": "park_dist_m",
    "dc": "daycare_1km",
    "kc": "kinder_1km",
    "kdn": "kinder_nearest_m",
    "ped": "pediatric_clinic_1km",
    "msr": "mid_special_private_rate",
    "mtps": "mid_students_per_teacher",
    "station": "station_dist_m",
    "st3": "study_cafe_3km",
    "u4": "general_high_univ4y_rate",
    "hpc": "high_per_class",
    "elem": "elem_dist_m",
    "mid": "mid_dist_m",
    "high": "high_dist_m",
    "walk": "station_walk_min",
    "lines": "lines_1_5km_cnt",
    "stn": "stations_1_5km_cnt",
    "mart": "mart_convenience_500m",
    "pharm": "pharmacy_1km",
    "hh": "households",
    "yr": "built_year",
    "pp": "parking_per_household",
}

ENUM_DICTIONARY = {
    "heating": {"개별난방": "individual heating", "지역난방": "district heating", "중앙난방": "central heating", "개별난방+기타": "individual + other", "기타": "other"},
    "hall": {"계단식": "staircase type", "복도식": "corridor type", "혼합식": "mixed", "기타": "other"},
    "management_type": {"위탁관리": "outsourced management", "자치관리": "self-management", "위탁관리(직영+위탁)": "outsourced (direct + outsourced)", "자치관리(직영)": "self-management (direct)", "위탁관리(총액관리제)": "outsourced (lump-sum)", "관리방식미정": "undecided", "기타": "other"},
    "elem_cross_bigroad": {"없음": "no major-road crossing (straight-line estimate)", "횡단 있음": "major-road crossing present (straight-line estimate)"},
    "assigned_elem_overcrowd": {"과밀(28명+)": "overcrowded (28+ students per class)", "기준 미만": "below threshold"},
    "mid_gender": {"남녀공학": "co-ed", "공학": "co-ed", "남학교": "boys only", "남": "boys only", "여학교": "girls only", "여": "girls only"},
    "high_gender": {"남녀공학": "co-ed", "공학": "co-ed", "남학교": "boys only", "남": "boys only", "여학교": "girls only", "여": "girls only"},
    "high_type": {"일반": "general high school", "특성화": "vocational (specialized)", "자율형": "autonomous private/public", "특목": "special-purpose", "영재학교": "gifted school"},
    "bool_note": "true/false/null; null = not collected or not disclosed",
}

SOURCE_REGISTRY = [
    {
        "id": "kapt",
        "name": "K-apt 공동주택관리정보시스템 / 국토교통부 공용관리비 정보",
        "provider": "국토교통부 · 한국부동산원",
        "used_for": "단지 기본정보(세대수·준공연도·동수·층수·난방·복도·관리방식·승강기·주차면수) 및 공용관리비·장기수선충당금",
        "license": "공공데이터포털(data.go.kr) 공개 데이터 — 출처표시. 상업적 재배포 전 각 데이터셋 이용허락범위 확인 필요.",
        "url": "https://www.data.go.kr/data/15057937/openapi.do",
        "as_of": "2026-12",
    },
    {
        "id": "molit_trade",
        "name": "국토교통부 실거래가 공개시스템 (매매·전월세·분양권)",
        "provider": "국토교통부",
        "used_for": "최근 1년 매매·전월세·분양권 전매 실거래. 매매 3개월 중위(2026-10~12)·3.3㎡당 실거래가·전세가율·전월세 보증금/월세",
        "license": "공공데이터포털 공개 데이터 — 출처표시.",
        "url": "https://rt.molit.go.kr/",
        "as_of": "2026-12-18 (metro) / 2026-12-22 (3 local districts) / 2026-12-23 (8 local districts)",
    },
    {
        "id": "applyhome",
        "name": "한국부동산원 청약홈 APT 분양정보 · 입주자모집공고",
        "provider": "한국부동산원",
        "used_for": "입주예정월·입주 전 단지 목록·공급세대수 보강",
        "license": "공공데이터포털 공개 데이터 — 출처표시.",
        "url": "https://www.applyhome.co.kr/",
        "as_of": "2026-12",
    },
    {
        "id": "school_zone",
        "name": "한국교육시설안전원 초등학교 통학구역·학교-학구도 연계정보·초중등학교 위치",
        "provider": "한국교육시설안전원",
        "used_for": "배정 초등학교(통학구역)·배정초 거리·최근접 초·중·고등학교 위치/거리",
        "license": "이용허락범위 제한 없음(공공데이터포털 안내 기준)",
        "url": "https://www.data.go.kr/",
        "as_of": "2026-10-01",
    },
    {
        "id": "schoolinfo",
        "name": "학교알리미 공개용 데이터 · 졸업생의 진로 현황",
        "provider": "한국교육학술정보원(KERIS) · 교육부",
        "used_for": "학급당 학생 수·교원 1인당 학생 수·과밀학급·초등돌봄교실·학교폭력 예방교육 실적·중학교 특목/자율고 진학률·고교 4년제 진학 비중",
        "license": "공공누리 제1유형(출처표시) — 상업적 이용 가능",
        "url": "https://www.schoolinfo.go.kr/",
        "as_of": "2026-04-01",
    },
    {
        "id": "edu_office",
        "name": "인천광역시교육청 학교현황 · 경기도교육청 유초중등 교육통계 · 서울 열린데이터광장 학교 기본정보 · 유치원 현황",
        "provider": "인천광역시교육청 · 경기도교육청 · 서울특별시교육청",
        "used_for": "학교별 학생·학급·교원 수, 남녀공학, 고교 유형, 유치원 원아 수",
        "license": "공공누리 제1유형(출처표시) 또는 각 포털 공개 조건 — 출처표시.",
        "url": "https://data.go.kr/",
        "as_of": "2026-04-01",
    },
    {
        "id": "academy",
        "name": "소상공인시장진흥공단 상가(상권)정보 + 인천·경기·서울 교육청 학원 명부",
        "provider": "소상공인시장진흥공단 · 인천광역시교육청 · 경기도교육청",
        "used_for": "반경 500m·1km·3km 학원·교습소 수(교과/예체능), 교습비·정원·교습분야, 독서실·스터디카페 수",
        "license": "상권정보: 이용허락 제한 없음(공공데이터포털 안내 기준). 교육청 학원 명부: 각 교육청 공개 조건 — 출처표시.",
        "url": "https://www.data.go.kr/",
        "as_of": "2026-09-30",
    },
    {
        "id": "daycare",
        "name": "전국어린이집표준데이터",
        "provider": "교육부 · 한국사회보장정보원",
        "used_for": "반경 500m·1km 어린이집 수·정원·유형(국공립/민간/가정)",
        "license": "공공누리 제1유형(출처표시) — 상업적 이용 가능",
        "url": "https://www.data.go.kr/data/15013108/standard.do",
        "as_of": "2026-09",
    },
    {
        "id": "kinder",
        "name": "유치원알리미 정보공시지표(원비현황) · 유치원 현황",
        "provider": "교육부 · 한국교육학술정보원",
        "used_for": "반경 500m·1km 유치원 수·원아 수·시군구 평균 원비(사립 만3·4세)",
        "license": "공공누리 제1유형(출처표시) — 출처표시.",
        "url": "https://e-childschoolinfo.moe.go.kr/",
        "as_of": "2026-10-01",
    },
    {
        "id": "hira",
        "name": "건강보험심사평가원 전국 병의원 및 약국 현황",
        "provider": "건강보험심사평가원",
        "used_for": "최근접 병원·소아청소년과 거리, 반경 1km 소아청소년과·약국 수",
        "license": "공공저작물 출처표시(공공누리 제1유형)",
        "url": "https://www.data.go.kr/data/15051059/fileData.do",
        "as_of": "2026-09-30",
    },    {
        "id": "mois",
        "name": "행정안전부 주민등록인구통계",
        "provider": "행정안전부",
        "used_for": "행정동 인구·학령인구·연령별 비율",
        "license": "공공누리 제1유형(출처표시)",
        "url": "https://jumin.mois.go.kr/",
        "as_of": "2026-11",
    },
    {
        "id": "osm",
        "name": "OpenStreetMap 기여자 (지하철역·노선·공원·도서관·대형마트·마트/편의점·도로)",
        "provider": "© OpenStreetMap contributors",
        "used_for": "지하철역·노선·도보 추정, 공원·도서관·대형마트 거리, 도서관·마트/편의점 반경 개수, 통학길 큰길 교차 추정, 일부 단지의 동 단위 근사 좌표(ODbL 1.0). ※ 학교 거리(elem/mid/high)는 학교위치 공시(한국교육시설안전원), 소아청소년과·약국 수는 심평원, 학원·독서실은 상가·교육청 자료입니다.",
        "license": "ODbL 1.0 (Open Database License) — © OpenStreetMap contributors · https://www.openstreetmap.org/copyright",
        "url": "https://www.openstreetmap.org/copyright",
        "odbl_offer_url": "https://cranbeldor.github.io/kr-apt-school-mcp/odbl/osm_derived_fields.json.gz",
        "odbl_notice_url": "https://cranbeldor.github.io/kr-apt-school-mcp/odbl/README.md",
        "odbl_license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
        "as_of": "2026-12",
    },
    {
        "id": "derived",
        "name": "kr-apt-school-mcp 파생 지표(백분위 점수·가격 환산 참고가·전세가율)",
        "provider": "kr-apt-school-mcp",
        "used_for": "5축 백분위 점수, 나이별 가중 점수, 84㎡ 환산 참고가, 전세가율",
        "license": "파생 지표는 원천별 라이선스(공공데이터 출처표시 / OSM ODbL 1.0)를 승계합니다.",
        "url": "https://cranbeldor.github.io/kr-apt-school-mcp/ATTRIBUTION.md",
        "as_of": "2026-12-23",
    },
]


def js_round(x: float) -> int:
    """JavaScript Math.round semantics (half up) for non-negative numbers."""
    return int(math.floor(x + 0.5))


def num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and not (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return v
    return None


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    print("Reading source data from", SITE_DATA)
    index = load_json(os.path.join(SITE_DATA, "index.json"))
    osm = load_json(os.path.join(SITE_DATA, "osm_index.json")).get("items", {})
    metrics_schema = load_json(os.path.join(SITE_DATA, "metrics_schema.json"))

    regions = index["regions"]
    region_by_id = {r["id"]: r for r in regions}

    # ---- load full region detail files ----
    details = {}
    detail_order = []
    for fp in sorted(glob.glob(os.path.join(SITE_DATA, "regions", "*.json"))):
        doc = load_json(fp)
        rid = doc["region"]["id"]
        for c in doc.get("complexes") or []:
            cid = c["id"]
            if cid in details:
                # duplicate ids across region files should not exist; keep the first
                print("WARN duplicate complex id", cid, fp, file=sys.stderr)
                continue
            details[cid] = c
            detail_order.append(cid)
    print("regions:", len(regions), " complexes:", len(details), " index items:", len(index["items"]))

    # ---- merge light index + OSM-derived keys ----
    recs = []
    for it in index["items"]:
        cid = it["id"]
        c = dict(it)
        o = osm.get(cid) or {}
        for k in OSM_KEYS:
            if c.get(k) is None and o.get(k) is not None:
                c[k] = o[k]
        rid = c["r"]
        reg = region_by_id.get(rid) or {}
        c["_region_label"] = reg.get("label") or c.get("gu")
        c["_sido"] = c.get("sido") or reg.get("sido")
        # Data quality: the source snapshot's HIRA pediatric-clinic / pharmacy coverage for
        # Incheon is incomplete (0-count share 41%/76% vs ~0.1% in Seoul), so those two
        # indicators are treated as missing (null) for Incheon complexes and excluded from
        # percentile distributions and the life/infant scores.
        if c["_sido"] == "인천광역시":
            c["ped"] = None
            c["pharm"] = None
            c["_hira_partial"] = True
        recs.append(c)

    # ---- percentile arrays ----
    paths = sorted({p for _, _, parts in AXES for p, _, _ in parts}
                   | {k for prof in PROFILES.values() if prof["w"] for k in prof["w"]})
    pct_arrays = {}
    for p in paths:
        arr = sorted(v for v in (num(c.get(p)) for c in recs) if v is not None)
        pct_arrays[p] = arr
    print("percentile arrays:", {p: len(a) for p, a in pct_arrays.items()})

    def pct(p, x):
        arr = pct_arrays[p]
        lo = bisect.bisect_left(arr, x)
        hi = bisect.bisect_right(arr, x)
        return ((lo + 0.5 * (hi - lo)) / len(arr)) * 100

    def axis_score(c, parts):
        total_w = sum(w for _, w, _ in parts)
        if not total_w:
            return None
        s = wsum = 0.0
        for p, w, inv in parts:
            v = num(c.get(p))
            if v is None:
                continue
            pv = pct(p, v)
            if inv:
                pv = 100.0 - pv
            s += pv * w
            wsum += w
        if wsum / total_w < 0.5:
            return None
        return js_round(s / wsum)

    def profile_score(c, profile):
        if not profile["w"]:
            return None
        total_w = sum(profile["w"].values())
        s = wsum = 0.0
        for p, w in profile["w"].items():
            v = num(c.get(p))
            if v is None:
                continue
            pv = pct(p, v)
            if p in profile["inv"]:
                pv = 100.0 - pv
            s += pv * w
            wsum += w
        if not total_w or wsum / total_w < 0.6:
            return None
        return js_round(s / wsum)

    def balance_score(axes5):
        if any(a is None for a in axes5):
            return None
        s = sum(axes5)
        avg = s / len(axes5)
        if any(a <= 0 for a in axes5):
            hmean = 0.0
        else:
            hmean = len(axes5) / sum(1.0 / a for a in axes5)
        return js_round(0.6 * hmean + 0.4 * avg)

    # ---- build summaries ----
    summary_items = []
    for c in recs:
        cid = c["id"]
        d = details.get(cid) or {}
        sc_detail = d.get("school") or {}
        axis_scores = [axis_score(c, parts) for _, _, parts in AXES]
        axis_map = {key: axis_scores[i] for i, (key, _, _) in enumerate(AXES)}
        prof_scores = {}
        for pid, prof in PROFILES.items():
            if pid == "plan":
                prof_scores[pid] = balance_score(axis_scores)
            else:
                prof_scores[pid] = profile_score(c, prof)
        rtp = num(c.get("rtp"))
        price84 = round(rtp * 84 / PYEONG_M2 / 10000.0, 4) if rtp and rtp > 0 else None
        # Normalize road address to include province + district prefix when the source only has a street part.
        road_raw = d.get("road_addr") or d.get("address") or (d.get("kapt") or {}).get("addr")
        road_address = road_raw
        if isinstance(road_raw, str) and road_raw.strip():
            road_raw = road_raw.strip()
            sido_v = c.get("_sido") or ""
            gu_v = c.get("gu") or ""
            if not (road_raw.startswith(sido_v) or road_raw.startswith(gu_v.split(" ")[0]) or road_raw.startswith(gu_v)):
                prefix = " ".join(x for x in (sido_v, gu_v) if x)
                if prefix:
                    road_address = prefix + " " + road_raw
        summary = {
            "id": cid,
            "kapt_code": d.get("kaptCode") or (d.get("kapt") or {}).get("code"),
            "name": c.get("name"),
            "sido": c.get("_sido"),
            "region_id": c.get("r"),
            "region_label": c.get("_region_label"),
            "gu": c.get("gu"),
            "dong": c.get("dong"),
            "road_address": road_address,
            "lat": c.get("lat"),
            "lng": c.get("lng"),
            "coord_approx": bool(c.get("apx")),
            "households": num(c.get("hh")),
            "built_year": num(c.get("yr")),
            "floors_max": num((d.get("housing") or {}).get("floors_max") or (d.get("kapt") or {}).get("floors_max")),
            "dongs": num((d.get("housing") or {}).get("dongs") or (d.get("kapt") or {}).get("dongs")),
            "price": {
                "sale_median_3m_eok": num(c.get("rt")),
                "price_per_pyeong_10k_krw": rtp,
                "price_84m2_eok": price84,
                "sale_count_3m": num(c.get("rt3")),
                "sale_count_12m": num((d.get("rt") or {}).get("rt_cnt_12m")),
                "jeonse_rate_pct": num(c.get("jr")),
                "jeonse_count_3m": num(c.get("jrn")),
            },
            "maintenance": {
                "common_maint_fee_84m2_krw": num(c.get("c84")),
                "common_maint_fee_m2_krw": num((d.get("cost") or {}).get("maint_fee_m2")),
                "reserve_fund_m2_krw": num((d.get("cost") or {}).get("reserve_m2")),
                "reserve_fund_per_household_krw": num((d.get("cost") or {}).get("reserve_per_hh")),
            },
            "parking": {
                "parking_per_household": num(c.get("pp")),
                "parking_total_spaces": num((d.get("kapt") or {}).get("park_total")),
            },
            "school": {
                "assigned_elem": sc_detail.get("assigned_elem"),
                "assigned_elem_dist_m": num(c.get("ae")),
                "assigned_elem_per_class": num(c.get("epc")),
                "assigned_elem_students_per_teacher": num(c.get("psu")),
                "elem_cross_bigroad": c.get("xbr"),
                "assigned_elem_care_rooms": num(c.get("care")),
                "elem_violence_prevent_min": num(c.get("vp")),
                "mid_special_private_rate": num(c.get("msr")),
                "general_high_univ4y_rate": num(c.get("u4")),
                "high_univ4y_rate": num(c.get("hu4")),
                "mid_students_per_teacher": num(c.get("mtps")),
                "high_per_class": num(c.get("hpc")),
                "high_students_per_teacher": num(c.get("htps")),
                "nearest_elem": sc_detail.get("nearest_elem"),
                "elem_dist_m": num(c.get("elem") if c.get("elem") is not None else sc_detail.get("elem_dist_m")),
                "nearest_mid": sc_detail.get("nearest_mid"),
                "mid_dist_m": num(c.get("mid") if c.get("mid") is not None else sc_detail.get("mid_dist_m")),
                "nearest_high": sc_detail.get("nearest_high"),
                "high_dist_m": num(c.get("high") if c.get("high") is not None else sc_detail.get("high_dist_m")),
            },
            "academy": {
                "academy_1km": num(c.get("acad")),
                "academy_3km": num(c.get("acad3")),
                "academy_course_3km": num(c.get("ac3")),
                "academy_arts_3km": num(c.get("aa3")),
                "academy_3km_pct_sido": num(c.get("apct3")),
            },
            "childcare": {
                "daycare_1km": num(c.get("dc")),
                "kinder_1km": num(c.get("kc")),
                "kinder_nearest_m": num(c.get("kdn")),
            },
            "transit": {
                "station_name": c.get("sn") or (d.get("transit") or {}).get("station"),
                "station_dist_m": num(c.get("station")),
                "station_walk_min": num(c.get("walk")),
                "lines_1_5km_cnt": num(c.get("lines")),
                "stations_1_5km_cnt": num(c.get("stn")),
            },
            "life": {
                "park_dist_m": num(c.get("park")),
                "mart_convenience_500m": num(c.get("mart")),
                "pediatric_clinic_1km": None if c.get("_hira_partial") else num(c.get("ped") if c.get("ped") is not None else (d.get("life") or {}).get("ped_cnt_1km")),
                "library_dist_m": num(c.get("lib")),
                "library_1km": num((d.get("life") or {}).get("lib_cnt_1km")),
                "pharmacy_1km": None if c.get("_hira_partial") else num(c.get("pharm") if c.get("pharm") is not None else (d.get("life") or {}).get("pharm_cnt_1km")),
            },
            "study": {
                "study_cafe_1km": num((d.get("study") or {}).get("study_cafe_1km")),
                "study_cafe_3km": num(c.get("st3")),
            },
            "scores": {
                **axis_map,
                "balance": balance_score(axis_scores),
                "profile": prof_scores,
            },
        }
        summary_items.append(summary)

    # ---- build detail payloads (self-contained; only final normalized fields are exposed) ----
    detail_items = {}
    for cid, d in details.items():
        region_doc_region = None
        # region id can be derived from the site id prefix mapping stored in index
        detail_items[cid] = d

    # verify summary/detail parity
    missing_details = [s["id"] for s in summary_items if s["id"] not in details]
    print("summary items:", len(summary_items), " missing detail:", len(missing_details))
    assert not missing_details, missing_details[:10]

    # ---- validation counts against site v2.2 figures ----
    def b84_budget_ok(c, budget):
        rtp = num(c.get("rtp"))
        if not rtp or rtp <= 0:
            return None
        v = rtp * 84 / PYEONG_M2 / 10000.0
        return v <= budget + 1e-9

    chk_total_5ax = sum(1 for s in summary_items if not s["coord_approx"] and s["scores"]["balance"] is not None)
    chk_seoul10 = sum(1 for s in summary_items if not s["coord_approx"] and s["sido"] == "서울특별시" and s["scores"]["balance"] is not None and (s["price"]["price_84m2_eok"] is not None and s["price"]["price_84m2_eok"] <= 10 + 1e-9))
    chk_gg7 = sum(1 for s in summary_items if not s["coord_approx"] and s["sido"] == "경기도" and s["scores"]["balance"] is not None and (s["price"]["price_84m2_eok"] is not None and s["price"]["price_84m2_eok"] <= 7 + 1e-9))
    chk_ic5 = sum(1 for s in summary_items if not s["coord_approx"] and s["sido"] == "인천광역시" and s["scores"]["balance"] is not None and (s["price"]["price_84m2_eok"] is not None and s["price"]["price_84m2_eok"] <= 5 + 1e-9))
    chk_bp5 = sum(1 for s in summary_items if not s["coord_approx"] and s["region_id"] == "bp" and s["scores"]["balance"] is not None and (s["price"]["price_84m2_eok"] is not None and s["price"]["price_84m2_eok"] <= 5 + 1e-9))
    chk_seoul_all = sum(1 for s in summary_items if not s["coord_approx"] and s["sido"] == "서울특별시" and s["scores"]["balance"] is not None)
    print("SCORE CHECK (previous v1.8.0: total5ax=9299, seoul10=571, gg7=2397, ic5=586, bp5=107, seoulAll=3065; site v2.2: total5ax=11666, seoul10=583, gg7=2542, ic5=584, bp5=106, seoulAll=3347)")
    print("            ", dict(total5ax=chk_total_5ax, seoul10=chk_seoul10, gg7=chk_gg7, ic5=chk_ic5, bp5=chk_bp5, seoul_all=chk_seoul_all))

    # ---- coverage stats ----
    def cov(fn):
        return sum(1 for s in summary_items if fn(s) is not None)

    coverage = {
        "complexes_total": len(summary_items),
        "sale_median_3m": cov(lambda s: s["price"]["sale_median_3m_eok"]),
        "price_84m2_eok": cov(lambda s: s["price"]["price_84m2_eok"]),
        "common_maint_fee_84m2_krw": cov(lambda s: s["maintenance"]["common_maint_fee_84m2_krw"]),
        "reserve_fund_m2_krw": cov(lambda s: s["maintenance"]["reserve_fund_m2_krw"]),
        "parking_per_household": cov(lambda s: s["parking"]["parking_per_household"]),
        "assigned_elem": cov(lambda s: s["school"]["assigned_elem"]),
        "score_balance": cov(lambda s: s["scores"]["balance"]),
        "profile_infant": cov(lambda s: s["scores"]["profile"]["infant"]),
        "profile_elem": cov(lambda s: s["scores"]["profile"]["elem"]),
        "profile_mid": cov(lambda s: s["scores"]["profile"]["mid"]),
        "profile_high": cov(lambda s: s["scores"]["profile"]["high"]),
        "coord_approx": sum(1 for s in summary_items if s["coord_approx"]),
    }
    print("coverage:", coverage)

    # ---- write output ----
    os.makedirs(OUT_DIR, exist_ok=True)
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    dataset_version = metrics_schema.get("version") or "1.9.4"
    data_as_of = metrics_schema.get("updated_at") or "2026-12-23"
    n_total = len(summary_items)
    meta = {
        "product": "kr-apt-school-mcp",
        "dataset_version": dataset_version,
        "schema_version": "1.0.0",
        "built_at": built_at,
        "data_as_of": data_as_of,
        "price_window": "2026-10 ~ 2026-12 (3-month median resale price; lease: new contracts after 2026-09)",
        "coverage": coverage,
        "regions_count": len(regions),
        "metrics_schema_version": metrics_schema.get("version"),
        "metrics_schema_updated_at": metrics_schema.get("updated_at"),
        "disclaimer": (
            "Reference index derived from public Korean data (MOLIT real transactions, K-apt, schoolinfo, education offices, HIRA, MOIS, "
            f"and OpenStreetMap ODbL 1.0). Percentile scores are relative positions among the {n_total:,} monitored complexes and are NOT "
            "evaluations, rankings, or guarantees of any apartment, school, or neighborhood. No personal data is included. Values are "
            "not appraisals; verify with the original sources before any financial or housing decision."
        ),
        "attribution_required": [
            "국토교통부 실거래가 공개시스템 (MOLIT Real Transaction Public System)",
            "K-apt 공동주택관리정보시스템 / 국토교통부 공용관리비 정보",
            "한국부동산원 청약홈 APT 분양정보",
            "학교알리미 공개용 데이터 (KERIS) · 교육부",
            "한국교육시설안전원 초등학교 통학구역·학교 위치",
            "인천광역시교육청 · 경기도교육청 · 서울특별시교육청",
            "소상공인시장진흥공단 상가(상권)정보",
            "건강보험심사평가원 전국 병의원 및 약국 현황",
            "전국어린이집표준데이터",
            "유치원알리미 정보공시지표",
            "행정안전부 주민등록인구통계",
            "© OpenStreetMap contributors (ODbL 1.0)",
        ],
        "data_quality_notes": {
            "incheon_hira_amenities": "Pediatric-clinic and pharmacy indicators (pediatric_clinic_dist_m, pediatric_clinic_1km, pharmacy_1km) are null for Incheon complexes in this snapshot because source HIRA coverage for Incheon is incomplete; they are excluded from percentile distributions and from the life/infant scores for Incheon (remaining weights renormalized).",
            "coord_approx": f"{coverage['coord_approx']} complexes have district-level approximate coordinates (coord_approx=true) and are excluded from recommend_by_budget.",
            "coverage_tiers": f"Snapshot covers {n_total:,} complexes in {len(regions)} city/district regions: Seoul 25, Gyeonggi 47, Incheon 10 (metro, data as of 2026-12-18), Busan 4 (Haeundae/Dongnae/Suyeong/Yeonje), Daegu 2 (Suseong/Dalseo), Daejeon 2 (Seo/Yuseong) (data as of 2026-12-22 for Haeundae/Suseong/Seo, 2026-12-23 for the other 8 districts), Gwangju Nam-gu, Ulsan Nam-gu and Sejong (2026-12-23). Ulsan Nam-gu and Sejong have no urban railway, so transit-axis indicators are null there.",
            "general_high_gender": "school.general_high_gender (boys/girls/co-ed) is derived from the schoolinfo school list for the nearest general high school; omitted where the school name is ambiguous across regions.",
        },
        "licenses": {
            "osm_derived_fields": "ODbL 1.0 — © OpenStreetMap contributors (https://www.openstreetmap.org/copyright) · ODbL 1.0 offer: https://cranbeldor.github.io/kr-apt-school-mcp/odbl/osm_derived_fields.json.gz",
            "public_data": "공공누리/공공데이터포털 조건 — 출처표시 (see data/sources.json)",
            "code": "MIT",
        },
        "score_definition": {
            "percentile": f"Percentile 0..100 among all {n_total:,} complexes that have the indicator (higher = relatively larger/closer in the direction noted; (inv) = lower value is better).",
            "axes": {
                "school": "0.35×elem_dist_m(inv) + 0.25×mid_dist_m(inv) + 0.15×high_dist_m(inv) + 0.25×academy_3km",
                "care": "0.45×daycare_1km + 0.35×kinder_1km + 0.20×kinder_nearest_m(inv)",
                "transit": "0.50×station_walk_min(inv) + 0.25×lines_1_5km_cnt + 0.25×stations_1_5km_cnt",
                "life": "0.30×park_dist_m(inv) + 0.20×mart_convenience_500m + 0.20×pediatric_clinic_1km + 0.15×library_dist_m(inv) + 0.15×pharmacy_1km",
                "housing": "0.50×households + 0.30×built_year + 0.20×parking_per_household",
            },
            "coverage_rule": "An axis is null when less than 50% of its weight has data; an age profile is null when less than 60% of its weight has data.",
            "balance": "round(0.6 × harmonic mean(5 axis scores) + 0.4 × arithmetic mean(5 axis scores))",
            "profile": "Weighted average of indicator percentiles for the selected age profile (missing indicators drop out and the remaining weights are renormalized).",
            "profiles": {
                k: ({"weights": {PROFILE_FIELD_NAMES.get(f, f): w for f, w in v["w"].items()}, "inverted": sorted(PROFILE_FIELD_NAMES.get(f, f) for f in v["inv"])} if v["w"] else "5-axis balance")
                for k, v in PROFILES.items()
            },
        },
        "field_dictionary": FIELD_DICTIONARY,
        "enum_dictionary": ENUM_DICTIONARY,
        "refresh_policy": f"Versioned static snapshot. This release is dataset v{dataset_version} with data_as_of {data_as_of}. Refresh cadence is not an SLA; check /health and /v1/meta data_as_of/dataset_version for the current snapshot.",
        "no_bulk_extraction_note": "The API is for interactive/agent queries. Systematic bulk extraction or redistribution of the non-OSM parts of the dataset requires a separate written license. OpenStreetMap-derived data is available under the ODbL 1.0 share-alike terms (see ATTRIBUTION.md and /v1/sources), and this note does not restrict rights granted by the ODbL.",
    }

    idx_out = {"meta": {"data_as_of": meta["data_as_of"], "dataset_version": meta["dataset_version"]},
               "regions": regions, "count": len(summary_items), "items": summary_items}
    idx_path = os.path.join(OUT_DIR, "index.json.gz")
    with gzip.open(idx_path, "wt", encoding="utf-8", compresslevel=6) as f:
        json.dump(idx_out, f, ensure_ascii=False, separators=(",", ":"))
    det_out = {"meta": {"data_as_of": meta["data_as_of"], "dataset_version": meta["dataset_version"]}, "items": detail_items}
    det_path = os.path.join(OUT_DIR, "details.json.gz")
    with gzip.open(det_path, "wt", encoding="utf-8", compresslevel=6) as f:
        json.dump(det_out, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(OUT_DIR, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT_DIR, "sources.json"), "w", encoding="utf-8") as f:
        json.dump({"sources": SOURCE_REGISTRY, "generated_at": built_at}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT_DIR, "regions.json"), "w", encoding="utf-8") as f:
        json.dump(regions, f, ensure_ascii=False, separators=(",", ":"))

    print("wrote", idx_path, os.path.getsize(idx_path), "bytes")
    print("wrote", det_path, os.path.getsize(det_path), "bytes")
    print("built", built_at)


if __name__ == "__main__":
    main()
