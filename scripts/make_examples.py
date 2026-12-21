#!/usr/bin/env python3
"""Generate real input/output JSON examples under examples/ from the live dataset."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kr_apt_mcp.data import Dataset  # noqa: E402
from kr_apt_mcp.schema import call_tool, TOOLS  # noqa: E402

OUT = os.path.join(ROOT, "examples")
os.makedirs(OUT, exist_ok=True)


def dump(name, obj):
    p = os.path.join(OUT, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    print("wrote", p, os.path.getsize(p), "bytes")


def main():
    ds = Dataset()
    # 1) search by name
    dump("search_request.json", {"tool": "search_complex", "q": "중흥", "limit": 2})
    dump("search_response.json", ds.search_complex(q="중흥", limit=2))
    # 2) search by region + budget
    dump("search_budget_request.json", {"tool": "search_complex", "region": "부평구", "budget_max_eok": 5, "sort": "balance", "limit": 5})
    dump("search_budget_response.json", ds.search_complex(region="부평구", budget_max_eok=5, sort="balance", limit=5))
    # 3) metrics
    dump("metrics_request.json", {"tool": "get_complex_metrics", "id": "bp-101"})
    dump("metrics_response.json", ds.get_complex_metrics(id="bp-101"))
    # 4) recommend
    rec_req = {"tool": "recommend_by_budget", "sido": "인천광역시", "region": "bp", "budget_eok": 5, "age_profile": "elem", "school_weight": 0.5, "limit": 5}
    dump("recommend_request.json", rec_req)
    dump("recommend_response.json", ds.recommend_by_budget(sido="인천광역시", region="bp", budget_eok=5, age_profile="elem", school_weight=0.5, limit=5))
    # 5) regions
    dump("regions_response.json", ds.list_regions())
    # 6) Apify Actor input/output (string decimals per INPUT_SCHEMA)
    actor_input = {"tool": "recommend_by_budget", "budget_eok": 5, "sido": "인천광역시", "age_profile": "elem", "school_weight": 0.5, "limit": 3}
    dump("actor_input.json", actor_input)
    dump("actor_output.json", ds.recommend_by_budget(budget_eok=5, sido="인천광역시", age_profile="elem", school_weight=0.5, limit=3))
    # 7) MCP tool schemas snapshot
    dump("mcp_tools.json", {"tools": TOOLS})
    # 8) meta (compact subset) + sources
    dump("sources.json", {"sources": ds.sources})
    # README sanity check on numbers
    r = ds.recommend_by_budget(sido="인천광역시", region="bp", budget_eok=5, age_profile="elem", school_weight=0.5, limit=1)
    assert r["total_candidates"] == 107 and r["results"][0]["id"] == "bp-162", r["total_candidates"]
    print("examples OK")


if __name__ == "__main__":
    main()
