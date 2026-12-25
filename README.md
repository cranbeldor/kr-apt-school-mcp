# kr-apt-school-mcp

[![kr-apt-school-mcp MCP server – quality and maintenance score on Glama](https://glama.ai/mcp/servers/cranbeldor/kr-apt-school-mcp/badges/card.svg)](https://glama.ai/mcp/servers/cranbeldor/kr-apt-school-mcp)
[![Official MCP Registry – active](https://img.shields.io/badge/MCP%20Registry-active%20%C2%B7%20io.github.cranbeldor%2Fkr--apt--school--mcp-2f855a)](https://registry.modelcontextprotocol.io/v0/servers?search=kr-apt-school-mcp)
[![Live MCP endpoint](https://img.shields.io/badge/MCP-kr--apt--school--mcp.onrender.com%2Fmcp-0b7285)](https://kr-apt-school-mcp.onrender.com/healthz)
[![GitLab mirror](https://img.shields.io/badge/GitLab-mirror-FC6D26)](https://gitlab.com/cranbeldor1/kr-apt-school-mcp)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Korean apartment · resale price · maintenance fee · school data — MCP server and REST API for Seoul, Gyeonggi, Incheon, Busan, Daegu, Daejeon, Gwangju, Ulsan, and Sejong.**

A self-contained, zero-dependency Python package (standard library only) that serves a normalized 2026-12-23 snapshot of **12,498 apartment complexes across 93 city/district regions** in South Korea (Seoul Capital Area + Busan, Daegu, Daejeon, Gwangju, Ulsan, Sejong). The companion **학군** site (<https://hakgun.pages.dev>, v2.2) covers **12,498 complexes across 93 regions** (capital area 10,563 + 11 local districts 1,935: Busan 4 · Daegu 2 · Daejeon 2 · Gwangju Nam-gu · Ulsan Nam-gu · Sejong) and this package bundles the matching 12,498-complex snapshot described below. It exposes three data tools plus a region helper over **MCP (stdio, Streamable HTTP — MCP 2026-07-28 stateless modern protocol + legacy dual-era, legacy HTTP+SSE)**, **REST (RapidAPI-ready OpenAPI 3.0.3)**, **CLI**, and as an **Apify Actor / Server Actor**.

> Built for AI agents (Claude, ChatGPT, Gemini, Cursor, n8n) and developers who need structured, English-keyed Korean housing data without parsing MOLIT, K-apt, schoolinfo, and education-office files or managing public-data API keys.

> **Live, free and read-only:** `POST https://kr-apt-school-mcp.onrender.com/mcp` · `GET https://kr-apt-school-mcp.onrender.com/healthz` · source: <https://github.com/cranbeldor/kr-apt-school-mcp> · ODbL 1.0 offer: <https://cranbeldor.github.io/kr-apt-school-mcp/odbl/osm_derived_fields.json.gz>
> The live instance runs on Render's free tier (0.1 CPU · 512 MB RAM · spins down after inactivity, so the first request after a sleep may take a while to wake). No API key, no payment, no write operations.

> **Free Korean housing & finance tools from the same maintainer:** [학군 — 아파트·학군 비교 (hakgun.pages.dev)](https://hakgun.pages.dev) · [관리비미터 — 아파트 관리비 비교 (apt-fee-meter.pages.dev)](https://apt-fee-meter.pages.dev) · [계산해봄 — 2026 세금·생활 계산기 (cranbeldor.github.io)](https://cranbeldor.github.io/) · [리틀리 — 디지털 템플릿·가이드 (litt.ly/cranbeldor)](https://litt.ly/cranbeldor)

---

## Highlights

- **100% local normalized snapshot** — no upstream API calls, no API keys from public portals, no external rate limits.
- **Fast** — in-process warm queries complete in **~1 ms** (p95 ≈ 1–2 ms, excluding network/proxy RTT; target server latency < 50 ms). Cold start: ~0.4 s index load; full detail file (~5.3 MB gzip) loads lazily on the first `get_complex_metrics` call (~0.8–0.9 s).
- **No personal data** — only public housing/school statistics; no names, phone numbers, or emails.
- **Transparent scoring** — every score is a documented percentile (0–100) among the 12,498 complexes with explicit weights and missing-data rules. No black-box "school rating".
- **Attribution built in** — every response carries dataset date, attribution list, licenses, and disclaimer; OSM-derived fields are documented as ODbL 1.0.
- **100% read-only** — no write endpoints, no user-controlled file paths, no upstream network calls; all four MCP tools declare `readOnlyHint: true`. Hardened HTTP layer: strict JSON/schema validation (unknown arguments rejected, no type coercion, no NaN/Infinity, 64 KB body cap), sanitized error messages (no stack traces), per-IP rate limit (default 120 req/min), 15 s read timeout, 64-connection cap, Origin/DNS-rebinding check on MCP endpoints.
- **Three transports, one core** — MCP stdio, MCP Streamable HTTP (`POST /mcp`), MCP HTTP+SSE (`/sse` + `/messages`), REST `/v1/*`, CLI — all share the same query engine.
- **2026 MCP standard** — `POST /mcp` serves the **MCP 2026-07-28 stateless** protocol (`server/discover`, per-request `_meta`, `MCP-Protocol-Version` / `Mcp-Method` / `Mcp-Name` headers, `resultType: "complete"`) and remains dual-era compatible with initialize-based clients (`2025-11-25`, `2025-06-18`, `2025-03-26`, `2024-11-05`).
- **Registry-ready** — `server.json` (official MCP Registry), `glama.json`, `smithery.yaml` and `.actor/pay_per_event.json` are included; validate with `python scripts/preflight_registry.py`. (This is the free, non-monetized release: no paid plan or x402 template is shipped.)
- **Companion pSEO deep links (학군 ↔ MCP)** — every complex card / metrics object carries exact deep links into the companion **학군** pSEO pages (`url` = `https://hakgun.pages.dev/apt/{complex_id}/`, `region_url`, `dong_url`) and **관리비미터** (`fee_meter_url` = `https://apt-fee-meter.pages.dev/complex/{kapt_code}/`, 12,155 covered complexes); every response carries a top-level `links` CTA object (recommendation wizard `https://hakgun.pages.dev/#recommendHero`, 관리비미터, 리틀리 `https://litt.ly/cranbeldor`). See [Companion pSEO deep links](#companion-pseo-deep-links-학군--mcp).

---

## Tools (MCP) and REST endpoints

| MCP tool | REST endpoint | Purpose |
|---|---|---|
| `search_complex` | `GET/POST /v1/search_complex` | Search by Korean name, province/district, budget (84㎡-converted 억원), maintenance fee, households, completion year, subway walk, scores. Returns compact cards (limit 1–25, pagination). |
| `get_complex_metrics` | `GET /v1/complex/{id}` · `GET/POST /v1/get_complex_metrics` | Full metrics for one complex by id, K-apt code, or exact name: resale/jeonse/monthly/presale transactions, maintenance fee & reserve fund, parking, school indicators, academies, childcare, transit, living amenities, population, scores. |
| `recommend_by_budget` | `GET/POST /v1/recommend_by_budget` | Sort complexes within a budget and region by an age profile (`infant` / `elem` / `mid` / `high` / `plan`) and optional `school_weight` (0–1) or custom axis `weights`. Returns `order`, `score_breakdown`, and exclusion counts. A reference sorting tool, not a quality ranking. |
| `list_regions` | `GET /v1/regions` | List the 93 covered regions (region id, Korean label, province, complex count, exact 학군 region `url`, `dong_count`). |

Auxiliary endpoints: `GET /health` and `GET /healthz` (status + charging stats), `GET /v1/meta` (coverage, score definitions, field dictionary, enum dictionary, sources), `GET /v1/sources`, `GET /openapi.yaml`, `GET /llms.txt`, and `POST /mcp` (MCP Streamable HTTP, read-only).

### Snapshot at a glance (dataset v1.9.4, as of 2026-12-23)

| Item | Value |
|---|---|
| Complexes / regions | **12,498** / **93** (Seoul 25 · Gyeonggi 47 · Incheon 10 · Busan 4 · Daegu 2 · Daejeon 2 · Gwangju 1 · Ulsan 1 · Sejong 1) |
| Companion 학군 site (2026-12-25, v2.2) | **12,498 complexes** / **93 regions** · 1,129 dong · 13,721 pSEO pages (수도권 10,563 + 지방 11개 구 1,935: 부산 4·대구 2·대전 2·광주 남구·울산 남구·세종) |
| 3-month resale price (2026-10~12) | 7,389 complexes |
| K-apt common maintenance fee 84㎡ | 11,060 complexes |
| Reserve fund per ㎡ / parking per household | 10,354 / 11,397 complexes |
| Assigned elementary school | 12,191 complexes |
| Approximate (district-level) coordinates | 228 complexes (flagged `coord_approx: true`; excluded from `recommend_by_budget`) |
| 5-axis balance score available | 11,853 complexes (11,666 after coordinate-approx exclusion) |

**Refresh cadence**: this release is a versioned static snapshot (`dataset_version` 1.9.4, `data_as_of` 2026-12-23). Refresh cadence is not an SLA; clients should check `GET /health` or `GET /v1/meta` for the current `dataset_version` / `data_as_of`.

### Companion pSEO deep links (학군 ↔ MCP)

The MCP responses are wired bidirectionally with the companion **학군** pSEO site (`https://hakgun.pages.dev`). As of 2026-12-25 (v2.2) the live site covers **12,498 complexes · 93 regions · 1,129 dong** (수도권 10,563 + 지방 11개 구 1,935: 부산 4·대구 2·대전 2·광주 남구·울산 남구·세종; 13,721 static pages). The link map bundled here was built 2026-12-25 for the 12,498-complex snapshot (13,721 pages: 12,498 complex + 93 region + 1,129 dong + 1 directory), and **관리비미터** (`https://apt-fee-meter.pages.dev`, 12,155 complex pages). All companion sites are free (0 KRW). The link map is built from the confirmed URL map by `scripts/build_pseo_links.py` into `data/pseo_links.json.gz` and cross-checked 1:1 against the dataset.

| Field | Where | Value |
|---|---|---|
| `url` | every complex card (`search_complex`, `recommend_by_budget`) and `get_complex_metrics.complex` | `https://hakgun.pages.dev/apt/{complex_id}/` (e.g. `https://hakgun.pages.dev/apt/bp-101/`) |
| `region_url` | same objects, plus `query.region_url` when a region filter is given | `https://hakgun.pages.dev/region/{region_slug}/` (e.g. `https://hakgun.pages.dev/region/incheon-bupyeong-gu/`) |
| `dong_url` | same objects (omitted for the 205 presale/public-sale complexes without a dong) | `https://hakgun.pages.dev/region/{region_slug}/{dong_slug}/` |
| `fee_meter_url` | same objects (12,155 covered complexes) | `https://apt-fee-meter.pages.dev/complex/{kapt_code}/` (e.g. `https://apt-fee-meter.pages.dev/complex/A10023810/`) |
| `links` | top level of every response (and MCP error payloads) | `{"hakgun": "https://hakgun.pages.dev/", "wizard": "https://hakgun.pages.dev/#recommendHero", "directory": "https://hakgun.pages.dev/region/", "fee_meter": "https://apt-fee-meter.pages.dev/", "littly": "https://litt.ly/cranbeldor"}` |
| `url`, `dong_count` | each `list_regions` row | exact 학군 region page + number of dong pages under it |
| `pseo_links` | `/v1/meta` and the `kr-apt://meta` MCP resource | counts, URL patterns and CTA links |

Example (`GET /v1/search_complex?q=중흥&limit=1`, excerpt):

```json
{
  "results": [{
    "id": "gA42084906", "name": "중흥마을(주공)",
    "url": "https://hakgun.pages.dev/apt/gA42084906/",
    "region_url": "https://hakgun.pages.dev/region/gyeonggi-bucheon-si-wonmi-gu/",
    "dong_url": "https://hakgun.pages.dev/region/gyeonggi-bucheon-si-wonmi-gu/jung-dong/"
  }],
  "links": {
    "hakgun": "https://hakgun.pages.dev/",
    "wizard": "https://hakgun.pages.dev/#recommendHero",
    "directory": "https://hakgun.pages.dev/region/",
    "fee_meter": "https://apt-fee-meter.pages.dev/",
    "littly": "https://litt.ly/cranbeldor"
  }
}
```

The 학군 pSEO pages in turn link back to 관리비미터 complex pages and 리틀리, closing the loop web (pSEO) ↔ MCP.

---

## Quick start

Requirements: **Python 3.10+** (no `pip install` needed).

```bash
git clone <repo-url> kr-apt-school-mcp && cd kr-apt-school-mcp

# 1) REST + MCP server (REST on :8787, MCP at POST /mcp, legacy SSE at GET /sse)
python -m kr_apt_mcp serve --host 0.0.0.0 --port 8787

# 2) MCP stdio server (for Claude Desktop / Cursor / any MCP client)
python -m kr_apt_mcp mcp

# 3) CLI
python -m kr_apt_mcp search --q 중흥 --limit 3
python -m kr_apt_mcp metrics --id bp-101
python -m kr_apt_mcp recommend --budget 5 --sido 인천광역시 --profile elem --school-weight 0.5 --limit 5
python -m kr_apt_mcp regions --sido 경기도

# 4) Apify Actor local mode (input JSON → output JSON)
python main.py --args '{"tool":"recommend_by_budget","budget_eok":5,"sido":"인천광역시","age_profile":"elem","school_weight":0.5,"limit":3}'

# 5) Integration tests (185 checks: library, CLI, MCP stdio, HTTP, SSE, auth, quota, 2026-07-28 modern MCP, security guards, Actor, OpenAPI, pSEO deep links, registry preflight)
python scripts/test_api.py

# 6) Registry / marketplace package validation (publishing gate: add --strict after setting the real URL)
python scripts/preflight_registry.py
```

### MCP client configuration (stdio)

```json
{
  "mcpServers": {
    "kr-apt-school": {
      "command": "python",
      "args": ["-m", "kr_apt_mcp", "mcp"],
      "cwd": "/path/to/kr-apt-school-mcp"
    }
  }
}
```

### MCP Streamable HTTP

**Modern client — MCP 2026-07-28 stateless protocol** (every request is self-contained; no `initialize` handshake, no session id):

```bash
# 1) discover supported versions / capabilities
curl -s http://localhost:8787/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -H 'MCP-Protocol-Version: 2026-07-28' \
  -H 'Mcp-Method: server/discover' \
  -d '{"jsonrpc":"2.0","id":1,"method":"server/discover","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientInfo":{"name":"my-agent","version":"1.0"},"io.modelcontextprotocol/clientCapabilities":{}}}}'

# 2) call a tool (Mcp-Name is required for tools/call / resources/read)
curl -s http://localhost:8787/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json' \
  -H 'MCP-Protocol-Version: 2026-07-28' \
  -H 'Mcp-Method: tools/call' \
  -H 'Mcp-Name: search_complex' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"search_complex","arguments":{"q":"중흥","limit":2},"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}}}'
```

Modern semantics: results carry `resultType: "complete"` and `_meta["io.modelcontextprotocol/serverInfo"]`; cacheable results (`server/discover`, `tools/list`, `resources/list`, `resources/read`, `prompts/list`) carry `ttlMs`/`cacheScope`. Header validation failures return HTTP 400 with JSON-RPC `-32020` (`HeaderMismatch`); an unsupported version returns HTTP 400 with `-32022` (`UnsupportedProtocolVersion`, `data.supported`); an unknown modern method returns HTTP 404 with `-32601`. `Mcp-Name` may use the `=?base64?...?=` sentinel for non-ASCII values. Notifications return `202 Accepted` with no body; no `Mcp-Session-Id` header is ever issued. `GET /mcp` returns `405` (the 2026-07-28 spec removed the GET stream); `DELETE /mcp` returns `204` as a dual-era no-op for legacy clients.

**Legacy dual-era clients** (2025-11-25 / 2025-06-18 / 2025-03-26 / 2024-11-05) use the same endpoint without the modern headers:

```bash
curl -s http://localhost:8787/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"recommend_by_budget","arguments":{"sido":"인천광역시","budget_eok":5,"age_profile":"elem","school_weight":0.5,"limit":3}}}'
```

Send `Accept: application/json, text/event-stream` to receive the same result as a single SSE `event: message`. Requests carrying an `Origin` header that does not match the server host (or loopback / `KR_APT_MCP_ALLOWED_ORIGINS`) are rejected with `403` to prevent browser-based DNS-rebinding attacks. For legacy HTTP+SSE clients, `GET /sse` returns `event: endpoint` with `/messages?sessionId=…`; POST JSON-RPC there and read `event: message` from the SSE stream.

Each tool also declares an `outputSchema` matching its `structuredContent`. Resources `kr-apt://meta` and `kr-apt://sources` are available via `resources/list` / `resources/read`. Legacy `initialize` negotiates `2025-11-25`, `2025-06-18`, `2025-03-26`, or `2024-11-05` (default `2025-06-18`).

### Security model and operational guards (100% read-only)

- **Read-only by construction** — only the four read tools exist; there is no mutating endpoint, no write API, no file path taken from input, and no upstream fetch. `POST /v1/*` and `POST /mcp` require `Content-Type: application/json` (HTTP 415 otherwise) and reject `Transfer-Encoding` framing.
- **Strict input validation** — MCP tool arguments are validated against the declared schema before any lookup: unknown properties are rejected, types are exact (`"5"` is not a number, `true` is not a number, integer fields reject `5.0`), strings are capped (`q` ≤ 100 chars, `id` ≤ 40, `kapt_code` ≤ 20, `name` ≤ 100, `sido` ≤ 20, `region` ≤ 50, `sort` ≤ 30, `age_profile` ≤ 20) and may not contain control characters; `weights` accepts only the 5 documented axes with finite values. REST accepts numeric strings for convenience but applies the same bounds. Bodies must be valid JSON (`NaN`/`Infinity` rejected), at most 64 KB, nesting depth ≤ 8, arrays/objects ≤ 1,000 items, query strings ≤ 2,048 chars.
- **Sanitized errors** — client-facing messages are bounded and stripped of control characters; unexpected exceptions are logged server-side with a short reference id and returned as `{"code": "INTERNAL_ERROR", "message": "Internal server error (ref …)."}`. The stdlib HTML error page is replaced with JSON, and the `Server` header exposes only `kr-apt-school-mcp/<version>` (no Python version).
- **Guards (defaults on)** — per-IP sliding-window rate limit **120 req/min** (`KR_APT_MCP_RATE_LIMIT_PER_MIN`, `0` disables; HTTP 429 + `Retry-After: 60`, `X-RateLimit-Limit` / `X-RateLimit-Remaining` headers), socket read timeout **15 s** (`KR_APT_MCP_REQUEST_TIMEOUT_S`; HTTP 408), concurrent connection cap **64** (`KR_APT_MCP_MAX_CONCURRENT`; HTTP 503), 50 concurrent legacy SSE sessions (300 s idle timeout), bounded `limit` (25 / 20) and `offset` (250 / 100) anti-dump caps, and `X-Content-Type-Options: nosniff` + `Referrer-Policy: no-referrer` on every response.
- **Not modified** — legacy SSE `/sse` + `/messages` stays available for old clients; the server issues no session ids on `/mcp` and keeps no per-client state.

---

## REST API examples (real snapshot output)

> The abridged examples below were captured before the pSEO deep-link fields were added. Every complex card / metrics object now also carries `url`, `region_url`, `dong_url` and `fee_meter_url`, and every response carries top-level `links` — see [Companion pSEO deep links](#companion-pseo-deep-links-학군--mcp).

### 1) Search by name — `GET /v1/search_complex?q=중흥&limit=2`

Response (abridged; 1 of 2 results shown):

Name matching ignores spaces, hyphens, dots, and parentheses, and treats `에스클래스` and `S클래스` as the same (so `중흥` finds `중흥마을(주공)`, `검단중흥S-클래스에듀파크`, and 63 others). Results are paginated with `limit` (max 25) and `offset`.

```json
{
  "ok": true,
  "tool": "search_complex",
  "query": {"q": "중흥", "sido": null, "region": null, "sort": "relevance", "limit": 2, "offset": 0},
  "total": 65,
  "count": 2,
  "offset": 0,
  "limit": 2,
  "has_more": true,
  "results": [
    {
      "id": "gA42084906",
      "kapt_code": "A42084906",
      "name": "중흥마을(주공)",
      "sido": "경기도",
      "region_id": "g41192",
      "region_label": "부천시 원미구",
      "gu": "부천시 원미구",
      "dong": "중동",
      "road_address": "경기도 부천시 원미구 계남로 196",
      "lat": 37.5066534,
      "lng": 126.7708751,
      "coord_approx": false,
      "households": 863,
      "built_year": 1995,
      "price_84m2_eok": 8.3624,
      "sale_median_3m_eok": 3.75,
      "price_per_pyeong_10k_krw": 3291,
      "sale_count_3m": 12,
      "common_maint_fee_84m2_krw": 100136,
      "parking_per_household": 0.42,
      "assigned_elem": "중흥초등학교",
      "assigned_elem_dist_m": 209,
      "assigned_elem_per_class": 22.2,
      "mid_special_private_rate": 6.8,
      "general_high_univ4y_rate": 67.0,
      "academy_3km": 1421,
      "station_walk_min": 12,
      "scores": {"school": 80, "care": 89, "transit": 53, "life": 84, "housing": 47, "balance": 68, "profile": {"infant": 86, "elem": 71, "mid": 64, "high": 58, "plan": 68}}
    }
  ],
  "meta": {
    "product": "kr-apt-school-mcp", "version": "1.2.1", "dataset_version": "1.9.4",
    "data_as_of": "2026-12-23", "personal_data": "none",
    "attribution": ["국토교통부 실거래가 공개시스템 (MOLIT Real Transaction Public System)", "K-apt 공동주택관리정보시스템 / 국토교통부 공용관리비 정보", "..."],
    "disclaimer": "Reference index derived from public Korean data ... NOT evaluations, rankings, or guarantees ...",
    "licenses": {"osm_derived_fields": "ODbL 1.0 — © OpenStreetMap contributors (https://www.openstreetmap.org/copyright)", "public_data": "공공누리/공공데이터포털 조건 — 출처표시 (see data/sources.json)", "code": "MIT"}
  }
}
```

### 2) Budget + district search — `GET /v1/search_complex?region=부평구&budget_max_eok=5&sort=balance&limit=3`

Returns 110 candidates in 부평구 with 84㎡-converted price ≤ 5억, sorted by the 5-axis balance score: `부개주공3단지` (4.28억, 71), `갈산주공1단지` (4.02억, 69), `부개주공5단지` (4.87억, 69).

### 3) Full metrics — `GET /v1/complex/bp-101`

```json
{
  "ok": true,
  "tool": "get_complex_metrics",
  "complex": {
    "id": "bp-101",
    "kapt_code": "A10023810",
    "name": "더샵부평센트럴시티",
    "sido": "인천광역시", "region_id": "bp", "region_label": "부평구", "gu": "부평구", "dong": "십정동",
    "road_address": "인천광역시 부평구 열우물로 90",
    "lat": 37.47691759445248, "lng": 126.69864635130229, "coord_approx": false,
    "is_presale_or_upcoming": false,
    "basic": {
      "households": 5678, "built_year": 2022, "floors_max": 48, "dongs": 28,
      "heating": "개별난방", "hall": "혼합식", "builder": "포스코", "management_type": "위탁관리",
      "elevators": 164, "elevators_per_100_households": 2.9,
      "total_floor_area_m2": 510630.84, "private_area_m2": 346129.7
    },
    "price": {
      "sale_median_3m_eok": 4.69,
      "price_per_pyeong_10k_krw": 2593,
      "price_84m2_eok": 6.5888,
      "latest_sale_eok": 4.5, "latest_sale_ym": "2026-12",
      "low_3m_eok": 4.3, "high_3m_eok": 4.9,
      "sale_count_3m": 10, "sale_count_12m": 47, "change_1y_pct": -4.2,
      "representative_area_band": "전용 57㎡대", "representative_area_m2": 57,
      "jeonse_deposit_3m_eok": 3.15, "jeonse_count_3m": 5, "jeonse_rate_pct": 67.2,
      "monthly_deposit_3m_eok": 1.15, "monthly_rent_3m_10k_krw": 45, "monthly_count_3m": 32,
      "monthly_price_per_pyeong_series_10k_krw": [
        {"month": "2026-01", "price_per_pyeong_10k_krw": 2763},
        {"month": "2026-02", "price_per_pyeong_10k_krw": 2653},
        "... 12 monthly points (2026-01 → 2026-12, oldest to newest; 2026-12 is partial)"
      ]
    },
    "presale": null,
    "maintenance": {
      "month": "202610",
      "common_maint_fee_84m2_krw": 72532,
      "common_maint_fee_m2_krw": 863.5,
      "total_common_cost_krw": 440918124,
      "reserve_fund_total_krw": 22863370,
      "reserve_fund_m2_krw": 44.8,
      "reserve_fund_per_household_krw": 4027,
      "complete_10_items": true,
      "breakdown_krw": {"labor_krw": 149831136, "office_supplies_krw": 4397500, "taxes_and_dues_krw": 1219170, "uniforms_krw": 0, "vehicle_maintenance_krw": 72250, "other_krw": 4217480, "cleaning_krw": 135565264, "security_guard_krw": 110529824, "disinfection_krw": 4500000, "elevator_krw": 30585500},
      "note": "K-apt common-area maintenance cost only (excludes individual utilities such as electricity/water/heating and the long-term repair reserve fund). 84m2 is based on BILLED area (부과면적; roughly exclusive 57-64m2), not exclusive floor area 84m2."
    },
    "parking": {"parking_per_household": 1.08, "parking_total_spaces": 6152, "parking_ground_spaces": 0, "parking_underground_spaces": 6152},
    "school": {
      "assigned_elem": "인천하정초등학교", "assigned_elem_dist_m": 290, "assigned_elem_per_class": 20.7,
      "assigned_elem_students_per_teacher": 15.4,
      "mid_special_private_rate": 0.7, "general_high_univ4y_rate": 73.3,
      "nearest_mid": "인천상정중학교", "mid_dist_m": 438, "nearest_high": "인천상정고등학교", "high_dist_m": 438
    },
    "academy": {"academy_1km": 66, "academy_3km": 1045, "academy_course_3km": 556, "academy_arts_3km": 364},
    "childcare": {"daycare_1km": 22, "kinder_1km": 5, "kinder_nearest_m": 290},
    "transit": {"station": "동암", "station_dist_m": 752, "station_walk_min": 15, "lines_1_5km_cnt": 2, "stations_1_5km_cnt": 5},
    "scores": {"school": 60, "care": 54, "transit": 60, "life": 35, "housing": 87, "balance": 56, "profile": {"infant": 51, "elem": 49, "mid": 38, "high": 45, "plan": 56}}
  },
  "meta": {"product": "kr-apt-school-mcp", "version": "1.2.1", "dataset_version": "1.9.4", "data_as_of": "2026-12-23", "personal_data": "none"}
}
```

The full object also contains `life` (`park_dist_m`, `hospital_dist_m`, `pediatric_clinic_dist_m`, `pediatric_clinic_1km`, `library_dist_m`, `library_1km`, `bigmart_dist_m`, `mart_convenience_500m`, `pharmacy_1km`), `study`, `population`, `move_in_month`, and (for upcoming complexes) `presale`. `get_complex_metrics` accepts `id`, `kapt_code` (e.g. `A44080402` → 동진맨션), or exact `name`. Korean enum values (heating, hall, management_type, high_type, etc.) are mapped in `/v1/meta` → `enum_dictionary`.

### 4) Sort by budget & school weight — `POST /v1/recommend_by_budget`

Request:

```json
{"sido": "인천광역시", "region": "bp", "budget_eok": 5, "age_profile": "elem", "school_weight": 0.5, "limit": 2}
```

Response (abridged; 1 of 2 results shown):

```json
{
  "ok": true,
  "tool": "recommend_by_budget",
  "query": {"budget_eok": 5, "sido": "인천광역시", "region": "bp", "region_label": "부평구", "age_profile": "elem", "school_weight": 0.5, "weights": null, "min_households": null, "built_after": null, "min_sale_count_3m": null, "limit": 2, "offset": 0},
  "total_candidates": 106,
  "count": 2,
  "has_more": true,
  "excluded": {"coord_approx": 6, "no_price": 59, "over_budget": 43, "filtered_out": 0, "insufficient_data": 1},
  "scoring": {
    "base_score": "Weighted percentile score for age profile 'elem' (missing indicators drop out; remaining weights renormalized; requires >=60% weight coverage).",
    "weights_used": {"weights": {"assigned_elem_dist_m": 0.28, "assigned_elem_per_class": 0.18, "academy_3km": 0.18, "academy_course_3km": 0.08, "library_dist_m": 0.1, "park_dist_m": 0.1, "daycare_1km": 0.08}, "inverted": ["assigned_elem_dist_m", "assigned_elem_per_class", "library_dist_m", "park_dist_m"]},
    "final_score": "final = round((1 - 0.5) × base + 0.5 × school_axis)"
  },
  "results": [
    {
      "order": 1, "id": "bp-162", "kapt_code": "A40378909", "name": "두산",
      "sido": "인천광역시", "region_id": "bp", "region_label": "부평구", "dong": "갈산동",
      "price_84m2_eok": 3.8903, "sale_median_3m_eok": 4.71, "common_maint_fee_84m2_krw": 64985,
      "parking_per_household": 0.95, "assigned_elem": "인천갈산초등학교",
      "scores": {"school": 93, "care": 76, "transit": 68, "life": 74, "housing": 41, "balance": 67, "profile": {"infant": 78, "elem": 85, "mid": 64, "high": 67, "plan": 67}},
      "score_breakdown": {"final_score": 89, "base_score": 85, "school_axis_score": 93, "school_weight": 0.5, "base_profile": "elem"}
    }
  ]
}
```

- `order` is the 1-based position in this user-weighted sorted list (a sorting index, not a quality ranking); `score_breakdown` gives the arithmetic used.
- Optional filters: `min_households`, `built_after`, `min_sale_count_3m` (liquidity); excluded counts are reported in `excluded.filtered_out`.
- **Custom weights** (override `age_profile`): `"weights": {"school": 0.5, "transit": 0.3, "housing": 0.2}`. In GET query strings, pass `weights` as a JSON-encoded string.
- Default `plan` profile filters reproduce the dataset v1.9.4 counts (학군 v2.2, K-apt duplicate 3 removed): all 11,666 · Seoul ≤10억 583 · Gyeonggi ≤7억 2,542 · Incheon ≤5억 584 · Incheon 부평구 ≤5억 106 · Seoul all 3,347.

### 5) MCP JSON-RPC example

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"my-agent","version":"1.0"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"search_complex","arguments":{"q":"중흥","limit":2}}}
```

(The example above is the legacy shape; MCP 2026-07-28 clients send `server/discover` and per-request `_meta` instead — see [MCP Streamable HTTP](#mcp-streamable-http). Note that `"q":"중흥"` is shown here for brevity; when the tool is invoked through MCP, every argument is validated against the input schema and `arguments` must be a JSON object whose types match exactly.)

`tools/call` result:

```json
{
  "jsonrpc": "2.0", "id": 3,
  "result": {
    "content": [{"type": "text", "text": "{...same JSON payload as the REST API as a string...}"}],
    "structuredContent": {"ok": true, "tool": "search_complex", "total": 42, "count": 2, "results": ["..."]},
    "isError": false
  }
}
```

Invalid arguments return `isError: true` with `structuredContent.error = {"code": "INVALID_ARGUMENT", "message": "..."}` (the model can self-correct). Unknown tool names return a JSON-RPC protocol error `-32602`.

### 6) Apify Actor input / output

Input (`.actor/INPUT_SCHEMA.json`):

```json
{
  "tool": "recommend_by_budget",
  "budget_eok": 5,
  "sido": "인천광역시",
  "age_profile": "elem",
  "school_weight": 0.5,
  "limit": 3
}
```

Output: the same JSON envelope as the REST API, pushed to the run's default dataset and to the key-value store record `OUTPUT`. In Server / Standby Actor mode (`ACTOR_WEB_SERVER_PORT` or `ACTOR_STANDBY_PORT` set), `main.py` starts the HTTP + MCP server on that port, exposing MCP at `https://<actor-host>/mcp` (`.actor/actor.json` sets `usesStandbyMode: true` and `webServerMcpPath: "/mcp"`). `GET /` responds `200` for the platform readiness probe.

---

## Request parameters (summary)

### `search_complex`
`q` (Korean name keyword, ≤100 chars) · `sido` (서울특별시 | 경기도 | 인천광역시, aliases 서울/경기/인천) · `region` (region id like `bp`, `g41111` or label like `부평구`) · `budget_max_eok`, `budget_min_eok` · `min_school_score`, `min_balance_score` · `max_maint_fee_84` (KRW/month) · `min_households` · `built_after` · `max_station_walk_min` · `sort` (`relevance`, `balance`, `school`, `care`, `transit`, `life`, `housing`, `price_asc`, `price_desc`, `households`, `built_year`, `maint_fee_asc`, `academy_3km`, `station_walk`) · `limit` 1–25 (default 20) · `offset` 0–250.

### `get_complex_metrics`
`id` (complex id `bp-101` or K-apt code) or `kapt_code` or exact `name`. Ambiguous names return `AMBIGUOUS_MATCH` with candidate ids.

### `recommend_by_budget`
`budget_eok` (억원, 84㎡-converted reference price; omit = no limit) · `sido` · `region` · `age_profile` (`infant`, `elem`, `mid`, `high`, `plan` default) · `school_weight` 0–1 · `weights` object · `min_households` · `built_after` · `min_sale_count_3m` · `limit` 1–20 (default 10) · `offset` 0–100.

### Error envelope

```json
{"ok": false, "error": {"code": "NOT_FOUND", "message": "No complex with id 'x'. Use search_complex to find an id."}, "meta": {"product": "kr-apt-school-mcp", "dataset_version": "1.9.4", "data_as_of": "2026-12-23"}}
```

Codes: `INVALID_ARGUMENT` (400), `NOT_FOUND` (404), `AMBIGUOUS_MATCH` (400, with `candidates`), `UNKNOWN_TOOL` (400, dispatcher only), `INVALID_JSON` (400), `INVALID_REQUEST` (400/413, body > 64 KB), `UNAUTHORIZED` (401), `FORBIDDEN_ORIGIN` (403, MCP endpoints), `RATE_LIMITED` (429), `TOO_MANY_SESSIONS` (503), `INTERNAL_ERROR` (500).

---

## Scoring methodology (fully transparent)

All scores are **0–100 percentiles** among complexes reporting each indicator (higher = more favorable in the stated direction; `(inv)` = lower raw values score higher). Ties receive the average (midpoint) percentile rank. These are **relative reference indices, not ratings**.

| Axis | Formula |
|---|---|
| `school` (학군·학원) | 0.35 × `elem_dist_m` (inv) + 0.25 × `mid_dist_m` (inv) + 0.15 × `high_dist_m` (inv) + 0.25 × `academy_3km` |
| `care` (보육) | 0.45 × `daycare_1km` + 0.35 × `kinder_1km` + 0.20 × `kinder_nearest_m` (inv) |
| `transit` (교통) | 0.50 × `station_walk_min` (inv) + 0.25 × `lines_1_5km_cnt` + 0.25 × `stations_1_5km_cnt` |
| `life` (생활) | 0.30 × `park_dist_m` (inv) + 0.20 × `mart_convenience_500m` + 0.20 × `pediatric_clinic_1km` + 0.15 × `library_dist_m` (inv) + 0.15 × `pharmacy_1km` |
| `housing` (주거) | 0.50 × `households` + 0.30 × `built_year` + 0.20 × `parking_per_household` |

- `elem_dist_m` / `mid_dist_m` / `high_dist_m` are the nearest-school distances from public school-location disclosures (not OSM). The **assigned** elementary distance (`assigned_elem_dist_m`, attendance zone) is what the `elem` and `infant` age profiles use.
- **Coverage rule**: an axis is `null` when less than 50% of its weight has data; an age profile is `null` when less than 60% of its weight has data. Missing indicators drop out and the remaining weights are renormalized.
- **Balance (`plan`)** = `round(0.6 × harmonic mean(5 axis scores) + 0.4 × arithmetic mean(5 axis scores))`; all five axes must exist.
- **Age profiles** (weighted percentile averages; `(inv)` = inverted):
  - `infant`: `daycare_1km` 0.28 · `kinder_1km` 0.18 · `kinder_nearest_m` 0.14 (inv) · `park_dist_m` 0.20 (inv) · `assigned_elem_dist_m` 0.12 (inv) · `pediatric_clinic_1km` 0.08
  - `elem`: `assigned_elem_dist_m` 0.28 (inv) · `assigned_elem_per_class` 0.18 (inv) · `academy_3km` 0.18 · `academy_course_3km` 0.08 · `library_dist_m` 0.10 (inv) · `park_dist_m` 0.10 (inv) · `daycare_1km` 0.08
  - `mid`: `mid_special_private_rate` 0.30 · `academy_course_3km` 0.18 · `academy_3km` 0.18 · `mid_students_per_teacher` 0.12 (inv) · `station_dist_m` 0.12 (inv) · `library_dist_m` 0.10 (inv)
  - `high`: `general_high_univ4y_rate` 0.30 · `study_cafe_3km` 0.18 · `academy_3km` 0.14 · `station_dist_m` 0.14 (inv) · `library_dist_m` 0.12 (inv) · `high_per_class` 0.12 (inv)
- **`school_weight`** blends the base score with the school axis: `final = round((1 − w) × base + w × school_axis)`.
- **Custom `weights`** replaces the age profile with a weighted average of the selected axis scores (coverage ≥ 50% required).
- `recommend_by_budget` excludes `coord_approx` complexes (228 district-level approximate coordinates), then reports `no_price`, `over_budget`, `filtered_out`, and `insufficient_data` in `excluded`.

### Data caveats you must know

- **`price_84m2_eok` is a conversion, not a transaction**: `price_per_pyeong_10k_krw` (exclusive-area median resale price per 3.3㎡, in 10,000 KRW) × 84 ÷ 3.3058 ÷ 10,000. It is based on **exclusive floor area** per 3.3㎡ (not supply-area pyeong). It can overstate small-unit-dominant complexes and understate large-unit-dominant ones. Actual `sale_median_3m_eok` and representative area band are also returned.
- **Maintenance fee 84㎡ uses billed area (부과면적)**, not exclusive area (≈ exclusive 57–64㎡); it excludes individual utilities (electricity, water, heating) and the long-term repair reserve fund. K-apt plans differ in included items; `complete_10_items` flags completeness.
- **Assigned vs nearest school**: elementary school is the attendance-zone assignment (2026-09-20 polygons); middle/high schools are the **nearest by coordinates, not an assignment**. `general_high_univ4y_rate` is the 4-year university share among university entrants (re-takers, employed, non-enrolled are excluded from the denominator); `high_univ4y_rate` is the same metric regardless of high-school type. `mid_special_private_rate` denominators differ by province (Seoul/Incheon: graduates; Gyeonggi: enrolled applicants); `mid_science_foreign_private_rate` is the Seoul/Incheon subset (science/foreign-language/autonomous private high). Seoul/Incheon vocational high schools lack university-advancement disclosure and return null.
- **Missing values are `null`**, never estimated. Lease figures use new contracts only (renewals excluded). Sales exclude canceled/direct deals. `monthly_price_per_pyeong_series_10k_krw` covers 2026-01 through 2026-12 (oldest → newest; December 2026 is partial).
- **Incheon HIRA amenity indicators are null**: `pediatric_clinic_dist_m`, `pediatric_clinic_1km`, and `pharmacy_1km` are null for Incheon complexes because source HIRA coverage for Incheon is incomplete in this snapshot (zero-count share 41% for pharmacies and 76% for pediatric clinics vs ~0.1% in Seoul). They are excluded from percentile distributions and from Incheon's `life` / `infant` scores (remaining weights renormalized); such records carry `data_quality.incheon_hira_amenities`.
- **Field names**: `*_students_per_teacher` = students per teacher (lower is roomier). `mart_convenience_500m` = mart + convenience-store count within 500 m; `pediatric_clinic_1km` and `pharmacy_1km` are HIRA counts; `park_dist_m`, `library_dist_m`, `bigmart_dist_m`, `station_*`, `lines_1_5km_cnt`, `stations_1_5km_cnt` are OSM-derived (ODbL 1.0).
- **Regions**: 93 city/district regions — Seoul 25, Gyeonggi 47, Incheon 10 (9 districts + Ganghwa·Ongjin consolidated), Busan 4 (Haeundae·Dongnae·Suyeong·Yeonje), Daegu 2 (Suseong·Dalseo), Daejeon 2 (Seo·Yuseong), Gwangju Nam-gu, Ulsan Nam-gu, Sejong. Data as of 2026-12-18 (metro), 2026-12-22 (Haeundae·Suseong·Seo), 2026-12-23 (the other 8 local districts). Ulsan Nam-gu and Sejong have no urban railway, so transit indicators are null there. `school.general_high_gender` (boys/girls/co-ed) is derived from the schoolinfo school list and omitted where the school name is ambiguous.
- **Public-data as-of dates** vary by source: K-apt 2026-12, MOLIT 2026-12-18 (metro) / 2026-12-22 / 2026-12-23 (local districts), schoolinfo/education offices 2026-04-01, school location 2026-10-01, academies 2026-09-30, HIRA 2026-09-30, MOIS 2026-11, OSM 2026-12. See `/v1/sources` or `data/sources.json`.
- **Enum values**: several categorical fields keep their original Korean values (`개별난방`, `혼합식`, `없음`, `과밀(28명+)`, `남학교`, `일반`, ...). `/v1/meta` → `enum_dictionary` provides the English meaning of each value.

---

## Pricing design (for Apify Store, MCPize and RapidAPI)

Three channels, same engine. **Paid pricing is not enabled in this package** — it is a configuration step in the marketplace console after the operator decides to turn it on. Until then, publish as `$0` to validate demand. See `registry/README.md` for the full registration & monetization checklist (hosting choices, ODbL/data-publication decisions, payout/tax notes).

### A. Apify Store — Pay-Per-Event (recommended primary channel)

Apify pays developers **80%** of PPE revenue (`profit = 0.8 × revenue − platform costs`); payouts via PayPal/Wise from $20 (KYC required). A multi-tenant Server Actor lets one warm instance serve all users, keeping per-call platform overhead minimal.

| Event (configure in Apify Console → Actor → Monetization) | Charged when | Suggested price | Notes |
|---|---|---|---|
| `search-complex` | successful `search_complex` call (`limit` ≤ 25) | **$0.005** | cards only |
| `get-complex-metrics` | successful `get_complex_metrics` / `/v1/complex/{id}` | **$0.010** | full metrics for one complex |
| `recommend-by-budget` | successful `recommend_by_budget` (`limit` ≤ 20) | **$0.010** | sorted list with score breakdown |
| `list_regions` | never | **free** | discovery helper |
| `apify-actor-start` (synthetic) | run start | $0–0.002 | optional; keep minimal or $0 for Server Actor runs |

- **Primary event**: `get-complex-metrics`.
- A typical agent session (1 search + 2 metric lookups + 1 budget sort) costs **$0.035**; 1,000 such sessions/month = **$35 revenue → $28 to the developer** before platform cost.
- API limits also cap bulk extraction: `search_complex` returns at most 25 cards per call and `offset` ≤ 250, `recommend_by_budget` at most 20 rows and `offset` ≤ 100, `get_complex_metrics` one complex. Systematic bulk extraction or redistribution of non-OSM data requires a separate written license; OSM-derived data is available under the ODbL 1.0 share-alike terms (`odbl/` folder) and the no-bulk note does not limit ODbL rights.
- Code: `kr_apt_mcp/charging.py` posts to `POST /v2/actor-runs/{runId}/charge` with an idempotency key (and `requestId` from the `X-Actor-Request-ID` header for multi-tenant Server Actor requests). Charging is a no-op locally. Event names can be overridden with `KR_APT_MCP_EVENT_SEARCH`, `KR_APT_MCP_EVENT_METRICS`, `KR_APT_MCP_EVENT_RECOMMEND`. If an event is not configured, the failure is logged once, counted in `GET /health` → `charging.failed`, and never fails the user's request. Disable with `KR_APT_MCP_DISABLE_CHARGE=1`.
- The event declarations are included as `.actor/pay_per_event.json` (`search-complex` $0.005, `get-complex-metrics` $0.01, `recommend-by-budget` $0.01). The file only declares the events; Apify charges nothing until Monetization is set up in Console and the Actor is pushed/published with those events active. Keep the `$0` listing first; remember Apify requires pricing changes to be scheduled (a `startedAt` date in the future), and that free-plan users are excluded from profit calculations while Apify covers their platform cost.

### C. MCPize — 80/20 revenue share (subscription or x402 pay-per-call)

MCPize (https://mcpize.com) hosts MCP servers and handles billing: the developer keeps **80%** of every sale, MCPize keeps 20% (payment processing, tax compliance, hosting, support, discovery). Payouts go to a Stripe Connect account once the balance reaches **$50**.

| Model | How it works | Notes |
|---|---|---|
| Subscription (Stripe) | Set monthly/yearly plans in the dashboard or `mcpize.yaml`; subscribers get an API key; `X-MCPize-Plan-ID` identifies the plan | Recommended first for a KR operator — settled in fiat via Stripe Connect |
| Pay-per-call (x402) | Per-tool price in `mcpize.yaml` under `pricing:`; agents pay USDC on Base (no signup); gateway returns HTTP 402 until paid | Start on `base-sepolia` (free test USDC) before `base`; **USDC settlement in Korea is a regulatory grey zone** — treat as experiment only |

| Tool | Suggested x402 price (USDC) |
|---|---|
| `search_complex` | 0.01 |
| `get_complex_metrics` | 0.02 |
| `recommend_by_budget` | 0.02 |
| `list_regions` | free (not priced) |

The MCPize x402 deploy manifest template is not shipped in this free release (monetization is out of scope). When monetization is approved later, create `mcpize.yaml` at the repository root from the MCPize docs (container runtime, `startCommand.type: http`, `pricing.protocol: x402`, `network: base-sepolia` first) and deploy with `mcpize deploy`. Worked example: $5/month × 10 subscribers = $50 revenue → **$40 to the developer**; 1,000 pay-per-call searches at $0.01 = $10 → **$8 to the developer** (minus on-chain/network considerations).

### D. Official MCP Registry, Glama, Smithery (discovery channels)

| Channel | Package file | What it gives you |
|---|---|---|
| Official MCP Registry (registry.modelcontextprotocol.io) | `server.json` (namespace `io.github.cranbeldor/kr-apt-school-mcp`, `remotes[0].type: streamable-http`) | Canonical listing; Glama syncs published Streamable HTTP endpoints hourly |
| Glama | `glama.json` (maintainers) + `Dockerfile` + public repo | Directory listing, Docker check, quality score, usage analytics after claim |
| Smithery | `smithery.yaml` (container runtime, `startCommand.type: http`, optional configSchema) | Hosted container deploy or directory listing |

### B. RapidAPI — monthly subscription tiers

RapidAPI takes a **25% marketplace fee** (since 2025-11-15), pays out via PayPal only, and settles about 5–9 weeks after the transaction month (early of the month after next).

| Plan | Monthly price | Quota | Rate limit | Effective per call | Notes |
|---|---|---|---|---|---|
| Basic (free) | $0 | 100 requests/month | 1 req/s | — | integration test / trial |
| Pro | **$9** | 1,000 requests/month | 3 req/s | ≈ $0.0090 | individual developers, agents |
| Ultra | **$29** | 4,000 requests/month | 5 req/s | ≈ $0.0073 | small apps |
| Mega | **$79** | 12,000 requests/month | 10 req/s | ≈ $0.0066 | heavy agent traffic; no bulk resale |

- Import `openapi.yaml` in RapidAPI Studio and set the base URL to a dedicated small instance (or Apify Server Actor host). For a standalone instance, start it with `KR_APT_MCP_RAPIDAPI_PROXY_SECRET=<secret from RapidAPI Provider Hub>`; only requests carrying the matching `X-RapidAPI-Proxy-Secret` header (injected by RapidAPI) are accepted, so the marketplace quota cannot be bypassed by sending a fake `x-rapidapi-key`.
- **Hosting tip**: serving RapidAPI traffic from a small fixed-cost instance (instead of a Server Actor that bills platform compute in the developer's account) keeps platform cost predictable.
- Terms: add a "no bulk extraction/resale" clause to the RapidAPI plan terms (with the ODbL 1.0 carve-out for OSM-derived data).
- Recommended per-user daily cap for RapidAPI traffic: set `KR_APT_MCP_RAPIDAPI_DAILY_PER_USER` (e.g. Pro 60 / Ultra 200 / Mega 400 requests per UTC day) so a tier cannot be used to enumerate the whole 12,498-complex dataset in one session; the cap is keyed by the `X-RapidAPI-User` header injected by RapidAPI.

### Enabling paid pricing

- Paid pricing is disabled in this package by default. An Apify `$0` listing or free plan is a good way to validate demand first.
- Enable PPE event prices in Apify Console only after the events above exist; the code degrades gracefully if an event is missing (failures are counted in `GET /health` → `charging.failed`).
- The dataset snapshot is distributed with this package. If you publish the code publicly, decide whether to include the full `data/` snapshot or only a small sample (a full public snapshot removes any paid-access rationale for the data).

---

## Deployment guide

### Apify (Actor + Server Actor)

1. Create/log in to an Apify account under the intended developer brand.
2. `npm i -g apify-cli && apify login`, then from this folder: `apify push` (reads `.actor/actor.json`, builds `Dockerfile`, uploads the folder; `.actorignore` excludes internal files).
3. Console → Actor → **Settings → Server**: enable Server, choose tenancy (multi-tenant for PPE serving), memory 1024 MB (512 MB minimum), idle timeout 300 s (or longer to keep warm). `.actor/actor.json` sets `usesStandbyMode: true` and `webServerMcpPath: "/mcp"`.
4. Console → **Monetization** (optional, when ready): add events `search-complex`, `get-complex-metrics`, `recommend-by-budget`; keep `list_regions` free. Publish at `$0` first if demand has not been validated.
5. Test: run once with `{"tool":"list_regions"}` → dataset + `OUTPUT` record; call `https://<host>/health` and `https://<host>/mcp`. The MCP URL is shown in the Actor's Server tab.
6. In Store: publish as an **MCP Server** actor, categories Real Estate / Data, using this README.

### Registry / marketplace registration

**Deployment status (free, non-monetized release)**

- **Public GitHub repository**: <https://github.com/cranbeldor/kr-apt-school-mcp>
- **GitLab mirror (public)**: <https://gitlab.com/cranbeldor1/kr-apt-school-mcp> — mirrors the same `main` branch (GitHub OAuth account `cranbeldor`).
- **Live remote MCP / REST endpoint**: <https://kr-apt-school-mcp.onrender.com/mcp> (Render free Docker web service, Singapore; health check `/healthz`). Verified: `GET /healthz` → 200, `POST /mcp` `server/discover` → 200 (MCP 2026-07-28), legacy `initialize` → 200, `tools/list` → 4 tools, `tools/call search_complex` → 200.
- **`server.json`** carries the live URL; `python scripts/preflight_registry.py --strict` → 0 FAIL, 0 WARN; `python scripts/test_api.py` → 185/185.
- **Official MCP Registry** (`io.github.cranbeldor/kr-apt-school-mcp`, version 1.1.0, status **active**, published 2026-12-21T09:44:20Z — latest package 1.2.1 (dataset v1.9.4) awaiting registry re-publish): published from this repository through the GitHub Actions OIDC workflow `.github/workflows/publish-mcp-registry.yml` (`mcp-publisher login github-oidc` → `mcp-publisher publish`). No stored secrets or account tokens are used. Check the entry: <https://registry.modelcontextprotocol.io/v0/servers?search=kr-apt-school-mcp>.
- **Glama**: approved and listed on 2026-12-21 — <https://glama.ai/mcp/servers/cranbeldor/kr-apt-school-mcp> (author verified, Docker build test passed, release 1.1.0 published, TDQS 4.0/5, Discovery score 100%). Listed in Glama search: <https://glama.ai/mcp/servers?query=kr-apt-school-mcp>. `glama.json` (`maintainers: ["cranbeldor"]`) is in the repository for the ownership claim. The Official MCP Registry entry is also synced as a Glama connector (<https://glama.ai/mcp/connectors/io.github.cranbeldor/kr-apt-school-mcp>).
- **Other free MCP directories (zero-cost listings)**: Does It MCP — live report at <https://doesitmcp.com/yesitdoes/cranbeldor-kr-apt-school-mcp>; MCPCollection — <https://mcpcollection.com/server/kr-apt-school-mcp> (pending review); mcpservers.org (free plan, review within 2 weeks); mcp.directory (review within 24 h); Few Servers (claim sent); MCP Pub (editorial queue). Paid-only or closed: mcp.so ($69+), MCP Market ($29), mcpserverspot.com (paid), PulseMCP (submissions paused, imports the Official Registry), Smithery (shut down 2026-10-31).
- **CI / maintenance**: GitHub Actions `CI` workflow (`.github/workflows/ci.yml`) runs `scripts/preflight_registry.py --strict` and the 185-check `scripts/test_api.py` suite on Python 3.10 and 3.12 for every push; Dependabot watches GitHub Actions and pip manifests.
- **Smithery**: not available — the site states "Smithery's MCP Proxy and managed identity shut down on October 31" and is now part of Arcade; there is no Smithery listing or hosting to create. `smithery.yaml` remains in the repository for reference.
- **Paid channels (Apify Monetization, RapidAPI paid plans, MCPize x402)**: intentionally **not enabled** in this release.

```bash
# validate server.json, glama.json, smithery.yaml, .actor/pay_per_event.json, README/llms
python scripts/preflight_registry.py

# the live URL is already set in server.json; the strict gate passes:
python scripts/preflight_registry.py --strict
# (re-set it if the host changes)
python scripts/preflight_registry.py --set-url https://your-host/mcp
```

1. **Official MCP Registry**: run the `Publish to the Official MCP Registry` workflow on GitHub (Actions → Run workflow). It installs `mcp-publisher`, logs in with GitHub Actions OIDC (`io.github.cranbeldor/...` namespace ownership is proven from the workflow's OIDC token), validates `server.json` and publishes it.
2. **Glama**: submit <https://github.com/cranbeldor/kr-apt-school-mcp> via Add Server (needs a Glama account), or paste the HTTPS `/mcp` URL as a hosted connector.
3. **Smithery**: `smithery.yaml` remains for reference; Smithery's proxy/hosting was shut down on October 31, 2026, so no Smithery listing is possible.
4. **Apify**: `apify push` → Server on → `$0` first; Monetization stays off in this release.
5. **MCPize**: not part of this free release — the paid x402 template is intentionally excluded. Add `mcpize.yaml` at the repository root only after monetization is approved.

See `registry/README.md` for the full registration & monetization checklist.

### RapidAPI

1. RapidAPI Provider Hub → Add API → Import `openapi.yaml` → set base URL → define the plans above → attach PayPal payout details.
2. Set `KR_APT_MCP_RAPIDAPI_PROXY_SECRET` on the backend to the Provider Hub secret (and optionally `KR_APT_MCP_ALLOWED_ORIGINS` if browser clients call directly).

### Local / self-hosted

For any public or production deployment, put the server behind a TLS reverse proxy (Caddy, Nginx, Cloudflare, or Fly proxy) with request timeouts and automatic restart; the standard-library HTTP server is not meant to face the public internet directly. Use at least 1 GB RAM for production traffic (measured RSS: ~100 MB after index load, ~290 MB after the detail file is loaded).

```bash
python -m kr_apt_mcp serve --host 0.0.0.0 --port 8787            # behind HTTPS reverse proxy / tunnel
docker build -t kr-apt-school-mcp . && docker run -p 8787:8787 -e ACTOR_WEB_SERVER_PORT=8787 kr-apt-school-mcp
python main.py --input input.json                                 # one-shot batch: reads JSON, prints JSON
```

Optional server environment variables:

| Variable | Purpose |
|---|---|
| `KR_APT_MCP_API_KEY` | Require `x-api-key: <key>` on every request |
| `KR_APT_MCP_RAPIDAPI_PROXY_SECRET` | Accept requests whose `X-RapidAPI-Proxy-Secret` matches (constant-time compare) |
| `KR_APT_MCP_ALLOWED_ORIGINS` | Comma-separated extra origins allowed for MCP endpoints |
| `KR_APT_MCP_RATE_LIMIT_PER_MIN` | Per-IP sliding-window limit (default **120**; `0` = off) |
| `KR_APT_MCP_RAPIDAPI_DAILY_PER_USER` | Optional per-RapidAPI-user daily request cap keyed by `X-RapidAPI-User` (0 = off) |
| `KR_APT_MCP_REQUEST_TIMEOUT_S` | Socket read timeout in seconds (default **15**; HTTP 408 on body timeout) |
| `KR_APT_MCP_MAX_CONCURRENT` | Max concurrent connections (default **64**; HTTP 503 above it) |
| `KR_APT_MCP_DATA_DIR` | Override dataset directory (default `./data`) |
| `KR_APT_MCP_DISABLE_CHARGE` | `1` disables Apify PPE charging |
| `ACTOR_WEB_SERVER_PORT` / `ACTOR_STANDBY_PORT` / `PORT` | HTTP port (Apify injects the first two; Smithery/MCPize set `PORT`) |

Built-in operational guards: `ThreadingHTTPServer` with a connection cap, 64 KB max request body, JSON depth/node limits, application/json-only POST, `Transfer-Encoding` rejection, 50 concurrent SSE sessions with 300 s idle timeout, same-host/allowlist `Origin` check on MCP endpoints, bounded `limit` (25 / 20) and `offset` (250 / 100), `q` length ≤ 100, sanitized error messages without stack traces, and no server-banner version leak. Memory use: ~100 MB after index load, ~290 MB after the detail file is loaded (set the Actor memory to 1024 MB; 512 MB minimum).

Before charging money, verify each source's current redistribution terms on its official portal and keep the ODbL 1.0 notice for OSM-derived fields. `data/sources.json` lists provider, license note, and as-of date for each source.

---

## Attribution and licenses

Data sources (full registry in `/v1/sources` and `data/sources.json`; see also `ATTRIBUTION.md`):

- 국토교통부 실거래가 공개시스템 (MOLIT Real Transaction Public System) — resale, lease, monthly, presale transactions
- K-apt 공동주택관리정보시스템 / 국토교통부 공용관리비 정보 — complex basics, maintenance fees, reserve fund, parking, elevators
- 한국부동산원 청약홈 APT 분양정보 — move-in schedule, upcoming complexes
- 학교알리미 공개용 데이터 (KERIS) · 교육부 — class size, teacher ratio, advancement indicators, care rooms, violence-prevention hours
- 한국교육시설안전원 — elementary attendance zones, school locations
- 인천광역시교육청 · 경기도교육청 · 서울특별시교육청 — school status/statistics, kindergarten data
- 소상공인시장진흥공단 상가(상권)정보 — academies, study cafes
- 건강보험심사평가원 (HIRA) — hospitals, pediatric clinics, pharmacies
- 전국어린이집표준데이터 (교육부·한국사회보장정보원) — daycare
- 유치원알리미 — kindergarten fees
- 행정안전부 주민등록인구통계 — population
- **© OpenStreetMap contributors — ODbL 1.0** (https://www.openstreetmap.org/copyright) — subway stations/lines/walk estimates, park/library/big-mart distances, library and mart/convenience-store counts, road-crossing estimate, and some district-approximate coordinates. OSM-derived fields (`station_dist_m`, `station_walk_min`, `lines_1_5km_cnt`, `stations_1_5km_cnt`, `park_dist_m`, `mart_convenience_500m`, `library_dist_m`, `library_1km`, `bigmart_dist_m`, `elem_cross_bigroad`, the OSM components of the `transit` and `life` scores, and therefore the combined `balance` and `profile.*` scores) carry the ODbL 1.0 attribution and **share-alike** condition: if you publicly use a derivative database built from these fields, you must offer that derivative database under ODbL 1.0 and keep it accessible (ODbL §§4.4/4.6). The API's no-bulk-extraction note does not restrict rights granted by the ODbL for OSM-derived data. School distances (`elem_dist_m`, `mid_dist_m`, `high_dist_m`), academies, pharmacy and pediatric-clinic counts are **not** OSM-derived. See `ATTRIBUTION.md` for the field-level list.

**ODbL 1.0 offer (public URL)**: the OSM-derived portion of the dataset (raw fields + OSM-dependent score columns) is provided under ODbL 1.0 at <https://cranbeldor.github.io/kr-apt-school-mcp/odbl/osm_derived_fields.json.gz> (notice: <https://cranbeldor.github.io/kr-apt-school-mcp/odbl/README.md>; source copy in the `odbl/` folder, see `odbl/README.md`). The same URL is recorded in `ATTRIBUTION.md`, `data/sources.json` and returned by `/v1/sources` (`odbl_offer_url`, `odbl_notice_url`, `odbl_license_url`).

Code license: MIT (see `LICENSE`). Data remains subject to each source's terms; attribution must be preserved in any public UI or redistribution. No personal data is included.

---

## Repository layout

```
kr-apt-school-mcp/
├── .actor/
│   ├── actor.json               # Apify Actor definition (Server Actor, webServerMcpPath "/mcp")
│   ├── INPUT_SCHEMA.json        # Apify input schema (tool selector + all arguments)
│   └── pay_per_event.json       # Apify PPE event declarations (draft; charges only after Console monetization)
├── .actorignore                 # files excluded from Apify builds
├── ATTRIBUTION.md               # source/license registry and ODbL notice
├── Dockerfile                   # python:3.12-slim, non-root user, zero pip installs
├── LICENSE                      # MIT (code only; data follows source licenses)
├── README.md                    # this file (English + 한국어 below)
├── llms.txt                     # LLM-friendly API summary
├── openapi.yaml                 # OpenAPI 3.0.3 spec for RapidAPI (generated from live examples)
├── server.json                  # Official MCP Registry entry (remote streamable-http)
├── glama.json                   # Glama ownership claim (maintainers)
├── smithery.yaml                # Smithery container manifest (optional configSchema)
├── registry/
│   └── README.md                # Registration & monetization checklist (Registry/Glama/Smithery/Apify/MCPize)
├── main.py                      # Apify Actor / Server Actor entrypoint + local batch mode
├── pyproject.toml               # package metadata (no dependencies)
├── requirements.txt             # empty (stdlib only)
├── kr_apt_mcp/
│   ├── __init__.py
│   ├── __main__.py              # python -m kr_apt_mcp
│   ├── data.py                  # Dataset: search / metrics / recommend / regions (+ input bounds)
│   ├── schema.py                # MCP tool schemas + output schemas + strict validator + dispatcher
│   ├── mcp.py                   # JSON-RPC 2.0 MCP handler (2026-07-28 modern + legacy dual-era)
│   ├── server_mcp.py            # MCP stdio transport
│   ├── server_http.py           # REST + Streamable HTTP /mcp + legacy /sse + security guards
│   ├── charging.py              # optional Apify Pay-Per-Event charging helper
│   └── cli.py                   # CLI commands
├── data/
│   ├── index.json.gz            # 12,498 summary records + scores (~2.8 MB)
│   ├── details.json.gz          # full nested metrics per complex (~5.3 MB)
│   ├── meta.json                # metadata, coverage, score definitions, field & enum dictionaries
│   ├── sources.json             # source & license registry
│   └── regions.json             # 93 regions
├── odbl/                        # ODbL 1.0 offer: OSM-derived fields + license notice
├── examples/                    # real input/output JSON examples generated from the snapshot
├── scripts/
│   ├── build_data.py            # rebuilds data pack from the normalized source snapshot
│   ├── build_openapi.py         # regenerates openapi.yaml from live examples
│   ├── export_osm_derived.py    # regenerates odbl/osm_derived_fields.json.gz
│   ├── make_examples.py         # regenerates examples/*.json
│   ├── preflight_registry.py    # validates registry/marketplace package (--strict, --set-url)
│   └── test_api.py              # integration test suite
└── tests/
    └── test_results.json        # last test run (generated)
```

---

## Testing

`python scripts/test_api.py` runs 185 checks in ~16 s and writes `tests/test_results.json` (the `benchmark_ms` block holds query timings; `details_load_ms` is the lazy detail-load time):

- Dataset integrity: 12,498 complexes, 93 regions, v1.9.4/2026-12-23, attribution list, PII scan, scoring parity with documented dataset counts.
- Real tool queries (name search with pagination, region+budget sort, metrics by id and K-apt code, budget sort with school weight, filters, custom weights, regions) + 6 snapshot parity checks.
- Validation/error cases: `INVALID_ARGUMENT`, `NOT_FOUND`, `AMBIGUOUS_MATCH`, `UNKNOWN_TOOL`, limit caps.
- Warm latency: search mean ~0.7–1.1 ms (max ~2.2 ms), recommend mean ~0.8–1.5 ms (max ~2.9 ms), metrics mean ~0.02–0.03 ms — far below 50 ms.
- CLI (5 commands), MCP stdio (10 checks incl. outputSchema, error shape, and -32602), HTTP REST + Streamable HTTP + legacy SSE + auth + Origin + offset caps + per-user daily quota (24 checks), Apify local mode (3 checks), OpenAPI sanity (3 checks).
- **MCP 2026-07-28 stateless protocol**: `server/discover`, `tools/list`, `tools/call`, `resources/list`/`read`, `resultType`/`_meta`/`ttlMs`/`cacheScope`, `server/discover` / `Mcp-Method` / `Mcp-Name` header validation (missing/mismatch → 400 `-32020`), unsupported version → 400 `-32022`, removed methods → 404 `-32601`, base64 `Mcp-Name`, SSE single-event response, notifications → 202, dual-era legacy `initialize` compatibility, no session id header.
- **Security & input validation**: `/healthz`, NaN/Infinity rejection, JSON depth/size limits (413), Content-Type enforcement (415), `Transfer-Encoding` rejection, unknown parameters/arguments rejection, strict MCP types (string/number/integer/bool/control chars/length caps/weights), oversized numbers, method whitelist (405), URI length (414), sanitized error messages, server banner, security headers, rate limit 429 + `Retry-After`, request body timeout 408, concurrent-connection 503, read-only tool annotations.
- **Registry preflight**: `server.json` schema fields, `glama.json`, `smithery.yaml`, `.actor/pay_per_event.json`, README/llms mentions, `--set-url` / `--strict` gate on a temp copy. (The MCPize x402 template is optional and not shipped in the free release.)

---

## Support

Use the contact / Issues link on the marketplace listing (Apify Store or RapidAPI) for bug reports and data corrections. Include the complex `id`, endpoint/tool name, and the `meta.dataset_version` from the response.

---

## Known limitations

- Snapshot-based: data is only as fresh as 2026-12-23; there is no live crawler. Refresh by rebuilding the data pack and releasing a new `dataset_version`.
- Prices reflect MOLIT-reported transactions only (no asking prices or private indices); rental-only, newly built, or thinly traded complexes may return `null`.
- Middle/high schools are nearest-by-coordinate, not attendance-zone assignments; advancement-rate denominators differ by province as noted above.
- Academy counts include some adult-oriented language/computer/arts academies (classified by commercial district category); yoga/pilates/driving/exam-prep academies are excluded.
- 228 complexes have district-level approximate coordinates and missing location indicators; they are flagged and excluded from sorting results.
- No SLA or uptime guarantee is provided by this package; hosting platform scaling and rate limits apply.

---

## 한국어 안내

### 개요

**kr-apt-school-mcp**는 전국 93개 시·군·구 아파트 단지 **12,498곳**의 공공데이터 정제 스냅샷(2026-12-23, v1.9.4)을 AI 에이전트와 개발자에게 AI 친화적 JSON으로 제공하는 **MCP 서버 겸 REST API**입니다. 자매 사이트 **`학군`**(<https://hakgun.pages.dev>)은 2026-12-25 v2.2 기준 **12,498단지 · 93개 지역**(수도권 10,563 + 지방 11개 구 1,935: 부산 4·대구 2·대전 2·광주 남구·울산 남구·세종, 1,129개 동)을 제공하며, 이 MCP 패키지의 내장 스냅샷도 같은 12,498단지·93개 지역(2026-12-23, v1.9.4) 기준입니다. 외부 API 키나 실시간 공공 API 호출 없이 로컬 정제 JSON으로 즉시 응답합니다(브라우저·프록시 왕복 제외, 프로세스 내 웜 응답 약 1ms, 목표 서버 응답 < 50ms). 데이터 갱신은 버전이 붙은 스냅샷 단위이며 SLA는 없습니다. 현재 버전은 `GET /health` 또는 `GET /v1/meta`의 `dataset_version`·`data_as_of`에서 확인할 수 있습니다.

### 제공 툴

1. **`search_complex`** — 단지명(`q`, 띄어쓰기·하이픈·괄호 무시, 에스클래스=S클래스), 시·도(`sido`), 시·군·구(`region`), 예산(`budget_max_eok`/`budget_min_eok`, 84㎡ 환산 억원), 공용관리비(`max_maint_fee_84`), 세대수(`min_households`), 준공연도(`built_after`), 역 도보(`max_station_walk_min`), 학군·균형 점수(`min_school_score`, `min_balance_score`)로 검색. 카드만 반환하며 `limit` 1~25(기본 20)·`offset` 0~250 페이지네이션. 각 카드에 `학군` pSEO 딥링크(`url`·`region_url`·`dong_url`·`fee_meter_url`)가 포함됩니다.
2. **`get_complex_metrics`** — 단지 1곳의 전체 지표 조회(`id`/`kapt_code`/정확한 `name`): 국토부 매매·전세·월세·분양권 실거래, K-apt 공용관리비(84㎡ 부과면적 기준)·장기수선충당금·주차, 배정 초등학교·최근접 중/고교·진학 지표, 학원(500m/1km/3km), 어린이집·유치원, 지하철, 생활편의, 인구, 백분위 점수. 월별 평당 실거래 시계열은 2026-01~2026-12(12개월, 월 라벨 포함)입니다.
3. **`recommend_by_budget`** — 예산·지역 안에서 아이 나이 프로필(`infant`/`elem`/`mid`/`high`/`plan`)과 `school_weight`(0~1) 또는 사용자 정의 축 `weights`로 단지를 정렬하는 참고 도구. `limit` 1~20(기본 10)·`offset` 0~100, `min_households`·`built_after`·`min_sale_count_3m` 필터 지원. 응답의 각 항목은 `order`(정렬 순번)와 `score_breakdown`(점수 산출 내역), 제외 수(`coord_approx`, `no_price`, `over_budget`, `filtered_out`, `insufficient_data`)를 포함합니다. **우열 평가나 추천 보증이 아닌 사용자 가중치 기반 상대 백분위 정렬입니다.**
4. **`list_regions`** — 93개 지역 ID·라벨·시도·단지 수 목록(무료). 각 행에 `학군` 지역 페이지 `url`과 `dong_count`를 포함합니다.

**반환 링크(학군 ↔ MCP 양방향 연동)**: 모든 단지 항목에는 `url`(`https://hakgun.pages.dev/apt/{complex_id}/`), `region_url`(`https://hakgun.pages.dev/region/{region_slug}/`), `dong_url`(`https://hakgun.pages.dev/region/{region_slug}/{dong_slug}/`, 동 없는 분양·공공분양 205곳은 생략), 관리비미터 페이지가 있는 12,155곳에는 `fee_meter_url`(`https://apt-fee-meter.pages.dev/complex/{kapt_code}/`)이 붙습니다. 모든 응답 최상위 `links`에는 메인 마법사(`https://hakgun.pages.dev/#recommendHero`), 관리비미터(`https://apt-fee-meter.pages.dev/`), 리틀리(`https://litt.ly/cranbeldor`) CTA가 들어 있습니다(모두 무료). 링크 맵은 `scripts/build_pseo_links.py`가 확정 URL 매핑으로부터 `data/pseo_links.json.gz`로 생성하며 데이터셋과 1:1 대조합니다.

### 사용 예시

```bash
python -m kr_apt_mcp serve --port 8787                # REST + MCP(HTTP) 서버
python -m kr_apt_mcp mcp                              # MCP stdio 서버
python -m kr_apt_mcp search --q 중흥 --limit 3        # CLI 검색
python -m kr_apt_mcp metrics --id bp-101              # 단지 상세
python -m kr_apt_mcp recommend --budget 5 --sido 인천광역시 --profile elem --school-weight 0.5 --limit 5
```

```bash
# 예: 인천 부평구 5억 이하 + 초등학생 가중치 + 학군 가중치 0.5 → 1위 두산(갈산동, 84㎡ 환산 3.89억, 최종 89점)
curl -s "http://localhost:8787/v1/recommend_by_budget?sido=인천광역시&region=부평구&budget_eok=5&age_profile=elem&school_weight=0.5&limit=5"
```

### 가격 설계

- **Apify Store (Pay-Per-Event, 개발자 80% 배분)**: `search-complex` $0.005/호출(최대 25건), `get-complex-metrics` $0.010/호출, `recommend-by-budget` $0.010/호출(최대 20건), `list_regions` 무료, `apify-actor-start` 선택($0~0.002). 전형적 에이전트 세션(검색 1+상세 2+정렬 1) 약 $0.035 → 월 1,000세션 매출 $35 → 개발자분 $28(플랫폼 비용 전).
- **RapidAPI (월 구독, 수수료 25%, PayPal 정산 5~9주)**: Basic $0 100콜/월(1 req/s) · Pro $9 1,000콜/월($0.0090/콜, 3 req/s) · Ultra $29 4,000콜/월($0.0073/콜, 5 req/s) · Mega $79 12,000콜/월($0.0066/콜, 10 req/s). `KR_APT_MCP_RAPIDAPI_DAILY_PER_USER`로 사용자별 일일 상한(예: Pro 60·Ultra 200·Mega 400)을 걸 수 있고, 대량 추출·재배포 금지 조항을 함께 명시하되 ODbL 1.0 파생 데이터에는 이 조항이 적용되지 않음을 밝힙니다.
- **MCPize (개발자 80% 배분, $50부터 Stripe Connect 정산)**: 월/연 구독(Stripe) 또는 호출당 x402 결제(USDC on Base, `search_complex` 0.01·`get_complex_metrics` 0.02·`recommend_by_budget` 0.02 USDC 제안). 유료 결제 매니페스트(`mcpize.yaml`)는 이 무료 배포에 포함하지 않습니다(유료화는 별도 단계). **국내 USDC 정산은 규제 그레이존**이라 우선은 Stripe 구독을 권장합니다.
- **디렉터리 등록(무료 유입)**: 공식 MCP Registry(`io.github.cranbeldor/kr-apt-school-mcp` 1.1.0, active, 2026-12-21 게시) · Glama(2026-12-21 **승인·검색 노출**, 1.1.0 릴리스, TDQS 4.0/5, <https://glama.ai/mcp/servers/cranbeldor/kr-apt-school-mcp>) · Smithery는 2026-10-31 프록시/호스팅 종료로 등록 불가.
- 이 패키지는 결제를 활성화하지 않습니다. 마켓 콘솔에서 이벤트·플랜을 등록하면 유료화를 켤 수 있으며, 그 전에는 `$0` 무료 버전으로 수요를 먼저 검증할 수 있습니다.

### 출처·라이선스·주의

- 출처: 국토교통부 실거래가 공개시스템, K-apt/국토교통부 공용관리비, 청약홈, 학교알리미(KERIS)·교육부, 한국교육시설안전원, 인천·경기·서울 교육청, 소상공인시장진흥공단 상가정보, 건강보험심사평가원, 전국어린이집표준데이터, 유치원알리미, 행정안전부 주민등록인구통계, **© OpenStreetMap contributors (ODbL 1.0)**.
- OSM 파생 지표(지하철역·노선·도보 추정, 공원·도서관·대형마트 거리, 도서관·마트/편의점 개수, 통학길 큰길 교차 추정, 일부 동 단위 근사 좌표, 교통·생활 점수의 OSM 성분 및 그로부터 합산되는 balance·profile 점수)는 ODbL 1.0의 출처표시 의무와 **동일조건변경허락(Share-Alike)** 의무를 따릅니다. 이 지표들로 만든 파생 DB를 공개적으로 사용할 때는 같은 ODbL 1.0 조건으로 제공·접근 가능하게 해야 하며(ODbL §§4.4/4.6), API의 대량추출 금지 문구는 ODbL이 허용한 권리를 제한하지 않습니다. 각 응답의 `meta.attribution`/`meta.licenses`와 `/v1/sources`, `ATTRIBUTION.md`에 포함되어 있습니다. ODbL 1.0 이행을 위해 OSM 파생 부분은 `odbl/osm_derived_fields.json.gz`로 별도 제공되며(`odbl/README.md`), 배포 시 공개 URL을 명시해야 합니다. 학교 거리(`elem_dist_m`, `mid_dist_m`, `high_dist_m`), 학원, 약국·소아청소년과 수는 OSM 파생이 아닙니다.
- **개인정보 0건**(이름·전화·이메일 없음). 공공 통계만 포함.
- **`price_84m2_eok`는 전용 84㎡ 실제 거래가가 아니라** 전용면적 3.3㎡당 최근 3개월 중위 실거래가(만원) × 84 ÷ 3.3058 ÷ 10,000으로 환산한 참고가입니다.
- **공용관리비 84㎡는 부과면적 기준**이며 개별사용료(전기·수도·난방)와 장기수선충당금이 빠진 공용관리비입니다(전용 84㎡ 관리비와 다름).
- 초등학교는 통학구역 **배정교**, 중·고교는 좌표상 **최근접 학교(배정 아님)** 입니다. `general_high_univ4y_rate`는 대학 진학자 중 4년제 비중(재수·취업·미진학은 분모 제외)이고, `mid_special_private_rate`는 시·도별 분모가 다릅니다(서울·인천=졸업자 대비, 경기=진학자계 대비). `*_students_per_teacher`는 교원 1인당 학생 수(낮을수록 여유)입니다.
- 백분위 점수는 12,498개 단지 내 **상대 위치 참고 지표**이며 단지·학교·지역의 우열 평가나 추천 보증이 아닙니다. 투자·주거 결정은 원천 자료로 직접 확인하세요.
- 인천 복합단지의 HIRA 소아청소년과·약국 지표(`pediatric_clinic_dist_m`, `pediatric_clinic_1km`, `pharmacy_1km`)는 원천 HIRA 인천 커버리지가 불완전해 이 스냅샷에서 null로 처리했습니다(서울 0건률 0.1% 대비 인천 약국 41%·소아과 76%). 인천의 `life`·`infant` 점수에서는 해당 가중치를 빼고 나머지로 재계산하며, 해당 단지 응답에 `data_quality.incheon_hira_amenities` 안내가 포함됩니다.
- 응답의 일부 범주형 값은 원문 한국어(예: `개별난방`, `혼합식`, `과밀(28명+)`, `남학교`)이며 `/v1/meta`의 `enum_dictionary`에서 영문 의미를 확인할 수 있습니다.

### 배포 현황 (무료·비유료 배포)

1. **원격 배포 완료**: Render 무료 Docker Web Service(싱가포르, `/healthz`) — `https://kr-apt-school-mcp.onrender.com/mcp` · `GET /healthz`. 무료 인스턴스라 유휴 시 sleep되며, 첫 요청은 재기동에 시간이 걸릴 수 있습니다.
2. **ODbL 1.0 공개 offer**: `https://cranbeldor.github.io/kr-apt-school-mcp/odbl/osm_derived_fields.json.gz` — `ATTRIBUTION.md`, `data/sources.json`, `/v1/sources`(`odbl_offer_url`)에 기재.
3. **공식 MCP Registry 게시 완료** (`io.github.cranbeldor/kr-apt-school-mcp` 1.1.0, active, 2026-12-21 09:44Z). **Glama**: 2026-12-21 승인·검색 노출 완료(작성자 인증, Docker 빌드 테스트 통과, 1.1.0 릴리스, TDQS 4.0/5 — <https://glama.ai/mcp/servers/cranbeldor/kr-apt-school-mcp>). Smithery는 2026-10-31 프록시/호스팅 종료로 등록 불가합니다.
4. **Apify·RapidAPI·MCPize(유료 단계)**: 이 무료 배포에서는 Monetization·유료 플랜을 켜지 않았고, MCPize x402 유료 매니페스트는 포함하지 않았습니다. `apify push`/RapidAPI Import는 계정 로그인 후 선택 사항입니다.
5. **MCP 2026-07-28 무상태(Stateless) Streamable HTTP**: `POST /mcp`에서 `server/discover`, 요청별 `_meta`, `MCP-Protocol-Version`/`Mcp-Method`/`Mcp-Name` 헤더를 지원하고, 기존 `initialize` 기반 클라이언트(2025-11-25·2025-06-18·2025-03-26·2024-11-05)도 같은 엔드포인트에서 함께 지원합니다. 헬스체크는 `/healthz`(별칭 `/health`).
6. **보안·가드**: 전부 읽기 전용, 엄격한 입력 스키마 검증, 정제된 오류 메시지(스택 트레이스 비노출), 기본 레이트리밋 120회/분·읽기 타임아웃 15초·동시연결 64·본문 64KB 상한이 켜져 있습니다.
7. 상업 게시 전 각 공공데이터 원천의 이용허락범위(출처표시·재배포 조건)와 OSM ODbL 표시를 최종 확인하고 증빙을 보관합니다.
8. **GitLab 공개 미러**: <https://gitlab.com/cranbeldor1/kr-apt-school-mcp> — GitHub `main`과 같은 소스(README의 `학군`·`관리비미터`·`계산해봄`·`리틀리` 링크 포함).
9. **학군 pSEO ↔ MCP 딥링크**: `학군` pSEO 13,721쪽(2026-12-25 v2.2 빌드)과 MCP 응답을 양방향 연결했습니다. 응답의 각 단지 카드·상세 객체에 `url`·`region_url`·`dong_url`·`fee_meter_url`, 최상위에 `links`(추천 마법사·관리비미터·리틀리)가 포함되며, `학군` pSEO 페이지는 관리비미터·리틀리로 이어집니다.

---

*Snapshot v1.9.4 · API v1.2.1 · Built 2026-12-23. Reference data only — not an appraisal, ranking, or investment advice.*
