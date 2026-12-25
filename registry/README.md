# kr-apt-school-mcp — Registry · 마켓플레이스 등록 및 수익화 체크리스트

작성 2026-12-21 (v1.1.0) · 2026-12-25 스냅샷 v1.9.4·패키지 v1.2.0 갱신. **무료·비유료 배포 상태**입니다 — 결제·유료 과금 없이 공개 저장소·무료 원격 호스팅·ODbL 1.0 공개 offer·공식 MCP Registry 게시까지 마쳤습니다.

> **무료(비유료) 배포 기준**: 이 배포는 결제·유료 과금을 전혀 설정하지 않습니다. 아래 유료화(Apify Monetization·MCPize x402·RapidAPI 유료 플랜) 항목은 참고용 설계 문서이며, x402 유료 매니페스트(`mcpize.yaml`)는 패키지에 포함하지 않습니다.

## 0. 현재 상태

| 구분 | 상태 |
|---|---|
| Remote Streamable HTTP (MCP 2026-07-28 무상태 + legacy 병행) | **배포됨** — `https://kr-apt-school-mcp.onrender.com/mcp` (Render 무료 Docker Web Service, 싱가포르, `/healthz` 200) |
| 보안 하드닝(읽기 전용·입력검증·정제된 오류·레이트리밋·타임아웃·동시연결 상한) | 완료, 통합 테스트 166/166 통과 |
| 공개 GitHub 저장소 | `https://github.com/cranbeldor/kr-apt-school-mcp` (공개, 내부 문서 제외) |
| ODbL 1.0 공개 offer | `https://cranbeldor.github.io/kr-apt-school-mcp/odbl/osm_derived_fields.json.gz` (HTTP 200) — `/v1/sources`·ATTRIBUTION에 기재 |
| 공식 MCP Registry `server.json` | **게시 완료 — active** (`io.github.cranbeldor/kr-apt-school-mcp` 1.1.0 게시 2026-12-21T09:44:20Z · 1.2.0 재게시 대기). GitHub Actions OIDC 워크플로(`.github/workflows/publish-mcp-registry.yml`)로 게시 |
| Glama `glama.json` / Smithery `smithery.yaml` | Glama: 2026-12-21 제출, **검토 대기**(확인 메일 수신; 승인 후 Dockerfile 제출 단계). Smithery: 2026-10-31 프록시/호스팅 종료로 등록 불가 |
| Apify PPE `.actor/pay_per_event.json` | 선언만 포함 (Console Monetization 미설정 → 과금 없음) |
| MCPize 유료 템플릿 | 무료 배포에는 **미포함** (유료화 승인 시 `mcpize.yaml` 별도 작성) |
| 유료화·결제 | **미설정 (0원 · 비유료 배포)** |

검증 명령:

```bash
cd work/kr_public_mcp
python scripts/preflight_registry.py            # 구조 검증 + 준비 체크리스트 (자리표시자는 WARN)
python scripts/preflight_registry.py --strict   # 게시 게이트: 자리표시자 남아 있으면 FAIL
python scripts/preflight_registry.py --set-url https://<배포호스트>/mcp   # server.json remote URL 기입
```

## 1. 패키지 파일

| 파일 | 대상 | 내용 |
|---|---|---|
| `server.json` | 공식 MCP Registry | `name: io.github.cranbeldor/kr-apt-school-mcp`, `version: 1.2.0`, `description` 91자, `remotes[0] = {type: streamable-http, url: https://kr-apt-school-mcp.onrender.com/mcp}`, `_meta` publisher-provided(readOnly·datasetVersion·protocols·tools) |
| `glama.json` | Glama | `maintainers: ["cranbeldor"]` — 조직 소유 저장소가 아니어도 GitHub 계정으로 소유권 주장 가능 |
| `smithery.yaml` | Smithery | `runtime: container`, `startCommand.type: http`, **모든 항목 선택(optional)** `configSchema` 4개(레이트리밋·API키·허용 Origin·동시연결) → Smithery 채점의 config schema/optional 항목 충족 |
| `.actor/pay_per_event.json` | Apify Store | PPE 이벤트 3종 선언(`search-complex` $0.005, `get-complex-metrics` $0.01, `recommend-by-budget` $0.01). `list_regions` 무료 |
| `registry/mcpize.yaml` | MCPize | (무료 배포 미포함) 무료 배포에서는 유료 x402 템플릿을 넣지 않습니다 — 유료화 승인 시 별도 작성 |
| `scripts/preflight_registry.py` | 로컬 검증 | 위 파일 + README/llms.txt 정합성 검사, `--set-url`, `--strict` |

`server.json` 설명문은 Registry 스키마 제한(≤100자)을 지키며, `name`은 GitHub OAuth 인증 시 `io.github.<GitHub user>/...` 네임스페이스 규칙을 따릅니다. 원격(remotes) 전용 항목은 패키지 소유권 검증이 필요 없지만 **URL이 공개적으로 접근 가능해야** 합니다.

## 2. 호스팅 선택안 (배포 전 결정)

| 안 | 방법 | 장점 | 주의 |
|---|---|---|---|
| A. Apify Server Actor | 기존 `.actor` + `apify push`, Server 활성화(멀티테넌트, 1024MB, idle 300s) | 이미 준비된 패키지·과금(PPE) 연동 | 플랫폼 컴퓨트 비용이 개발자 계정에 계상됨 → Server Actor 단가·idle 설정 확인 필요 |
| B. Smithery 호스팅 컨테이너 | GitHub 저장소 연결 → `smithery.yaml`+`Dockerfile` 빌드, `PORT=8081` 주입 | HTTPS·호스팅 자동, 컨테이너가 `$PORT`/`/mcp` 지원하도록 수정 완료 | **GitHub 저장소 공개(또는 Smithery 연결) 필요** |
| C. MCPize Cloud | (유료화 단계) `mcpize.yaml` 작성 → `mcpize deploy` | HTTPS·호스팅·Stripe/x402 결제 대행, 개발자 80% | 유료 배포 · x402는 Base 지갑 필요, 국내 USDC 정산은 규제 그레이존 → 우선 구독 권장 |
| D. 자체 소형 인스턴스 + TLS 프록시 | 1GB RAM VPS + Caddy/Nginx, `python -m kr_apt_mcp serve` (RapidAPI와 공용 가능) | 고정비로 예측 가능, Apify 컴퓨트 비용 없음 | 서버 운영·인증서·재시작 관리 필요 |
| E. Cloudflare Tunnel(임시) | 로컬 서버를 Tunnel로 노출 | 시연용으로 가장 빠름 | 상시 운영용 아님. 정식 게시 전 A~D 권장 |

어느 안이든 `python scripts/preflight_registry.py --set-url https://<호스트>/mcp` → `--strict` 통과 후 등록을 진행합니다.
컨테이너 배포(Smithery·MCPize·Docker)는 `PORT` 환경변수만으로 서버 모드로 기동합니다(`main.py`가 `ACTOR_WEB_SERVER_PORT`/`ACTOR_STANDBY_PORT`/`PORT`를 인식).

## 3. 공식 MCP Registry (registry.modelcontextprotocol.io)

1. 배포 URL 확정 → `python scripts/preflight_registry.py --set-url https://<호스트>/mcp` → `--strict`로 FAIL 0 확인.
2. `mcp-publisher` 설치 후 GitHub 로그인(네임스페이스 `io.github.cranbeldor` 소유 증명).
3. 프로젝트 루트에서 `mcp-publisher publish` 실행(`server.json` 읽음).
4. 게시 후 원격 URL에서 `POST /mcp`로 `server/discover`(2026-07-28)와 legacy `initialize`가 모두 응답하는지 확인.
5. Glama는 게시된 Streamable HTTP 엔드포인트를 매시간 동기화합니다(별도 제출 불필요, 이후 소유권 주장).

## 4. Glama

- 방법 ①(저장소): GitHub 공개 저장소에 `Dockerfile`·`glama.json`·README 포함 → Glama "Add MCP Server"에 저장소 URL 제출. 자동 품질 검사(라이선스·보안 스캔·Docker 헬스 테스트: `initialize`/`tools/list` 응답) 후 공개. GitHub 로그인으로 소유권 주장(조직 소유면 `glama.json` maintainers 사용).
- 방법 ②(호스팅 커넥터): HTTPS `/mcp` 엔드포인트를 Connector로 제출(저장소 없이 가능). Registry 게시 시 자동 import됨.
- 등록 전 확인: `README.md`의 Tools 설명(4개 툴, read-only, 스냅샷 날짜)과 `tools/list` 설명이 일치하는지. Dockerfile은 python:3.12-slim, 비root, 무의존성으로 빌드 가능.

## 5. Smithery

- `smithery.yaml`은 **컨테이너 런타임** 기준입니다: `runtime: container`, `build.dockerfile`, `startCommand.type: http`, 전부 선택형인 `configSchema`.
- GitHub 저장소 연결(또는 Smithery CLI로 hosted URL 게시):
  ```bash
  npx @smithery/cli mcp publish "https://<호스트>/mcp" -n cranbeldor/kr-apt-school-mcp
  ```
- Smithery 크롤러 확인 항목: TCP/TLS, HTTP 응답, `initialize`, `tools/list`, 툴 스키마(name/description/inputSchema). 이 서버는 legacy `initialize`(2025-06-18 등)와 2026-07-28 `server/discover`를 모두 지원하며, `POST /mcp`는 `Content-Type: application/json`만 요구합니다.

## 6. Apify Store — Pay-Per-Event (개발자 80%)

**이벤트 선언(`.actor/pay_per_event.json`)**

| 이벤트 | 호출 시점 | 단가(USD) | 비고 |
|---|---|---|---|
| `search-complex` | 성공한 `search_complex` 1회 | 0.005 | 카드 반환, 페이지당 최대 25건 |
| `get-complex-metrics` | 성공한 `get_complex_metrics` 1회 | 0.01 | **Primary event** 권장 |
| `recommend-by-budget` | 성공한 `recommend_by_budget` 1회 | 0.01 | 최대 20행 |
| `list_regions` | 과금 없음 | 0 | 무료 디스커버리 |

**구조·체크리스트**
- [ ] 파일 위치: `.actor/pay_per_event.json` (루트에 두면 Apify가 인식하지 못함)
- [ ] Console → Actor → Publishing → Monetization 5단계: Pricing → Primary event(`get-complex-metrics`) → Default events(합성 이벤트 조정) → Additional events(위 3종) → Summary.
- [ ] **가격 변경은 미래 `startedAt` 필요**(즉시 반영 시 403) — 계정 결제 정보·세금 정보 먼저 완료.
- [ ] `Actor.charge` 호출은 `main.py`(SDK 경로)와 `charging.py`(REST 경로, `POST /v2/actor-runs/{runId}/charge`)에 구현됨. Server Actor 멀티테넌트는 `X-Actor-Request-ID` → `requestId`로 멱등성 확보.
- [ ] `/health`(또는 `/healthz`)의 `charging.failed`가 0인지 확인. 이벤트 미설정 시 요청은 실패하지 않고 1회 로그·카운트만 증가.
- [ ] `apify-actor-start` 합성 이벤트는 기본값 유지 또는 $0 (Server Actor 상시 기동 비용 고려).
- [ ] **먼저 `$0` 무료 게시**로 호출 로그·수요 검증 → 운영자 확인·근무 규정 검토 후 유료화.
- 정산: `profit = 0.8 × revenue − platform costs`. 무료 플랜 사용자는 수익 계산에서 제외(Apify가 해당 플랫폼 비용 부담), KYC·PayPal/Wise 정산.

**예상 수익 구조(가정: 전형적 에이전트 세션 = 검색 1 + 상세 2 + 정렬 1 = $0.035)**

| 월 세션 수 | 매출(USD) | 개발자 80% | 비고 |
|---|---|---|---|
| 300 | $10.50 | $8.40 | 초기 검증 구간 |
| 1,000 | $35.00 | $28.00 | 플랫폼 비용 전 |
| 5,000 | $175.00 | $140.00 | 플랫폼 컴퓨트 비용 차감 후 실수령 |
| 20,000 | $700.00 | $560.00 | 컴퓨트 비용·idle 튜닝 필요 |

## 7. MCPize — 80/20 (구독 또는 x402 호출당) — 유료화 단계 문서

> 이 무료 배포에는 MCPize 유료 매니페스트 파일이 포함되지 않습니다. 아래는 유료화를 승인한 뒤 작성할 `mcpize.yaml`의 구조 참고입니다.

**`mcpize.yaml` 구조(유료화 승인 시 작성)**

| 키 | 값 | 의미 |
|---|---|---|
| `version` / `name` | `1` / `kr-apt-school-mcp` | 매니페스트 스키마·서버 이름 |
| `runtime` / `entry` / `build.dockerfile` | `container` / `main.py` / `Dockerfile` | 기존 Dockerfile 재사용, `PORT`로 기동 |
| `startCommand.type` / `command` | `http` / `python main.py` | Streamable HTTP (`/mcp`) |
| `configSchema.source` | `code` | MCPize가 툴 자동 발견 |
| `pricing.protocol` / `network` / `asset` | `x402` / `base-sepolia` → `base` / `usdc` | 테스트넷 먼저 |
| `pricing.recipient` | `0xREPLACE_WITH_YOUR_BASE_WALLET_ADDRESS` | **사용자 지갑으로 교체** (MCPize는 수탁하지 않음) |
| `pricing.tools[]` | `search_complex` 0.01 · `get_complex_metrics` 0.02 · `recommend_by_budget` 0.02 | 0.01~100 USDC, 소수점 6자리까지. `list_regions` 무료 |

**구독(Stripe) 절차**
- [ ] MCPize 개발자 계정(이메일 인증) → Stripe Connect 연결 → 대시보드에서 플랜(월/연, 포함 호출량, 초과 요율) 설정.
- [ ] 결제 완료 시 개발자 몫 80%가 잔액에 적립, **$50 도달 시 Stripe Connect 계좌로 자동 이체**.
- [ ] 서버 코드는 `X-MCPize-Plan-ID` 헤더로 구독 플랜을 구분할 수 있음(현재 전 툴 동일 제공).

**x402 호출당 절차**
- [ ] 배포 승인 후 저장소 루트에 `mcpize.yaml` 작성 → 지갑 주소·네트워크 입력 → `npx mcpize doctor --manifest` → `npx mcpize deploy` → 대시보드에서 visibility public.
- [ ] `base-sepolia`에서 무료 테스트 USDC(`faucet.circle.com` 등)로 HTTP 402 → 결제 헤더 → 정상 응답 흐름 확인 후 `network: base`로 전환.
- [ ] **국내 시행 메모**: USDC 수취·정산은 디지털자산 법령 확정 전 규제 그레이존 → 우선 Stripe 구독으로 운영하고 x402는 해외 실험 수준으로만 검토.

**예상 수익 구조**

| 시나리오 | 월 매출 | 개발자 80% |
|---|---|---|
| 구독 $5 × 10명 | $50 | $40 |
| 구독 $9 × 25명 | $225 | $180 |
| x402 검색 1,000콜($0.01) | $10 | $8 |
| x402 혼합 세션 1,000건($0.035) | $35 | $28 |

## 8. 수익화 전 사용자 결정·확인 항목 (체크리스트)

- [ ] **호스팅 방식** (2장 A~E 중 선택) 및 도메인/URL
- [ ] **GitHub 저장소 공개 여부**: 공개 시 `data/*.json.gz` 전체 스냅샷 포함 여부(포함하면 유료 데이터 접근 근거 상실 → 코드만 공개 + 샘플 데이터 권장)
- [ ] **ODbL 1.0 이행**: ① OSM 파생 필드를 공공데이터로 교체 후 재빌드(원천 파이프라인 수정) 또는 ② OSM 유지 시 `odbl/osm_derived_fields.json.gz`를 공개 URL(저장소 등)에 게시하고 URL을 `ATTRIBUTION.md`·`/v1/sources`에 기재. **유료화 전 필수 결정**
- [ ] **공공데이터 이용허락범위 증빙**: K-apt·국토부 실거래·청약홈·교육청 학원 명부·유치원알리미의 상업적 재배포 조건을 포털 화면/PDF로 보관
- [ ] **운영자 정책 확인**: 유료화·수익 활동 전 운영자의 소속·계약상 의무(영리활동·이해충돌)를 확인. 확인 전에는 `$0` 무료 게시만
- [ ] **계정·정산**: Apify 결제/KYC/PayPal, MCPize Stripe Connect(또는 Base 지갑), RapidAPI PayPal은 사용자가 직접 로그인·연결
- [ ] **개인정보 비노출**: 공개 저장소·README·Actor 설명에 실명·소속·연락처·로컬 경로 없음(현재 패키지에서 제거됨). 내부 작업 메모·리뷰 문서는 공개 저장소에 넣지 않습니다(`.gitignore`·`.actorignore` 제외 규칙 참고)
- [ ] **세무**: 해외 플랫폼 수익(달러) 신고·환율·부가세 처리 사전 검토

## 9. 실행 순서 (사용자 확인 후)

1. 호스팅 배포 → HTTPS `POST /mcp` + `GET /healthz` 외부 확인
2. `python scripts/preflight_registry.py --set-url https://<호스트>/mcp` → `--strict` FAIL 0
3. 공식 MCP Registry 게시(`mcp-publisher`) → Glama 자동 동기화/소유권 주장
4. Smithery 저장소 연결 또는 CLI 게시
5. Apify `apify push` → Server 활성화 → `$0` 무료 게시 → 호출 로그 확인
6. (유료화 단계) MCPize 배포 → 필요 시 x402 `base-sepolia` 테스트
7. RapidAPI Provider Hub Import(원하면) → 플랜 등록
8. 운영자 정책·ODbL·이용허락 확인 후에만 유료 전환
