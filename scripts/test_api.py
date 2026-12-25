#!/usr/bin/env python3
"""Integration test suite for kr-apt-school-mcp.

Runs with the Python standard library only (no pytest needed):
    python scripts/test_api.py

Covers:
  A. Dataset integrity & snapshot validation against the source site's documented counts
  B. 5+ real tool queries via the library (search / metrics / recommend / regions)
  C. Argument validation & error handling
  D. Latency benchmark (warm queries must stay under 50 ms)
  E. CLI (python -m kr_apt_mcp ...)
  F. MCP stdio JSON-RPC 2.0 (initialize, tools/list, tools/call x4, error)
  G. REST + MCP Streamable HTTP + legacy HTTP/SSE over a real socket
  H. Apify Actor local input/output mode (main.py --args / stdin)
  I. openapi.yaml sanity (YAML parse, required paths/methods, schema presence)
  J. MCP 2026-07-28 stateless Streamable HTTP (dual-era)
  K. Security hardening & strict input validation
  L. Registry / marketplace package (server.json, Glama, Smithery, Apify PPE, free-only)
  M. pSEO deep links — 학군 (hakgun.pages.dev) ↔ MCP bidirectional links (19 checks)
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kr_apt_mcp.data import ApiError, Dataset  # noqa: E402
from kr_apt_mcp.schema import TOOL_NAMES, call_tool  # noqa: E402

RESULTS = []
FAILED = []


def check(name, cond, detail=""):
    RESULTS.append({"test": name, "ok": bool(cond), "detail": str(detail)[:500]})
    print(("  [PASS] " if cond else "  [FAIL] ") + name + (f" — {str(detail)[:200]}" if detail else ""))
    if not cond:
        FAILED.append(name)


def section(title):
    print("\n== " + title + " ==")


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _http_json(url, method="GET", body=None, headers=None, timeout=10):
    h = {"Accept": "application/json"}
    if body is not None:
        body = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            return r.status, json.loads(raw) if raw else None, dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = raw
        return e.code, parsed, dict(e.headers)


def _recv_http_all(sock, timeout=5):
    """Read one full HTTP response (headers + Content-Length body) from a raw socket."""
    sock.settimeout(timeout)
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
    head, sep, rest = data.partition(b"\r\n\r\n")
    length = 0
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            try:
                length = int(line.split(b":", 1)[1].strip())
            except ValueError:
                length = 0
    while len(rest) < length:
        try:
            chunk = sock.recv(4096)
        except (TimeoutError, socket.timeout, OSError):
            break
        if not chunk:
            break
        rest += chunk
    return (head + sep + rest).decode("utf-8", "replace")


def main():
    t_all = time.perf_counter()
    section("A. Dataset integrity")
    ds = Dataset()
    check("dataset loads 12,498 complexes", len(ds.items) == 12498, len(ds.items))
    check("93 regions", len(ds.regions) == 93, len(ds.regions))
    check("dataset version 1.9.4 / as of 2026-12-23", ds.meta.get("dataset_version") == "1.9.4" and ds.meta.get("data_as_of") == "2026-12-23", (ds.meta.get("dataset_version"), ds.meta.get("data_as_of")))
    check("no personal data marker", ds.meta_block().get("personal_data") == "none")
    check("attribution includes MOLIT/K-apt/schoolinfo/OSM", any("국토교통부" in a for a in ds.meta.get("attribution_required", [])) and any("K-apt" in a for a in ds.meta.get("attribution_required", [])) and any("학교알리미" in a for a in ds.meta.get("attribution_required", [])) and any("OpenStreetMap" in a for a in ds.meta.get("attribution_required", [])))
    # scan summary records for phone/email-like PII
    import re
    pii_hits = 0
    for it in ds.items[:2000]:
        s = json.dumps(it, ensure_ascii=False)
        if re.search(r"01[016789]-\d{3,4}-\d{4}", s) or re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", s):
            pii_hits += 1
    check("no phone/email patterns in 2,000 sampled summary records", pii_hits == 0, pii_hits)
    check("summary scoring counts match source site v2.2 (5-axis 11,666)", sum(1 for x in ds.items if not x["coord_approx"] and x["scores"]["balance"] is not None) == 11666)
    # detail lazy load
    d = ds.details()
    check("details load 12,498 records", len(d) == 12498, len(d))
    check("every summary has a detail key", all(x["id"] in d for x in ds.items))

    section("B. Real tool queries (library)")
    # Q1 search by name (limit cap 25; paginate with offset)
    r1 = ds.search_complex(q="중흥", limit=25)
    r1b = ds.search_complex(q="중흥", limit=25, offset=25)
    r1c = ds.search_complex(q="중흥", limit=25, offset=50)
    names = [x["name"] for x in r1["results"] + r1b["results"] + r1c["results"]]
    check("Q1 search_complex(q=중흥) finds 65 and includes 검단중흥S-클래스에듀파크 (paginated 25+25+15)", r1["total"] == 65 and len(names) == 65 and any("검단중흥" in n for n in names), f"total={r1['total']}")
    check("Q1 pagination fields (limit 25 max, has_more)", r1["count"] == 25 and r1["has_more"] is True and r1b["count"] == 25 and r1b["has_more"] is True and r1c["count"] == 15 and r1c["has_more"] is False)
    # Q2 search with region + budget + sort
    r2 = ds.search_complex(region="부평구", budget_max_eok=5, sort="balance", limit=5)
    ok2 = r2["total"] > 0 and all(x["region_label"] == "부평구" and x["price_84m2_eok"] is not None and x["price_84m2_eok"] <= 5 for x in r2["results"])
    vals = [x["scores"]["balance"] for x in r2["results"]]
    check("Q2 search_complex(region=부평구, budget_max_eok=5, sort=balance) returns sorted matches", ok2 and vals == sorted(vals, reverse=True), f"total={r2['total']} top={[(x['name'], x['price_84m2_eok'], x['scores']['balance']) for x in r2['results'][:3]]}")
    # Q3 metrics by id
    r3 = ds.get_complex_metrics(id="bp-101")
    c3 = r3["complex"]
    check("Q3 get_complex_metrics(id=bp-101) 더샵부평센트럴시티 core metrics", c3["name"] == "더샵부평센트럴시티" and c3["price"]["sale_median_3m_eok"] == 4.69 and c3["maintenance"]["common_maint_fee_84m2_krw"] == 72532 and c3["school"]["assigned_elem"] == "인천하정초등학교", (c3["name"], c3["price"]["sale_median_3m_eok"], c3["maintenance"]["common_maint_fee_84m2_krw"]))
    check("Q3 includes scores and source meta", all(k in c3["scores"] for k in ("school", "care", "transit", "life", "housing", "balance", "profile")) and r3["meta"]["data_as_of"] == "2026-12-23")
    ms = c3["price"]["monthly_price_per_pyeong_series_10k_krw"]
    check("Q3 monthly series has 12 month labels + latest_sale_ym derived", isinstance(ms, list) and len(ms) == 12 and ms[0]["month"] == "2026-01" and ms[-1]["month"] == "2026-12" and c3["price"]["latest_sale_ym"] == "2026-12" and c3["price"]["latest_sale_eok"] == 4.5, (ms[0], c3["price"]["latest_sale_ym"]))
    check("Q3 renamed students_per_teacher + readable maintenance breakdown", "assigned_elem_students_per_teacher" in c3["school"] and "assigned_elem_teacher_per_student" not in c3["school"] and ("labor_krw" in c3["maintenance"]["breakdown_krw"] or not c3["maintenance"]["breakdown_krw"]) and "ofcrk" not in c3["maintenance"]["breakdown_krw"], list(c3["maintenance"]["breakdown_krw"].keys()))
    check("Q3 school notes + road_address present", bool(c3["school"].get("note")) and bool(c3.get("road_address")), str(c3.get("road_address"))[:40])
    check("Q3 Incheon HIRA pediatric/pharmacy indicators null + data_quality flag", c3["life"]["pediatric_clinic_1km"] is None and c3["life"]["pharmacy_1km"] is None and c3["life"]["pediatric_clinic_dist_m"] is None and isinstance(c3.get("data_quality"), dict) and "hospital_dist_m" in c3["life"], c3.get("data_quality"))
    incheon_bad = sum(1 for x in ds.items if x["sido"] == "인천광역시" and (x["life"]["pediatric_clinic_1km"] is not None or x["life"]["pharmacy_1km"] is not None))
    seoul_ok = ds.get_complex_metrics(id="bp-101")["complex"]["scores"]["life"] is not None
    check("Q3 all Incheon summary records null HIRA pediatric/pharmacy", incheon_bad == 0 and seoul_ok, incheon_bad)
    seoul_item = next(x for x in ds.items if x["sido"] == "서울특별시" and x["life"]["pharmacy_1km"] is not None)
    check("Q3 Seoul/Gyeonggi retain HIRA pediatric/pharmacy indicators", seoul_item["life"]["pharmacy_1km"] is not None)
    # Q4 metrics by kapt code
    r4 = ds.get_complex_metrics(kapt_code="A44080402")
    check("Q4 get_complex_metrics(kapt_code=A44080402) -> 동진맨션", r4["complex"]["name"] == "동진맨션" and r4["complex"]["kapt_code"] == "A44080402", r4["complex"]["name"])
    # Q5 recommend by budget + school weight
    r5 = ds.recommend_by_budget(sido="인천광역시", budget_eok=5, age_profile="elem", school_weight=0.5, limit=10)
    finals = [x["score_breakdown"]["final_score"] for x in r5["results"]]
    ok5 = r5["total_candidates"] == 587 and len(r5["results"]) == 10 and finals == sorted(finals, reverse=True) and [x["order"] for x in r5["results"]] == list(range(1, 11))
    check("Q5 recommend_by_budget(인천, 5억, elem, school_weight=0.5) -> 587 candidates, sorted top 10 (order + score_breakdown)", ok5, f"total={r5['total_candidates']} finals={finals[:5]}")
    check("Q5 weights_used exposes readable field names (not internal codes)", all(k not in ("ae", "epc", "acad3", "ac3") for k in r5["scoring"]["weights_used"]["weights"]), list(r5["scoring"]["weights_used"]["weights"].keys()))
    r5b = ds.recommend_by_budget(sido="인천광역시", budget_eok=5, age_profile="elem", school_weight=0.5, min_households=500, built_after=2000, limit=5)
    check("Q5b recommend filters min_households/built_after reduce candidates & report filtered_out", r5b["total_candidates"] < 587 and r5b["excluded"].get("filtered_out", 0) > 0 and all(x["households"] >= 500 and x["built_year"] >= 2000 for x in r5b["results"]), (r5b["total_candidates"], r5b["excluded"]))
    # Q6 recommend custom weights + age profile high
    r6 = ds.recommend_by_budget(sido="서울특별시", budget_eok=10, age_profile="high", limit=5)
    check("Q6 recommend_by_budget(서울, 10억, high) -> 584 candidates, 5 sorted results", r6["total_candidates"] == 584 and len(r6["results"]) == 5 and [x["score_breakdown"]["final_score"] for x in r6["results"]] == sorted([x["score_breakdown"]["final_score"] for x in r6["results"]], reverse=True), r6["total_candidates"])
    r6b = ds.recommend_by_budget(sido="경기도", budget_eok=7, weights={"school": 0.5, "transit": 0.3, "housing": 0.2}, limit=5)
    check("Q6b custom axis weights works", r6b["count"] == 5 and r6b["scoring"]["weights_used"]["normalized"]["school"] == 0.5, r6b["scoring"]["weights_used"])
    errs_cap = []
    try:
        ds.search_complex(limit=100)
    except ApiError as e:
        errs_cap.append(e.code)
    try:
        ds.recommend_by_budget(limit=50)
    except ApiError as e:
        errs_cap.append(e.code)
    try:
        ds.search_complex(offset=300)
    except ApiError as e:
        errs_cap.append(e.code)
    try:
        ds.recommend_by_budget(offset=101)
    except ApiError as e:
        errs_cap.append(e.code)
    check("limit caps (search 25, recommend 20) and offset caps (250, 100) enforced", errs_cap == ["INVALID_ARGUMENT"] * 4, errs_cap)
    # Q7 regions
    r7 = ds.list_regions(sido="인천광역시")
    check("Q7 list_regions(인천광역시) -> 10 regions incl. 부평구 215", r7["count"] == 10 and any(x["region_id"] == "bp" and x["complexes"] == 215 for x in r7["results"]))
    ic_card = ds.search_complex(region="bp", q="더샵부평", limit=1)["results"][0]
    gg_card = ds.search_complex(q="중흥", limit=1)["results"][0]
    check("Q7b cards carry data_quality flag for Incheon only", ic_card.get("data_quality", {}).get("incheon_hira_amenities") is True and "data_quality" not in gg_card, (ic_card.get("id"), gg_card.get("id")))
    # Snapshot counts matching source site v2.2 (dataset v1.9.4)
    combos = [({}, 11666), ({"sido": "서울특별시", "budget_eok": 10}, 583), ({"sido": "경기도", "budget_eok": 7}, 2542), ({"sido": "인천광역시", "budget_eok": 5}, 584), ({"sido": "인천광역시", "budget_eok": 5, "region": "bp"}, 106), ({"sido": "서울특별시"}, 3347)]
    counts = []
    for kw, exp in combos:
        got = ds.recommend_by_budget(age_profile="plan", limit=1, **kw)["total_candidates"]
        counts.append((got, exp))
    check("recommend plan-profile counts match site v2.2 figures (6 combos)", all(g == e for g, e in counts), counts)

    section("C. Validation & errors")
    errs = {}
    try:
        ds.get_complex_metrics(id="does-not-exist")
    except ApiError as e:
        errs["not_found"] = (e.code, e.status)
    try:
        ds.search_complex(budget_max_eok=-1)
    except ApiError as e:
        errs["bad_budget"] = (e.code, e.status)
    try:
        ds.search_complex(sort="nope")
    except ApiError as e:
        errs["bad_sort"] = (e.code, e.status)
    try:
        ds.get_complex_metrics()
    except ApiError as e:
        errs["missing_arg"] = (e.code, e.status)
    try:
        ds.get_complex_metrics(name="중흥")
    except ApiError as e:
        errs["ambiguous"] = (e.code, e.status, len(e.details.get("candidates", [])))
    try:
        ds.search_complex(sido="제주")
    except ApiError as e:
        errs["bad_sido"] = (e.code, e.status)
    try:
        ds.recommend_by_budget(age_profile="college")
    except ApiError as e:
        errs["bad_profile"] = (e.code, e.status)
    try:
        call_tool(ds, "no_such_tool", {})
    except ApiError as e:
        errs["unknown_tool"] = (e.code, e.status)
    check("NOT_FOUND 404 for unknown complex", errs.get("not_found") == ("NOT_FOUND", 404), errs.get("not_found"))
    check("INVALID_ARGUMENT 400 for bad budget/sort/sido/profile/missing", all(errs.get(k, (None,))[0] == "INVALID_ARGUMENT" for k in ("bad_budget", "bad_sort", "missing_arg", "bad_sido", "bad_profile")), errs)
    check("AMBIGUOUS_MATCH lists candidate ids", errs.get("ambiguous", (None, None, 0))[0] == "AMBIGUOUS_MATCH" and errs.get("ambiguous", (0, 0, 0))[2] > 0, errs.get("ambiguous"))
    check("UNKNOWN_TOOL error from dispatcher", errs.get("unknown_tool") == ("UNKNOWN_TOOL", 400), errs.get("unknown_tool"))

    section("D. Latency (warm)")
    lat_search = []
    lat_metrics = []
    lat_rec = []
    for i in range(60):
        t0 = time.perf_counter()
        ds.search_complex(region="부평구", budget_max_eok=5, sort="balance", limit=10)
        lat_search.append((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        ds.recommend_by_budget(sido="인천광역시", budget_eok=5, age_profile="elem", school_weight=0.5, limit=10)
        lat_rec.append((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        ds.get_complex_metrics(id="bp-101")
        lat_metrics.append((time.perf_counter() - t0) * 1000)
    def stats(a):
        a = sorted(a)
        return {"mean_ms": round(sum(a) / len(a), 2), "p95_ms": round(a[int(len(a) * 0.95) - 1], 2), "max_ms": round(a[-1], 2)}
    bench = {"search": stats(lat_search), "recommend": stats(lat_rec), "metrics": stats(lat_metrics), "index_load_ms": ds.load_ms, "details_load_ms": getattr(ds, "details_load_ms", None)}
    print("  benchmark:", json.dumps(bench))
    check("all warm queries < 50 ms (p95 & max)", bench["search"]["max_ms"] < 50 and bench["recommend"]["max_ms"] < 50 and bench["metrics"]["max_ms"] < 50, bench)

    section("E. CLI")
    def run_cli(args, timeout=30):
        p = subprocess.run([sys.executable, "-m", "kr_apt_mcp", *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    rc, out, err = run_cli(["search", "--q", "중흥", "--limit", "2", "--compact"])
    ok_cli = rc == 0 and json.loads(out)["total"] == 65 and len(json.loads(out)["results"]) == 2
    check("CLI search --q 중흥 --limit 2", ok_cli, (rc, err[:200]))
    rc, out, err = run_cli(["metrics", "--id", "bp-101", "--compact"])
    check("CLI metrics --id bp-101", rc == 0 and json.loads(out)["complex"]["id"] == "bp-101")
    rc, out, err = run_cli(["recommend", "--budget", "5", "--sido", "인천광역시", "--profile", "elem", "--school-weight", "0.5", "--limit", "3", "--compact"])
    d_out = json.loads(out) if rc == 0 else {}
    check("CLI recommend --budget 5 --sido 인천광역시 --profile elem --school-weight 0.5", rc == 0 and d_out.get("total_candidates") == 587 and len(d_out.get("results", [])) == 3)
    rc, out, err = run_cli(["regions", "--sido", "경기도", "--compact"])
    check("CLI regions --sido 경기도", rc == 0 and json.loads(out)["count"] == 47)
    rc, out, err = run_cli(["metrics", "--id", "nope", "--compact"])
    check("CLI returns JSON error with exit code 1", rc == 1 and json.loads(out)["error"]["code"] == "NOT_FOUND")

    section("F. MCP stdio")
    proc = subprocess.Popen([sys.executable, "-m", "kr_apt_mcp", "mcp"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    def mcp_send(obj):
        proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        return json.loads(line)
    try:
        init = mcp_send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}})
        check("MCP initialize returns serverInfo & tools capability", init.get("result", {}).get("serverInfo", {}).get("name") == "kr-apt-school-mcp" and "tools" in init.get("result", {}).get("capabilities", {}), init.get("result", {}).get("serverInfo"))
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()
        tl = mcp_send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = tl.get("result", {}).get("tools", [])
        check("MCP tools/list exposes 4 tools with inputSchema + outputSchema", [t["name"] for t in tools] == list(TOOL_NAMES) and all("inputSchema" in t and t.get("outputSchema", {}).get("type") == "object" for t in tools), [t["name"] for t in tools])
        tc1 = mcp_send({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search_complex", "arguments": {"q": "중흥", "limit": 3}}})
        res1 = tc1.get("result", {})
        check("MCP tools/call search_complex returns isError=false + JSON text + structuredContent", res1.get("isError") is False and json.loads(res1["content"][0]["text"])["total"] == 65 and res1["structuredContent"]["count"] == 3)
        tc2 = mcp_send({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_complex_metrics", "arguments": {"id": "bp-101"}}})
        check("MCP tools/call get_complex_metrics", tc2.get("result", {}).get("isError") is False and tc2["result"]["structuredContent"]["complex"]["name"] == "더샵부평센트럴시티")
        tc3 = mcp_send({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "recommend_by_budget", "arguments": {"sido": "인천광역시", "budget_eok": 5, "age_profile": "mid", "school_weight": 0.4, "limit": 3}}})
        check("MCP tools/call recommend_by_budget", tc3.get("result", {}).get("isError") is False and len(tc3["result"]["structuredContent"]["results"]) == 3 and "order" in tc3["result"]["structuredContent"]["results"][0])
        tc4 = mcp_send({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "list_regions", "arguments": {}}})
        check("MCP tools/call list_regions", tc4.get("result", {}).get("isError") is False and tc4["result"]["structuredContent"]["count"] == 93)
        tc5 = mcp_send({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "search_complex", "arguments": {"budget_max_eok": -5}}})
        tc5_res = tc5.get("result", {})
        tc5_text = json.loads(tc5_res["content"][0]["text"]) if tc5_res.get("content") else {}
        check("MCP tools/call error returns isError=true, text error, no structuredContent (outputSchema-safe)", tc5_res.get("isError") is True and "structuredContent" not in tc5_res and tc5_text.get("error", {}).get("code") == "INVALID_ARGUMENT", tc5_res.get("isError"))
        tc6 = mcp_send({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}})
        check("MCP unknown tool -> JSON-RPC error -32602", tc6.get("error", {}).get("code") == -32602, tc6.get("error"))
        ping = mcp_send({"jsonrpc": "2.0", "id": 8, "method": "ping"})
        check("MCP ping", ping.get("result") == {})
        rl = mcp_send({"jsonrpc": "2.0", "id": 9, "method": "resources/read", "params": {"uri": "kr-apt://meta"}})
        check("MCP resources/read kr-apt://meta", "contents" in rl.get("result", {}) and json.loads(rl["result"]["contents"][0]["text"])["product"] == "kr-apt-school-mcp")
    finally:
        proc.stdin.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    section("G. HTTP server (REST + MCP streamable HTTP + legacy SSE)")
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    srv = subprocess.Popen([sys.executable, "-m", "kr_apt_mcp", "serve", "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        ready = False
        for _ in range(100):
            try:
                st, body, _ = _http_json(base + "/health", timeout=0.5)
                if st == 200 and body.get("ok"):
                    ready = True
                    break
            except Exception:
                time.sleep(0.1)
        check("server /health ready", ready, body if ready else "not ready")
        st, h, hdrs = _http_json(base + "/v1/search_complex?" + urllib.parse.urlencode({"q": "중흥", "limit": 3}))
        check("GET /v1/search_complex q=중흥", st == 200 and h["total"] == 65 and len(h["results"]) == 3, h.get("total"))
        check("CORS header + X-Elapsed-Ms present", hdrs.get("Access-Control-Allow-Origin") == "*" and float(hdrs.get("X-Elapsed-Ms", "999")) < 500, hdrs.get("X-Elapsed-Ms"))
        st, h, _ = _http_json(base + "/v1/complex/bp-101")
        check("GET /v1/complex/bp-101", st == 200 and h["complex"]["name"] == "더샵부평센트럴시티")
        st, h, _ = _http_json(base + "/v1/recommend_by_budget", "POST", {"sido": "인천광역시", "budget_eok": "5", "age_profile": "elem", "school_weight": "0.5", "limit": 3})
        check("POST /v1/recommend_by_budget (string numbers accepted)", st == 200 and h["total_candidates"] == 587 and len(h["results"]) == 3)
        st, h, _ = _http_json(base + "/v1/regions?sido=" + urllib.parse.quote("서울특별시"))
        check("GET /v1/regions? sido=서울특별시 -> 25", st == 200 and h["count"] == 25)
        st, h, _ = _http_json(base + "/v1/meta")
        check("GET /v1/meta public metadata", st == 200 and h["coverage"]["complexes_total"] == 12498 and "field_dictionary" in h)
        st, h, _ = _http_json(base + "/v1/search_complex?sort=nope")
        check("GET bad sort -> HTTP 400 JSON error", st == 400 and h["error"]["code"] == "INVALID_ARGUMENT", st)
        st, h, _ = _http_json(base + "/v1/complex/does-not-exist")
        check("GET unknown complex -> HTTP 404 JSON error", st == 404 and h["error"]["code"] == "NOT_FOUND", st)
        # openapi & llms served
        with urllib.request.urlopen(base + "/openapi.yaml", timeout=5) as r:
            oa = r.read().decode("utf-8")
        check("GET /openapi.yaml served (OpenAPI 3.0)", r.status == 200 and "openapi: 3.0" in oa and "/v1/search_complex" in oa, len(oa))
        # streamable HTTP /mcp JSON
        st, h, _ = _http_json(base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "http-test", "version": "0"}}})
        check("POST /mcp initialize (JSON response)", st == 200 and h["result"]["protocolVersion"] == "2025-03-26", h.get("result", {}).get("protocolVersion"))
        st, h, _ = _http_json(base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "search_complex", "arguments": {"q": "래미안", "sido": "서울특별시", "limit": 2}}})
        check("POST /mcp tools/call search_complex", st == 200 and h["result"]["isError"] is False and len(h["result"]["structuredContent"]["results"]) == 2)
        st, h, _ = _http_json(base + "/v1/search_complex?limit=100")
        check("GET limit > 25 rejected (anti-dump cap)", st == 400 and h["error"]["code"] == "INVALID_ARGUMENT", st)
        st, h, _ = _http_json(base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 3, "method": "ping"}, headers={"Origin": "http://evil.example"})
        check("POST /mcp rejects cross-origin Origin (DNS rebinding protection)", st == 403, st)
        st, h, _ = _http_json(base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 3, "method": "ping"}, headers={"Origin": base})
        check("POST /mcp accepts same-host Origin", st == 200 and h.get("result") == {}, st)
        try:
            urllib.request.urlopen(urllib.request.Request(base + "/mcp", headers={"Accept": "application/json"}), timeout=5)
            st_get_mcp = 200
        except urllib.error.HTTPError as he:
            st_get_mcp = he.code
        check("GET /mcp without SSE Accept returns 405", st_get_mcp == 405, st_get_mcp)
        req = urllib.request.Request(base + "/mcp", method="DELETE")
        with urllib.request.urlopen(req, timeout=5) as r:
            st_del = r.status
        check("DELETE /mcp returns 204 (stateless session termination)", st_del == 204, st_del)
        st, h, _ = _http_json(base + "/health")
        check("/health exposes charging stats", st == 200 and "charging" in h and "failed" in h["charging"], h.get("charging"))
        # auth-protected instance (api key OR RapidAPI proxy secret; no bypass via arbitrary x-rapidapi-key)
        port2 = _free_port()
        base2 = f"http://127.0.0.1:{port2}"
        srv2 = subprocess.Popen([sys.executable, "-m", "kr_apt_mcp", "serve", "--host", "127.0.0.1", "--port", str(port2), "--api-key", "secret123", "--rapidapi-proxy-secret", "rsecret", "--rapidapi-daily-per-user", "2"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            for _ in range(100):
                try:
                    st2, _, _ = _http_json(base2 + "/health", timeout=0.5)
                    if st2 in (200, 401):
                        break
                except Exception:
                    time.sleep(0.1)
            st, _, _ = _http_json(base2 + "/v1/regions")
            check("auth server rejects missing credentials (401)", st == 401, st)
            st, _, _ = _http_json(base2 + "/v1/regions", headers={"x-rapidapi-key": "anything"})
            check("arbitrary x-rapidapi-key does NOT bypass auth", st == 401, st)
            st, _, _ = _http_json(base2 + "/v1/regions", headers={"x-api-key": "secret123"})
            check("valid x-api-key succeeds", st == 200, st)
            st, _, _ = _http_json(base2 + "/v1/regions", headers={"X-RapidAPI-Proxy-Secret": "rsecret"})
            check("valid X-RapidAPI-Proxy-Secret succeeds", st == 200, st)
            st, _, _ = _http_json(base2 + "/v1/regions", headers={"X-RapidAPI-Proxy-Secret": "wrong"})
            check("wrong X-RapidAPI-Proxy-Secret rejected", st == 401, st)
            h_alice = {"x-api-key": "secret123", "X-RapidAPI-User": "alice"}
            st1, _, _ = _http_json(base2 + "/v1/regions", headers=h_alice)
            st2, _, _ = _http_json(base2 + "/v1/regions", headers=h_alice)
            st3, h3, _ = _http_json(base2 + "/v1/regions", headers=h_alice)
            check("RapidAPI per-user daily quota blocks after cap (429)", st1 == 200 and st2 == 200 and st3 == 429 and h3["error"]["code"] == "RATE_LIMITED", (st1, st2, st3))
            st4, _, _ = _http_json(base2 + "/v1/regions", headers={"x-api-key": "secret123", "X-RapidAPI-User": "bob"})
            check("RapidAPI daily quota is per user (bob unaffected)", st4 == 200, st4)
        finally:
            srv2.terminate()
            try:
                srv2.wait(timeout=5)
            except subprocess.TimeoutExpired:
                srv2.kill()
        # legacy SSE transport
        sse_ok = {"value": False}
        sse_err = []
        def sse_client():
            try:
                req = urllib.request.Request(base + "/sse", headers={"Accept": "text/event-stream"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    session_id = None
                    for line in resp:
                        text = line.decode("utf-8").rstrip("\n")
                        if text.startswith("data: /messages?sessionId="):
                            session_id = text.split("sessionId=")[1]
                            break
                    if not session_id:
                        sse_err.append("no endpoint event")
                        return
                    msg = {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "list_regions", "arguments": {"sido": "인천광역시"}}}
                    req2 = urllib.request.Request(base + "/messages?sessionId=" + session_id, data=json.dumps(msg).encode(), headers={"Content-Type": "application/json"}, method="POST")
                    with urllib.request.urlopen(req2, timeout=5) as r2:
                        if r2.status != 202:
                            sse_err.append("bad status " + str(r2.status))
                    for line in resp:
                        text = line.decode("utf-8").rstrip("\n")
                        if text.startswith("data: "):
                            data = json.loads(text[6:])
                            if data.get("id") == 11:
                                sse_ok["value"] = data["result"]["isError"] is False and data["result"]["structuredContent"]["count"] == 10
                                break
            except Exception as e:
                sse_err.append(repr(e))
        th = threading.Thread(target=sse_client, daemon=True)
        th.start()
        th.join(timeout=12)
        check("Legacy MCP HTTP+SSE /sse + /messages round-trip", sse_ok["value"], sse_err)
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv.kill()

    section("H. Apify Actor local input/output mode")
    p = subprocess.run([sys.executable, "main.py", "--args", json.dumps({"tool": "recommend_by_budget", "budget_eok": 5, "sido": "인천광역시", "age_profile": "elem", "school_weight": 0.5, "limit": 3})], cwd=ROOT, capture_output=True, text=True, timeout=30)
    try:
        out = json.loads(p.stdout)
    except Exception:
        out = {}
    check("main.py --args recommend_by_budget works", p.returncode == 0 and out.get("ok") is True and out.get("total_candidates") == 587 and len(out.get("results", [])) == 3, p.stderr[:300])
    p2 = subprocess.run([sys.executable, "main.py"], cwd=ROOT, input=json.dumps({"tool": "search_complex", "q": "중흥", "limit": 1, "args": None}), capture_output=True, text=True, timeout=30)
    try:
        out2 = json.loads(p2.stdout)
    except Exception:
        out2 = {}
    check("main.py stdin input works", p2.returncode == 0 and out2.get("ok") is True and out2.get("total") == 65, p2.stderr[:300])
    p3 = subprocess.run([sys.executable, "main.py", "--args", json.dumps({"tool": "get_complex_metrics", "id": "nope"})], cwd=ROOT, capture_output=True, text=True, timeout=30)
    check("main.py invalid id returns ok=false exit 1", p3.returncode == 1 and json.loads(p3.stdout)["error"]["code"] == "NOT_FOUND")

    section("I. OpenAPI 3.0 sanity")
    try:
        import yaml
        with open(os.path.join(ROOT, "openapi.yaml"), encoding="utf-8") as f:
            oas = yaml.safe_load(f)
        paths = oas.get("paths", {})
        need = ["/v1/search_complex", "/v1/complex/{id}", "/v1/get_complex_metrics", "/v1/recommend_by_budget", "/v1/regions", "/v1/meta", "/health"]
        methods_ok = all(p in paths for p in need) and "get" in paths["/v1/search_complex"] and "post" in paths["/v1/search_complex"] and "post" in paths["/v1/recommend_by_budget"]
        check("OpenAPI is 3.0.x with all required paths & methods", str(oas.get("openapi", "")).startswith("3.0") and methods_ok, list(paths.keys()))
        schemas = oas.get("components", {}).get("schemas", {})
        check("OpenAPI component schemas present", all(k in schemas for k in ("Meta", "ComplexCard", "ComplexMetrics", "RecommendResult", "ErrorResponse")))
        check("OpenAPI includes RapidAPI header security + server variables", "x-rapidapi-key" in json.dumps(oas) and "servers" in oas)
    except Exception as e:
        check("OpenAPI parse", False, repr(e))

    # =====================================================================================
    section("J. MCP 2026-07-28 stateless Streamable HTTP (dual-era)")
    # =====================================================================================
    port3 = _free_port()
    base3 = f"http://127.0.0.1:{port3}"
    srv3 = subprocess.Popen([sys.executable, "-m", "kr_apt_mcp", "serve", "--host", "127.0.0.1", "--port", str(port3)], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        ready3 = False
        body3 = {}
        for _ in range(100):
            try:
                st, body3, _ = _http_json(base3 + "/healthz", timeout=0.5)
                if st == 200 and body3.get("ok"):
                    ready3 = True
                    break
            except Exception:
                time.sleep(0.1)
        check("/healthz ready (alias of /health)", ready3 and body3.get("product") == "kr-apt-school-mcp" and body3.get("version") == "1.2.1" and body3.get("complexes") == 12498, body3.get("version"))
        st, _, hdrs3 = _http_json(base3 + "/healthz")
        check("security headers + Server banner without Python version + default rate-limit headers",
              hdrs3.get("X-Content-Type-Options") == "nosniff" and hdrs3.get("Referrer-Policy") == "no-referrer"
              and hdrs3.get("Server") == "kr-apt-school-mcp/1.2.1" and hdrs3.get("X-RateLimit-Limit") == "120" and hdrs3.get("X-RateLimit-Remaining") is not None,
              (hdrs3.get("Server"), hdrs3.get("X-RateLimit-Limit")))

        def modern_meta():
            return {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                    "io.modelcontextprotocol/clientInfo": {"name": "test-suite", "version": "1.0"},
                    "io.modelcontextprotocol/clientCapabilities": {}}

        def modern_post(method, body, extra=None, accept="application/json"):
            h = {"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method, "Accept": accept}
            h.update(extra or {})
            return _http_json(base3 + "/mcp", "POST", body, headers=h)

        meta = modern_meta()
        st, disc, hdrs = modern_post("server/discover", {"jsonrpc": "2.0", "id": 101, "method": "server/discover", "params": {"_meta": meta}})
        dr = (disc or {}).get("result", {})
        check("modern server/discover: resultType=complete, supportedVersions[0]=2026-07-28, capabilities, _meta.serverInfo, ttlMs/cacheScope",
              st == 200 and dr.get("resultType") == "complete" and (dr.get("supportedVersions") or [None])[0] == "2026-07-28"
              and "tools" in dr.get("capabilities", {}) and dr.get("capabilities", {}).get("resources", {}).get("subscribe") is False
              and dr.get("_meta", {}).get("io.modelcontextprotocol/serverInfo", {}).get("name") == "kr-apt-school-mcp"
              and dr.get("ttlMs", -1) >= 0 and dr.get("cacheScope") == "public", dr.get("supportedVersions"))
        check("modern responses never issue Mcp-Session-Id", "Mcp-Session-Id" not in hdrs, hdrs.get("Mcp-Session-Id"))

        st, tl, _ = modern_post("tools/list", {"jsonrpc": "2.0", "id": 102, "method": "tools/list", "params": {"_meta": meta}})
        tr = (tl or {}).get("result", {})
        tools_m = tr.get("tools", [])
        check("modern tools/list: 4 tools, resultType, ttlMs, all readOnlyHint=true, additionalProperties=false",
              st == 200 and tr.get("resultType") == "complete" and [t["name"] for t in tools_m] == list(TOOL_NAMES)
              and all(t.get("annotations", {}).get("readOnlyHint") is True and t["inputSchema"].get("additionalProperties") is False for t in tools_m)
              and tr.get("ttlMs") == 3600000 and tr.get("cacheScope") == "public", [t["name"] for t in tools_m])

        st, tc, _ = modern_post("tools/call", {"jsonrpc": "2.0", "id": 103, "method": "tools/call", "params": {"name": "search_complex", "arguments": {"q": "중흥", "limit": 2}, "_meta": meta}}, {"Mcp-Name": "search_complex"})
        tr = (tc or {}).get("result", {})
        check("modern tools/call search_complex: resultType complete, serverInfo, isError=false, total 65",
              st == 200 and tr.get("resultType") == "complete" and tr.get("isError") is False
              and tr.get("_meta", {}).get("io.modelcontextprotocol/serverInfo", {}).get("version") == "1.2.1"
              and tr.get("structuredContent", {}).get("total") == 65 and len(tr.get("structuredContent", {}).get("results", [])) == 2, st)
        st, tc2, _ = modern_post("tools/call", {"jsonrpc": "2.0", "id": 104, "method": "tools/call", "params": {"name": "get_complex_metrics", "arguments": {"id": "bp-101"}, "_meta": meta}}, {"Mcp-Name": "get_complex_metrics"})
        check("modern tools/call get_complex_metrics", st == 200 and tc2["result"]["isError"] is False and tc2["result"]["structuredContent"]["complex"]["name"] == "더샵부평센트럴시티", st)
        st, tc3, _ = modern_post("tools/call", {"jsonrpc": "2.0", "id": 105, "method": "tools/call", "params": {"name": "recommend_by_budget", "arguments": {"sido": "인천광역시", "budget_eok": 5, "age_profile": "elem", "school_weight": 0.5, "limit": 3}, "_meta": meta}}, {"Mcp-Name": "recommend_by_budget"})
        check("modern tools/call recommend_by_budget", st == 200 and tc3["result"]["isError"] is False and tc3["result"]["structuredContent"]["total_candidates"] == 587, st)

        # tool error in modern mode: isError result still carries resultType + serverInfo, no structuredContent
        st, tce, _ = modern_post("tools/call", {"jsonrpc": "2.0", "id": 106, "method": "tools/call", "params": {"name": "search_complex", "arguments": {"budget_max_eok": -5}, "_meta": meta}}, {"Mcp-Name": "search_complex"})
        terr = (tce or {}).get("result", {})
        check("modern tools/call error -> isError true + resultType complete, no structuredContent",
              st == 200 and terr.get("isError") is True and terr.get("resultType") == "complete" and "structuredContent" not in terr
              and json.loads(terr["content"][0]["text"])["error"]["code"] == "INVALID_ARGUMENT", terr.get("isError"))

        # resources
        st, rlist, _ = modern_post("resources/list", {"jsonrpc": "2.0", "id": 107, "method": "resources/list", "params": {"_meta": meta}})
        rl = (rlist or {}).get("result", {})
        check("modern resources/list: 2 resources + resultType + ttlMs", st == 200 and len(rl.get("resources", [])) == 2 and rl.get("resultType") == "complete" and rl.get("ttlMs") == 3600000)
        st, rread, _ = modern_post("resources/read", {"jsonrpc": "2.0", "id": 108, "method": "resources/read", "params": {"uri": "kr-apt://meta", "_meta": meta}}, {"Mcp-Name": "kr-apt://meta"})
        rr = (rread or {}).get("result", {})
        check("modern resources/read kr-apt://meta (+Mcp-Name) -> complete + ttlMs", st == 200 and rr.get("resultType") == "complete" and "contents" in rr and rr.get("ttlMs") == 3600000, st)
        st, rbad, _ = modern_post("resources/read", {"jsonrpc": "2.0", "id": 109, "method": "resources/read", "params": {"uri": "kr-apt://nope", "_meta": meta}}, {"Mcp-Name": "kr-apt://nope"})
        check("modern resources/read not found -> -32602 (2026-07-28 change)", st == 200 and (rbad or {}).get("error", {}).get("code") == -32602, (rbad or {}).get("error"))

        # notification -> 202 empty
        st, nbody, _ = modern_post("notifications/initialized", {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {"_meta": meta}})
        check("modern notification -> 202 Accepted with empty body", st == 202 and not nbody, (st, nbody))
        # removed methods -> 404 -32601
        st, pr, _ = modern_post("ping", {"jsonrpc": "2.0", "id": 110, "method": "ping", "params": {"_meta": meta}})
        check("modern ping (removed in 2026-07-28) -> HTTP 404 + -32601", st == 404 and (pr or {}).get("error", {}).get("code") == -32601, (st, (pr or {}).get("error")))
        st, ir, _ = modern_post("initialize", {"jsonrpc": "2.0", "id": 111, "method": "initialize", "params": {"protocolVersion": "2026-07-28", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}, "_meta": meta}})
        check("modern initialize (removed in 2026-07-28) -> HTTP 404 + -32601", st == 404 and (ir or {}).get("error", {}).get("code") == -32601, (st, (ir or {}).get("error")))
        # batch rejected in modern mode
        st, br, _ = modern_post("server/discover", [{"jsonrpc": "2.0", "id": 112, "method": "server/discover", "params": {"_meta": meta}}])
        check("modern JSON-RPC batch rejected (400 HeaderMismatch/-32020)", st == 400 and (br or {}).get("error", {}).get("code") == -32020, (st, (br or {}).get("error")))

        # header validation: missing MCP-Protocol-Version
        st, e, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 113, "method": "server/discover", "params": {"_meta": meta}}, headers={"Mcp-Method": "server/discover"})
        check("missing MCP-Protocol-Version header -> 400 -32020", st == 400 and (e or {}).get("error", {}).get("code") == -32020, (st, (e or {}).get("error")))
        # missing Mcp-Method
        st, e, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 114, "method": "server/discover", "params": {"_meta": meta}}, headers={"MCP-Protocol-Version": "2026-07-28"})
        check("missing Mcp-Method header -> 400 -32020", st == 400 and (e or {}).get("error", {}).get("code") == -32020, (st, (e or {}).get("error")))
        # Mcp-Method mismatch
        st, e, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 115, "method": "server/discover", "params": {"_meta": meta}}, headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"})
        check("Mcp-Method mismatch -> 400 -32020", st == 400 and (e or {}).get("error", {}).get("code") == -32020, (st, (e or {}).get("error")))
        # missing / mismatched Mcp-Name
        st, e, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 116, "method": "tools/call", "params": {"name": "search_complex", "arguments": {}, "_meta": meta}}, headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call"})
        check("missing Mcp-Name on tools/call -> 400 -32020", st == 400 and (e or {}).get("error", {}).get("code") == -32020, (st, (e or {}).get("error")))
        st, e, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 117, "method": "tools/call", "params": {"name": "search_complex", "arguments": {}, "_meta": meta}}, headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call", "Mcp-Name": "get_complex_metrics"})
        check("Mcp-Name mismatch -> 400 -32020", st == 400 and (e or {}).get("error", {}).get("code") == -32020, (st, (e or {}).get("error")))
        # header vs body _meta version mismatch
        st, e, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 118, "method": "server/discover", "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2025-11-25", "io.modelcontextprotocol/clientCapabilities": {}}}}, headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "server/discover"})
        check("MCP-Protocol-Version header vs _meta mismatch -> 400 -32020", st == 400 and (e or {}).get("error", {}).get("code") == -32020, (st, (e or {}).get("error")))
        # unsupported protocol version -> -32022 with supported list
        st, e, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 119, "method": "server/discover", "params": {"_meta": meta}}, headers={"MCP-Protocol-Version": "1900-01-01", "Mcp-Method": "server/discover"})
        ed = (e or {}).get("error", {})
        check("unsupported version -> 400 -32022 with supported list + requested", st == 400 and ed.get("code") == -32022 and "2026-07-28" in ed.get("data", {}).get("supported", []) and ed.get("data", {}).get("requested") == "1900-01-01", ed)
        # base64 sentinel Mcp-Name
        import base64 as _b64
        enc_name = "=?base64?" + _b64.b64encode(b"search_complex").decode() + "?="
        st, tc4, _ = modern_post("tools/call", {"jsonrpc": "2.0", "id": 120, "method": "tools/call", "params": {"name": "search_complex", "arguments": {"q": "래미안", "limit": 1}, "_meta": meta}}, {"Mcp-Name": enc_name})
        check("base64 sentinel Mcp-Name accepted", st == 200 and tc4["result"]["isError"] is False, st)
        # SSE single-event response
        req_sse = urllib.request.Request(base3 + "/mcp", data=json.dumps({"jsonrpc": "2.0", "id": 121, "method": "tools/list", "params": {"_meta": meta}}).encode(), headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"}, method="POST")
        with urllib.request.urlopen(req_sse, timeout=10) as r_sse:
            sse_ct = r_sse.headers.get("Content-Type", "")
            sse_body = r_sse.read().decode("utf-8")
        sse_ok = sse_ct.startswith("text/event-stream") and sse_body.startswith("event: message\ndata: ") and json.loads(sse_body.split("data: ", 1)[1])["result"]["resultType"] == "complete"
        check("modern POST with Accept: text/event-stream returns single SSE event", sse_ok, sse_ct)
        # legacy dual-era with legacy header still works (no resultType)
        st, li, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 122, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}, headers={"MCP-Protocol-Version": "2025-06-18"})
        check("dual-era: legacy initialize with 2025-06-18 header -> legacy shape without resultType", st == 200 and li["result"]["protocolVersion"] == "2025-06-18" and "resultType" not in li["result"], (st, li.get("result", {}).get("protocolVersion")))
        st, lc, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 123, "method": "tools/call", "params": {"name": "list_regions", "arguments": {"sido": "인천광역시"}}})
        check("dual-era: legacy headerless tools/call keeps legacy shape", st == 200 and lc["result"]["isError"] is False and "resultType" not in lc["result"] and lc["result"]["structuredContent"]["count"] == 10)
        # GET /mcp is always 405 (2026-07-28 removed the GET stream)
        allow_get = None
        try:
            urllib.request.urlopen(urllib.request.Request(base3 + "/mcp", headers={"Accept": "text/event-stream"}), timeout=5)
            st_get_stream = 200
        except urllib.error.HTTPError as he:
            st_get_stream = he.code
            allow_get = he.headers.get("Allow")
        check("GET /mcp (even with SSE Accept) -> 405 Allow: POST", st_get_stream == 405 and allow_get == "POST", st_get_stream)
        # invalid / oversized JSON-RPC id
        st, e, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": {"x": 1}, "method": "server/discover", "params": {"_meta": meta}}, headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "server/discover"})
        check("invalid JSON-RPC id type -> 400 -32600", st == 400 and (e or {}).get("error", {}).get("code") == -32600 and (e or {}).get("id") is None, (st, (e or {}).get("error")))
        st, e, hlong = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": "x" * 500, "method": "server/discover", "params": {"_meta": meta}}, headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "server/discover"})
        check("oversized JSON-RPC id -> 400 -32600, id null, response short", st == 400 and (e or {}).get("error", {}).get("code") == -32600 and (e or {}).get("id") is None and len(json.dumps(e)) < 300, st)

        # =================================================================================
        section("K. Security hardening & strict input validation")
        # =================================================================================
        def raw_http(path, method="POST", raw=b"", headers=None, timeout=10):
            h = {"Content-Type": "application/json"}
            h.update(headers or {})
            req = urllib.request.Request(base3 + path, data=(raw if method != "GET" else None), headers=h, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    txt = r.read().decode("utf-8")
                    try:
                        return r.status, (json.loads(txt) if txt else None), dict(r.headers)
                    except json.JSONDecodeError:
                        return r.status, txt, dict(r.headers)
            except urllib.error.HTTPError as e_:
                txt = e_.read().decode("utf-8")
                try:
                    j = json.loads(txt) if txt else None
                except json.JSONDecodeError:
                    j = txt
                return e_.code, j, dict(e_.headers)

        st, j, _ = raw_http("/v1/search_complex", raw=b'{"budget_max_eok": NaN}')
        check("JSON NaN rejected (400 INVALID_JSON, sanitized message)", st == 400 and j["error"]["code"] == "INVALID_JSON" and j["error"]["message"] == "Request body is not valid JSON.", j.get("error"))
        st, j, _ = raw_http("/v1/search_complex", raw=b'{"budget_max_eok": Infinity}')
        check("JSON Infinity rejected (400 INVALID_JSON)", st == 400 and j["error"]["code"] == "INVALID_JSON", st)
        st, j, _ = raw_http("/v1/search_complex", raw=b'{"q":')
        check("malformed JSON error message leaks no parser detail", st == 400 and "Expecting" not in j["error"]["message"] and "char" not in j["error"]["message"], j.get("error"))
        deep = b'{"a":' + b"[" * 12 + b"1" + b"]" * 12 + b"}"
        st, j, _ = raw_http("/v1/search_complex", raw=deep)
        check("deeply nested JSON rejected (depth guard)", st == 400 and j["error"]["code"] == "INVALID_JSON", (st, j.get("error")))
        st, j, _ = raw_http("/v1/search_complex", raw=b'{"budget_max_eok": 1e400}')
        check("overflowing float 1e400 rejected as non-finite INVALID_ARGUMENT", st == 400 and j["error"]["code"] == "INVALID_ARGUMENT", (st, j.get("error")))
        st, j, _ = raw_http("/v1/search_complex", raw=(b'{"limit": ' + b"9" * 400 + b"}"))
        check("huge integer limit handled as 400 INVALID_ARGUMENT (no 500/OverflowError)", st == 400 and j["error"]["code"] == "INVALID_ARGUMENT", (st, j.get("error")))
        st, j, _ = raw_http("/v1/search_complex", raw=b'{"limit": true}')
        check("boolean rejected as numeric REST argument", st == 400 and j["error"]["code"] == "INVALID_ARGUMENT", (st, j.get("error")))
        st, j, _ = raw_http("/v1/search_complex", raw=b'{"q":"a"}', headers={"Content-Type": "text/plain"})
        check("POST /v1/* with text/plain -> 415", st == 415 and j["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE", st)
        st, j, _ = raw_http("/mcp", raw=b'{"jsonrpc":"2.0","id":1,"method":"ping"}', headers={"Content-Type": "text/plain"})
        check("POST /mcp with text/plain -> 415 JSON-RPC error", st == 415 and j["error"]["code"] == -32600, (st, j.get("error")))
        st, j, _ = raw_http("/v1/search_complex", raw=b"{}", headers={"Transfer-Encoding": "chunked"})
        check("Transfer-Encoding request rejected (400 INVALID_REQUEST)", st == 400 and j["error"]["code"] == "INVALID_REQUEST", (st, j.get("error")))
        # >64KB Content-Length rejected before reading the body
        sock_big = socket.create_connection(("127.0.0.1", port3), timeout=5)
        sock_big.sendall(b"POST /v1/search_complex HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: 70000\r\n\r\n{}")
        resp_big = _recv_http_all(sock_big)
        sock_big.close()
        check("request body > 64 KB rejected with 413", resp_big.startswith("HTTP/1.1 413") and "Request body too large" in resp_big, resp_big.split("\r\n")[0])
        st, j, _ = raw_http("/v1/search_complex", raw=b'{"q":"a","evil":1}')
        check("unknown POST parameter rejected (strict pick)", st == 400 and "Unknown parameter" in j["error"]["message"], (st, j.get("error")))
        st, j, _ = raw_http("/v1/search_complex?q=a&evil=1", method="GET")
        check("unknown GET query parameter rejected", st == 400 and "Unknown parameter" in j["error"]["message"], (st, j.get("error")))
        st, j, _ = raw_http("/v1/search_complex?sido=" + urllib.parse.quote("가" * 200), method="GET")
        check("overlong sido rejected with short message (no big echo)", st == 400 and len(j["error"]["message"]) < 80, (st, len(j.get("error", {}).get("message", ""))))
        st, j, _ = raw_http("/v1/search_complex?region=" + urllib.parse.quote("가" * 45), method="GET")
        check("unknown region echo truncated with ellipsis", st == 400 and "…" in j["error"]["message"] and len(j["error"]["message"]) < 200, (st, len(j.get("error", {}).get("message", ""))))
        st, j, _ = raw_http("/" + "x" * 130, method="GET")
        check("unknown path echo truncated in 404", st == 404 and len(j["error"]["message"]) <= 150 and "xxxx" in j["error"]["message"], (st, len(j.get("error", {}).get("message", ""))))
        st, j, h_put = raw_http("/v1/complex/bp-101", method="PUT", raw=b"{}")
        check("PUT on read-only API -> 405 METHOD_NOT_ALLOWED with Allow", st == 405 and j["error"]["code"] == "METHOD_NOT_ALLOWED" and "Allow" in h_put, st)
        for meth in ("PATCH", "TRACE"):
            st, j, _ = raw_http("/v1/search_complex", method=meth, raw=b"{}")
            check(f"{meth} -> 405", st == 405 and j["error"]["code"] == "METHOD_NOT_ALLOWED", st)
        st, j, _ = raw_http("/v1/not-a-write-endpoint", method="POST", raw=b"{}")
        check("unknown POST path -> 404 (no hidden write endpoints)", st == 404 and j["error"]["code"] == "NOT_FOUND", st)
        st, j, _ = raw_http("/v1/regions?sido=" + "a" * 2200, method="GET")
        check("URI longer than 2048 chars -> 414 URI_TOO_LONG", st == 414 and j["error"]["code"] == "URI_TOO_LONG", st)
        st, j, _ = raw_http("/v1/search_complex", raw=b"[1,2,3]")
        check("array JSON body rejected for REST POST", st == 400 and j["error"]["code"] == "INVALID_JSON", st)
        st, j, _ = raw_http("/v1/complex", raw=b'{"id":["a"]}')
        check("wrong-typed REST id rejected as 400 INVALID_ARGUMENT (no 500)", st == 400 and j["error"]["code"] == "INVALID_ARGUMENT", (st, j.get("error")))

        # strict MCP tool argument validation (legacy tools/call path; same validator for modern)
        def mcp_tool_err(tool, args):
            st_, r_, _ = _http_json(base3 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 200, "method": "tools/call", "params": {"name": tool, "arguments": args}})
            res = (r_ or {}).get("result", {})
            payload = json.loads(res["content"][0]["text"]) if res.get("content") else {}
            return st_, res, payload

        st1, r1, p1 = mcp_tool_err("search_complex", {"q": "중흥", "evil": 1})
        check("MCP unknown argument rejected (INVALID_ARGUMENT)", st1 == 200 and r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT" and "Unknown argument" in p1["error"]["message"], p1.get("error"))
        st1, r1, p1 = mcp_tool_err("search_complex", {"q": 123})
        check("MCP q must be a string (no coercion)", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("search_complex", {"limit": "5"})
        check("MCP limit must be a JSON integer", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("search_complex", {"budget_max_eok": True})
        check("MCP boolean is not a number", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("search_complex", {"sido": {"a": 1}})
        check("MCP sido must be a string", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("search_complex", {"q": "중\x00흥"})
        check("MCP control characters in string rejected", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("search_complex", {"q": "가" * 101})
        check("MCP q longer than 100 chars rejected", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("get_complex_metrics", {"name": "가" * 2000})
        check("MCP oversized name rejected with bounded message", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT" and len(p1["error"]["message"]) < 120, len(p1.get("error", {}).get("message", "")))
        st1, r1, p1 = mcp_tool_err("recommend_by_budget", {"weights": {"school": -1}})
        check("MCP weights negative rejected", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("recommend_by_budget", {"weights": {"foo": 1}})
        check("MCP weights unknown axis rejected", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("recommend_by_budget", {"weights": {"school": True}})
        check("MCP weights boolean rejected", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("recommend_by_budget", {"weights": "school=1"})
        check("MCP weights non-object rejected", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("recommend_by_budget", {"age_profile": 5})
        check("MCP age_profile non-string rejected", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("get_complex_metrics", {"id": ["a"]})
        check("MCP id non-string rejected", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("search_complex", {"budget_max_eok": 1e300})
        check("MCP out-of-range number handled by data bounds", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("search_complex", [1, 2])
        check("MCP arguments non-object rejected", r1.get("isError") is True and p1["error"]["code"] == "INVALID_ARGUMENT", p1.get("error"))
        st1, r1, p1 = mcp_tool_err("search_complex", {"q": "중흥", "limit": 2})
        check("MCP valid minimal call still succeeds", r1.get("isError") is False and r1["structuredContent"]["count"] == 2)
        # Oversized MCP body (>64KB) rejected with 413 JSON-RPC error
        sock_m = socket.create_connection(("127.0.0.1", port3), timeout=5)
        sock_m.sendall(b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: 70000\r\n\r\n{}")
        resp_m = _recv_http_all(sock_m)
        sock_m.close()
        check("MCP body > 64 KB -> 413 JSON-RPC error", resp_m.startswith("HTTP/1.1 413") and "Request body too large" in resp_m and "-32600" in resp_m, resp_m.split("\r\n")[0])

        # read-only guarantees
        rt = __import__("kr_apt_mcp.schema", fromlist=["TOOLS"]).TOOLS
        check("all MCP tools are annotated read-only (readOnlyHint=true, idempotent, openWorldHint=false)", all(t.get("annotations", {}).get("readOnlyHint") is True and t.get("annotations", {}).get("openWorldHint") is False for t in rt))
        check("exactly 4 tools and none of them mutating", tuple(t["name"] for t in rt) == TOOL_NAMES and not any(w in n for n in TOOL_NAMES for w in ("create", "update", "delete", "write", "set", "admin")))
    finally:
        srv3.terminate()
        try:
            srv3.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv3.kill()

    # ---------------------------------------------------------------- rate limit / timeout / concurrency servers
    port4 = _free_port()
    base4 = f"http://127.0.0.1:{port4}"
    srv4 = subprocess.Popen([sys.executable, "-m", "kr_apt_mcp", "serve", "--host", "127.0.0.1", "--port", str(port4), "--rate-limit-per-min", "3"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            try:
                st, _, _ = _http_json(base4 + "/health", timeout=0.5)
                if st == 200:
                    break
            except Exception:
                time.sleep(0.1)
        seq = []
        hdr_429 = {}
        body_429 = {}
        for _ in range(4):
            st, b4, h4 = _http_json(base4 + "/healthz")
            seq.append(st)
            if st == 429:
                hdr_429, body_429 = h4, b4
                break
        check("rate limit (3/min): allows remaining requests then 429 with Retry-After + limit headers", seq[-1] == 429 and hdr_429.get("Retry-After") == "60" and hdr_429.get("X-RateLimit-Limit") == "3" and hdr_429.get("X-RateLimit-Remaining") == "0" and body_429["error"]["code"] == "RATE_LIMITED", seq)
    finally:
        srv4.terminate()
        try:
            srv4.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv4.kill()

    port5 = _free_port()
    base5 = f"http://127.0.0.1:{port5}"
    srv5 = subprocess.Popen([sys.executable, "-m", "kr_apt_mcp", "serve", "--host", "127.0.0.1", "--port", str(port5), "--request-timeout", "1", "--rate-limit-per-min", "0"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            try:
                st, _, _ = _http_json(base5 + "/healthz", timeout=0.5)
                if st == 200:
                    break
            except Exception:
                time.sleep(0.1)
        s_to = socket.create_connection(("127.0.0.1", port5), timeout=5)
        s_to.sendall(b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: 50\r\n\r\n{\"jsonrpc\":")
        t_to = time.perf_counter()
        to_resp = _recv_http_all(s_to)
        t_to = time.perf_counter() - t_to
        s_to.close()
        check("slowloris/partial body hits the read timeout (HTTP 408 within ~1s)", to_resp.startswith("HTTP/1.1 408") and "Timed out while reading" in to_resp and t_to < 5, (to_resp.split("\r\n")[0], round(t_to, 2)))
    finally:
        srv5.terminate()
        try:
            srv5.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv5.kill()

    port6 = _free_port()
    base6 = f"http://127.0.0.1:{port6}"
    srv6 = subprocess.Popen([sys.executable, "-m", "kr_apt_mcp", "serve", "--host", "127.0.0.1", "--port", str(port6), "--max-concurrent", "1", "--request-timeout", "10", "--rate-limit-per-min", "0"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            try:
                st, _, _ = _http_json(base6 + "/healthz", timeout=0.5)
                if st == 200:
                    break
            except Exception:
                time.sleep(0.1)
        time.sleep(0.15)
        s_hold = socket.create_connection(("127.0.0.1", port6), timeout=5)
        s_hold.sendall(b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: 50\r\n\r\n{\"jsonrpc\":")
        time.sleep(0.4)
        st, b6, _ = _http_json(base6 + "/healthz")
        check("concurrent connection cap (max 1): second connection gets 503 SERVER_BUSY", st == 503 and (b6 or {}).get("error", {}).get("code") == "SERVER_BUSY", st)
        s_hold.close()
        recovered = False
        st2 = None
        for _ in range(30):
            time.sleep(0.1)
            try:
                st2, _, _ = _http_json(base6 + "/healthz", timeout=1)
                if st2 == 200:
                    recovered = True
                    break
            except Exception:
                pass
        check("connection slot is released after the held connection closes", recovered, st2 if recovered else "not recovered")
    finally:
        srv6.terminate()
        try:
            srv6.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv6.kill()

    # =====================================================================================
    section("L. Registry / marketplace package (server.json, Glama, Smithery, Apify PPE, free-only)")
    # =====================================================================================
    import importlib.util
    import shutil
    import tempfile
    spec_pf = importlib.util.spec_from_file_location("preflight_registry", os.path.join(ROOT, "scripts", "preflight_registry.py"))
    pf = importlib.util.module_from_spec(spec_pf)
    spec_pf.loader.exec_module(pf)
    rep = pf.validate(ROOT, strict=False)
    fails_pf = [x[1] for x in rep.items if x[0] == "FAIL"]
    warns_pf = [x for x in rep.items if x[0] == "WARN"]
    check("registry preflight: 0 FAIL, 0 WARN on the repo package", len(fails_pf) == 0 and len(warns_pf) == 0, [fails_pf, [x[1] for x in warns_pf]])
    rep_strict = pf.validate(ROOT, strict=True)
    fails_strict = [x[1] for x in rep_strict.items if x[0] == "FAIL"]
    check("registry preflight --strict passes (no placeholders remain)", len(fails_strict) == 0, fails_strict)
    with open(os.path.join(ROOT, "server.json"), encoding="utf-8") as f_sj:
        sj = json.load(f_sj)
    remote = sj["remotes"][0]
    check("server.json remote is streamable-http, deployed https /mcp URL, namespace io.github.cranbeldor", remote["type"] == "streamable-http" and remote["url"].startswith("https://") and remote["url"].rstrip("/").endswith("/mcp") and not pf._is_placeholder(remote["url"]) and sj["name"] == "io.github.cranbeldor/kr-apt-school-mcp" and len(sj["description"]) <= 100, remote["url"])
    with open(os.path.join(ROOT, "openapi.yaml"), encoding="utf-8") as f_oa:
        oas2 = yaml.safe_load(f_oa)
    check("OpenAPI 1.2.1 documents /healthz and 408/413/415/503 responses", oas2["info"]["version"] == "1.2.1" and "/healthz" in oas2["paths"] and all(k in oas2["components"]["responses"] for k in ("RequestTimeout", "PayloadTooLarge", "UnsupportedMediaType", "ServiceUnavailable")), oas2["info"]["version"])
    check("free release ships no paid x402 MCPize template (preflight notes it as optional)", not os.path.isfile(os.path.join(ROOT, "registry", "mcpize.yaml")) and any("mcpize.yaml" in x[1] and x[0] == "OK" for x in rep.items))
    tmpd = tempfile.mkdtemp(prefix="kr-reg-")
    try:
        for fn in ("server.json", "glama.json", "smithery.yaml", "README.md", "llms.txt", "Dockerfile", ".actorignore"):
            shutil.copy(os.path.join(ROOT, fn), os.path.join(tmpd, fn))
        os.makedirs(os.path.join(tmpd, ".actor"), exist_ok=True)
        shutil.copy(os.path.join(ROOT, ".actor", "pay_per_event.json"), os.path.join(tmpd, ".actor", "pay_per_event.json"))
        os.makedirs(os.path.join(tmpd, "registry"), exist_ok=True)
        shutil.copy(os.path.join(ROOT, "registry", "README.md"), os.path.join(tmpd, "registry", "README.md"))
        rc_set = pf.main(["--root", tmpd, "--set-url", "https://mcp.kr-apt-test.org/mcp", "--quiet"])
        with open(os.path.join(tmpd, "server.json"), encoding="utf-8") as f_sj2:
            sj2 = json.load(f_sj2)
        rep2 = pf.validate(tmpd, strict=False)
        warns2 = [x for x in rep2.items if x[0] == "WARN"]
        fails2 = [x for x in rep2.items if x[0] == "FAIL"]
        check("preflight --set-url writes the URL on a temp copy (0 FAIL, 0 WARN)", rc_set == 0 and sj2["remotes"][0]["url"] == "https://mcp.kr-apt-test.org/mcp" and len(warns2) == 0 and len(fails2) == 0, ([x[1] for x in warns2], [x[1] for x in fails2]))
        rc_bad = pf.main(["--root", tmpd, "--set-url", "http://insecure/mcp", "--quiet"])
        check("preflight --set-url rejects non-https URLs", rc_bad == 2, rc_bad)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)

    # =====================================================================================
    section("M. pSEO deep links — 학군 (hakgun.pages.dev) ↔ MCP bidirectional links")
    # =====================================================================================
    from kr_apt_mcp.data import COMPANION_CTA
    HAKGUN = "https://hakgun.pages.dev"
    CTA_EXPECT = {
        "hakgun": "https://hakgun.pages.dev/",
        "wizard": "https://hakgun.pages.dev/#recommendHero",
        "directory": "https://hakgun.pages.dev/region/",
        "fee_meter": "https://apt-fee-meter.pages.dev/",
        "littly": "https://litt.ly/cranbeldor",
    }
    pseo_counts = (ds.pseo or {}).get("counts", {})
    check("M1 pseo link map loaded: 12,498 complexes + 93 regions + 1,129 dongs = 13,721 학군 pages, 12,155 관리비미터 pages",
          len(ds.pseo_complexes) == 12498 and len(ds.pseo_regions) == 93
          and sum(len(r.get("dongs") or {}) for r in ds.pseo_regions.values()) == 1129
          and pseo_counts.get("pages_total") == 13721 and len(ds.pseo_fee_codes) == 12155, pseo_counts)
    check("M2 every dataset complex maps to its exact pSEO URL https://hakgun.pages.dev/apt/{id}/",
          all(ds.pseo_complexes.get(it["id"]) == f"{HAKGUN}/apt/{it['id']}/" for it in ds.items))
    region_urls_ok = True
    dong_urls_ok = True
    for _rid, _reg in ds.pseo_regions.items():
        if _reg.get("url") != f"{HAKGUN}/region/{_reg.get('slug')}/" or not _reg["url"].startswith("https://"):
            region_urls_ok = False
        for _d, _durl in (_reg.get("dongs") or {}).items():
            if not str(_durl).startswith(f"{HAKGUN}/region/{_reg.get('slug')}/"):
                dong_urls_ok = False
    check("M3 all 93 region URLs and 1,129 dong URLs follow the confirmed 학군 URL patterns", region_urls_ok and dong_urls_ok)
    check("M4 CTA links exactly match the brief (wizard #recommendHero, 관리비미터, 리틀리) and COMPANION_CTA",
          ds.cta_links() == CTA_EXPECT and COMPANION_CTA == CTA_EXPECT, ds.cta_links())
    rs_link = ds.search_complex(q="중흥", limit=25)
    cards_link = rs_link["results"]
    check("M5 search_complex(q=중흥) cards carry exact url/region_url/dong_url + response links",
          len(cards_link) == 25
          and all(c.get("url") == f"{HAKGUN}/apt/{c['id']}/" and c.get("region_url", "").startswith(f"{HAKGUN}/region/") and c.get("region_url", "").endswith("/") for c in cards_link)
          and all(c.get("dong_url", "").startswith(f"{HAKGUN}/region/") and c.get("dong_url", "").endswith("/") for c in cards_link if c.get("dong"))
          and rs_link["links"] == CTA_EXPECT, (cards_link[0].get("url"), rs_link["links"].get("wizard")))
    check("M6 중흥 cards include 관리비미터 fee_meter_url for covered complexes (24 of 25) with exact kapt_code URL",
          sum(1 for c in cards_link if c.get("fee_meter_url")) == 24
          and all(c["fee_meter_url"] == f"https://apt-fee-meter.pages.dev/complex/{c['kapt_code']}/" for c in cards_link if c.get("fee_meter_url")))
    rm_link = ds.get_complex_metrics(id="bp-101")
    cm_link = rm_link["complex"]
    check("M7 get_complex_metrics(bp-101) exposes exact 학군 deep links + 관리비미터 complex page + CTA",
          cm_link.get("url") == "https://hakgun.pages.dev/apt/bp-101/"
          and cm_link.get("region_url") == "https://hakgun.pages.dev/region/incheon-bupyeong-gu/"
          and cm_link.get("dong_url") == "https://hakgun.pages.dev/region/incheon-bupyeong-gu/sipjeong-dong/"
          and cm_link.get("fee_meter_url") == "https://apt-fee-meter.pages.dev/complex/A10023810/"
          and rm_link["links"] == CTA_EXPECT,
          {k: cm_link.get(k) for k in ("url", "region_url", "dong_url", "fee_meter_url")})
    cm2_link = ds.get_complex_metrics(kapt_code="A44080402")["complex"]
    check("M8 get_complex_metrics by kapt_code resolves id-based pSEO url (동진맨션 → gA44080402) + fee_meter_url",
          cm2_link.get("url") == f"{HAKGUN}/apt/{cm2_link['id']}/" and cm2_link["id"] == "gA44080402"
          and cm2_link.get("dong_url", "").endswith("/songjuk-dong/")
          and cm2_link.get("fee_meter_url") == "https://apt-fee-meter.pages.dev/complex/A44080402/", cm2_link.get("fee_meter_url"))
    cm3_link = ds.get_complex_metrics(id="g41360-p001")["complex"]
    check("M9 dong-less presale complex gets url + region_url but no dong_url/fee_meter_url",
          cm3_link.get("url") == f"{HAKGUN}/apt/g41360-p001/"
          and cm3_link.get("region_url") == f"{HAKGUN}/region/gyeonggi-namyangju-si/"
          and "dong_url" not in cm3_link and "fee_meter_url" not in cm3_link)
    rr_link = ds.recommend_by_budget(sido="인천광역시", region="bp", budget_eok=5, age_profile="elem", school_weight=0.5, limit=5)
    check("M10 recommend_by_budget results carry pSEO deep links, query.region_url and response links",
          len(rr_link["results"]) == 5
          and all(c.get("url") == f"{HAKGUN}/apt/{c['id']}/" and c.get("region_url") == f"{HAKGUN}/region/incheon-bupyeong-gu/" for c in rr_link["results"])
          and rr_link["query"].get("region_url") == f"{HAKGUN}/region/incheon-bupyeong-gu/" and rr_link["links"] == CTA_EXPECT)
    rq_link = ds.search_complex(region="bp", limit=2)
    check("M11 search_complex query.region_url populated for region filters",
          rq_link["query"].get("region_url") == f"{HAKGUN}/region/incheon-bupyeong-gu/")
    rl_link = ds.list_regions()
    bp_row = next(x for x in rl_link["results"] if x["region_id"] == "bp")
    check("M12 list_regions: all 93 rows carry exact region url + dong_count (부평구 9 dongs) + response links",
          rl_link["count"] == 93 and all(x.get("url", "").startswith(f"{HAKGUN}/region/") for x in rl_link["results"])
          and bp_row.get("url") == f"{HAKGUN}/region/incheon-bupyeong-gu/" and bp_row.get("dong_count") == 9
          and rl_link["links"] == CTA_EXPECT, bp_row)
    pm_link = ds.public_meta()
    check("M13 public meta (/v1/meta, kr-apt://meta) documents pseo deep-link counts, patterns and CTA",
          pm_link["pseo_links"]["counts"].get("pages_total") == 13721 and pm_link["pseo_links"]["cta"] == CTA_EXPECT
          and pm_link["pseo_links"]["patterns"].get("complex") == "https://hakgun.pages.dev/apt/{complex_id}/")
    kapt_in_ds = {it.get("kapt_code") for it in ds.items if it.get("kapt_code")}
    check("M14 all 12,155 관리비미터 codes are real K-apt codes present in the dataset",
          len(ds.pseo_fee_codes) == 12155 and ds.pseo_fee_codes.issubset(kapt_in_ds))
    from kr_apt_mcp.schema import TOOLS as _TOOLS
    check("M15 tools/list outputSchema declares links + descriptions mention 학군 pSEO deep links / 리틀리",
          all("links" in t["outputSchema"]["properties"] for t in _TOOLS)
          and all("hakgun.pages.dev" in t["description"] for t in _TOOLS)
          and "litt.ly/cranbeldor" in _TOOLS[0]["description"])
    port7 = _free_port()
    base7 = f"http://127.0.0.1:{port7}"
    srv7 = subprocess.Popen([sys.executable, "-m", "kr_apt_mcp", "serve", "--host", "127.0.0.1", "--port", str(port7)], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        ready7 = False
        for _ in range(100):
            try:
                st7, _, _ = _http_json(base7 + "/healthz", timeout=0.5)
                if st7 == 200:
                    ready7 = True
                    break
            except Exception:
                time.sleep(0.1)
        st7, h7, _ = _http_json(base7 + "/mcp", "POST", {"jsonrpc": "2.0", "id": 301, "method": "tools/call", "params": {"name": "search_complex", "arguments": {"q": "중흥", "limit": 2}}})
        sc7 = (h7 or {}).get("result", {}).get("structuredContent", {}) if isinstance(h7, dict) else {}
        txt7 = json.loads(h7["result"]["content"][0]["text"]) if sc7 else {}
        check("M16 POST /mcp tools/call search_complex returns pSEO deep links in structuredContent + text JSON",
              ready7 and st7 == 200 and h7["result"]["isError"] is False
              and sc7["results"][0]["url"] == f"{HAKGUN}/apt/{sc7['results'][0]['id']}/"
              and sc7["links"]["wizard"] == CTA_EXPECT["wizard"]
              and txt7["links"]["littly"] == CTA_EXPECT["littly"]
              and txt7["results"][1]["region_url"] == sc7["results"][1]["region_url"], sc7.get("links"))
        st7, h8, _ = _http_json(base7 + "/v1/search_complex?" + urllib.parse.urlencode({"region": "부평구", "limit": 1}))
        check("M17 REST /v1/search_complex includes pSEO deep links + CTA links",
              st7 == 200 and h8["results"][0].get("url") == f"{HAKGUN}/apt/{h8['results'][0]['id']}/"
              and h8["links"] == CTA_EXPECT and h8["query"].get("region_url") == f"{HAKGUN}/region/incheon-bupyeong-gu/")
        st7, h9, _ = _http_json(base7 + "/v1/meta")
        check("M18 REST /v1/meta exposes pseo_links (12,498 complexes / 13,721 pages / CTA)",
              st7 == 200 and h9["pseo_links"]["counts"]["complexes"] == 12498 and h9["pseo_links"]["cta"] == CTA_EXPECT)
    finally:
        srv7.terminate()
        try:
            srv7.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv7.kill()
    with open(os.path.join(ROOT, "openapi.yaml"), encoding="utf-8") as f_oa3:
        oas3 = yaml.safe_load(f_oa3)
    check("M19 OpenAPI documents Links schema, ComplexCard deep-link fields and pSEO description",
          "Links" in oas3["components"]["schemas"]
          and all(k in oas3["components"]["schemas"]["ComplexCard"]["properties"] for k in ("url", "region_url", "dong_url", "fee_meter_url"))
          and "links" in oas3["components"]["schemas"]["SearchResponse"]["properties"]
          and "hakgun.pages.dev/apt/{complex_id}/" in oas3["info"]["description"])

    total_failed = len(FAILED)
    print(f"\n==== SUMMARY: {len(RESULTS) - total_failed}/{len(RESULTS)} passed, {total_failed} failed, {time.perf_counter() - t_all:.1f}s ====")
    if FAILED:
        print("FAILED:", FAILED)
    report = {
        "ran_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "passed": len(RESULTS) - total_failed,
        "failed": total_failed,
        "total": len(RESULTS),
        "benchmark_ms": bench,
        "results": RESULTS,
    }
    with open(os.path.join(ROOT, "tests", "test_results.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
