# Attribution & Data Licenses — kr-apt-school-mcp

The data snapshot (`data/`, API responses, dataset version 1.9.4, as of 2026-12-23) is derived from the
following public sources. Attribution must be preserved in any public display, API documentation, or
redistribution. The full machine-readable registry is `data/sources.json` and `GET /v1/sources`.

| Source | Provider | Used for | License / condition (as documented by source portal) | As of |
|---|---|---|---|---|
| 국토교통부 실거래가 공개시스템 (MOLIT Real Transaction Public System) | 국토교통부 | Resale / jeonse / monthly / presale transactions | Public data portal data — attribution (출처표시); verify per-dataset terms before commercial redistribution | 2026-12-23 |
| K-apt 공동주택관리정보시스템 · 국토교통부 공용관리비 정보 | 국토교통부 · 한국부동산원 | Complex basics, common maintenance fee, reserve fund, parking, elevators | Public data portal data — attribution; verify terms | 2026-12 |
| 한국부동산원 청약홈 APT 분양정보 | 한국부동산원 | Move-in month, upcoming complexes, supply households | Public data portal data — attribution | 2026-12 |
| 학교알리미 공개용 데이터 · 졸업생의 진로 현황 | 한국교육학술정보원(KERIS) · 교육부 | Class size, teacher ratio, advancement rates, care rooms, violence-prevention hours | 공공누리 제1유형 (출처표시) — commercial use allowed | 2026-04-01 |
| 한국교육시설안전원 초등학교 통학구역·학교-학구도 연계정보·초중등학교 위치 | 한국교육시설안전원 | Assigned elementary school, school locations/distances (`elem_dist_m`, `mid_dist_m`, `high_dist_m`, `*_cnt`) | 이용허락범위 제한 없음 (as guided on data.go.kr) | 2026-10-01 |
| 인천광역시교육청 · 경기도교육청 · 서울특별시교육청 school/kindergarten data | 각 교육청 | School statistics, school type, kindergarten enrolment | 공공누리 제1유형 (출처표시) or similar portal terms — attribution | 2026-04-01 |
| 소상공인시장진흥공단 상가(상권)정보 + 인천·경기·서울 교육청 학원 명부 | 소상공인시장진흥공단 · 교육청 | Academy counts (500 m / 1 km / 3 km), tuition, study cafes | 상권정보: 이용허락 제한 없음 (as guided on data.go.kr); education office rosters: respective portal terms — attribution | 2026-09-30 |
| 건강보험심사평가원 전국 병의원 및 약국 현황 | 건강보험심사평가원 | Hospital / pediatric clinic / pharmacy proximity & counts (`pediatric_clinic_1km`, `pharmacy_1km`, `hospital_dist_m`) | 공공저작물 출처표시 (공공누리 제1유형) | 2026-09-30 |
| 전국어린이집표준데이터 | 교육부 · 한국사회보장정보원 | Daycare counts, capacity, type | 공공누리 제1유형 (출처표시) | 2026-09 |
| 유치원알리미 정보공시지표 (원비현황) | 교육부 · KERIS | Kindergarten counts, enrolment, regional average fees | 공공누리 제1유형 (출처표시) | 2026-10-01 |
| 행정안전부 주민등록인구통계 | 행정안전부 | Administrative-dong population and age structure | 공공누리 제1유형 (출처표시) | 2026-11 |
| **OpenStreetMap contributors** | © OpenStreetMap contributors | Subway stations/lines/walk estimates, park / library / big-mart distances, library and mart/convenience-store counts, road-crossing estimate, some district-approximate coordinates, and the OSM components of the `transit` and `life` scores | **ODbL 1.0** — https://www.openstreetmap.org/copyright | 2026-12 |

## ODbL 1.0 notice for OpenStreetMap-derived fields

The following output fields are derived from OpenStreetMap data and are subject to the Open Database
License (ODbL) 1.0: `station`, `station_lines`, `station_dist_m`, `station_walk_min`,
`stations_1_5km`, `stations_1_5km_cnt`, `lines_1_5km`, `lines_1_5km_cnt`, `park_dist_m`,
`mart_convenience_500m`, `library_dist_m`, `library_1km`, `bigmart_dist_m`, `elem_cross_bigroad`,
the `transit` and `life` percentile scores (in part), the combined `balance` and `profile.*` scores
(which incorporate the OSM components), and coordinates flagged `coord_approx: true` (some of which come
from OSM Nominatim district centres). The attribution
"© OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)" is included in every
API response's `meta.licenses.osm_derived_fields` and must remain visible in any public product that uses
these fields. School distances (`elem_dist_m`, `mid_dist_m`, `high_dist_m`), academies, pediatric clinics,
and pharmacies are NOT OpenStreetMap-derived (school-location public data, commercial district/education
office data, and HIRA data respectively).

**ODbL 1.0 public offer.** The OpenStreetMap-derived portion of this dataset is published for download,
under ODbL 1.0, at
<https://cranbeldor.github.io/kr-apt-school-mcp/odbl/osm_derived_fields.json.gz>
(notice and field list: <https://cranbeldor.github.io/kr-apt-school-mcp/odbl/README.md>; mirror:
<https://raw.githubusercontent.com/cranbeldor/Cranbeldor.github.io/main/kr-apt-school-mcp/odbl/osm_derived_fields.json.gz>).
The same URL is returned in `/v1/sources` (`odbl_offer_url`) and `data/sources.json`.

**Share-Alike (ODbL §§4.4 / 4.6).** ODbL 1.0 is not attribution-only. If you publicly use (including via a
paid API) a derivative database built from the OSM-derived fields above, you must also offer that
derivative database — or the OSM-derived portion and the method to obtain it — under ODbL 1.0 and keep it
accessible. A "no bulk extraction or redistribution" term cannot be applied to OSM-derived data
(ODbL §4.7). An operator who does not want to comply with Share-Alike should replace the OSM-derived
fields with Korean public data (railway stations, urban parks, libraries, commercial district data,
road network) and rebuild the snapshot before monetizing; the scoring formulas are documented so the
transit/life components can be recomputed.

## Known data-quality limitation (Incheon HIRA amenities)

In this snapshot (2026-12-23), source HIRA coverage of pediatric clinics and pharmacies for Incheon
complexes is incomplete (0-count share: pharmacies 41%, pediatric clinics 76%, vs ~0.1% in Seoul; median
distance to a pediatric clinic 2,157 m vs 194–265 m in Seoul/Gyeonggi). `pediatric_clinic_dist_m`,
`pediatric_clinic_1km`, and `pharmacy_1km` are therefore returned as **null** for Incheon complexes and are
excluded from percentile distributions and from Incheon's `life` / `infant` scores (remaining weights
renormalized). `hospital_dist_m` looks consistent and is kept.

## Privacy

No personal data is included: no names, phone numbers, emails, or individual transaction identities.
Only aggregate public statistics and public housing complex data are present.

## Disclaimer

Scores are relative percentile reference indices among the 12,498 monitored complexes and are not
evaluations, rankings, recommendations, or appraisals. Prices are reported transactions only (no asking
prices). The `price_84m2_eok` value is a pyeong-based conversion (exclusive-area median per 3.3 m2 × 84 ÷
3.3058 ÷ 10,000), not an actual 84 m2 transaction. Common maintenance fee 84 m2 uses billed area.

Before charging money for this API, the operator should confirm each source's current redistribution
terms on its official portal (data.go.kr / provider sites). This file is an attribution record, not
legal advice.
