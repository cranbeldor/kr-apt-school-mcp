"""Command line interface for kr-apt-school-mcp.

  python -m kr_apt_mcp search --q 중흥 --limit 5
  python -m kr_apt_mcp metrics --id bp-101
  python -m kr_apt_mcp recommend --budget 5 --sido 인천광역시 --profile elem --school-weight 0.5
  python -m kr_apt_mcp regions --sido 경기도
  python -m kr_apt_mcp serve --port 8787
  python -m kr_apt_mcp mcp            # stdio MCP server
"""
from __future__ import annotations

import argparse
import json
import sys

from . import PRODUCT, __version__
from .data import ApiError, Dataset
from .schema import call_tool


def _print(obj, pretty: bool):
    if pretty:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(obj, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kr-apt-school-mcp", description="Korean apartment & school data MCP server / REST API / CLI")
    p.add_argument("--version", action="version", version=f"{PRODUCT} {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_common(c):
        c.add_argument("--pretty", action="store_true", default=True, help="pretty-print JSON (default true)")
        c.add_argument("--compact", action="store_true", help="compact single-line JSON")
        c.add_argument("--data-dir", default=None, help="dataset directory (default: ../data)")

    c = sub.add_parser("regions", help="list covered regions")
    c.add_argument("--sido", default=None)
    add_common(c)

    c = sub.add_parser("search", help="search complexes (tool: search_complex)")
    c.add_argument("--q", default=None)
    c.add_argument("--sido", default=None)
    c.add_argument("--region", default=None)
    c.add_argument("--budget-max", dest="budget_max_eok", type=float, default=None)
    c.add_argument("--budget-min", dest="budget_min_eok", type=float, default=None)
    c.add_argument("--min-school", dest="min_school_score", type=float, default=None)
    c.add_argument("--min-balance", dest="min_balance_score", type=float, default=None)
    c.add_argument("--max-fee", dest="max_maint_fee_84", type=float, default=None)
    c.add_argument("--min-households", dest="min_households", type=int, default=None)
    c.add_argument("--built-after", dest="built_after", type=int, default=None)
    c.add_argument("--max-walk", dest="max_station_walk_min", type=float, default=None)
    c.add_argument("--sort", default=None)
    c.add_argument("--limit", type=int, default=20)
    c.add_argument("--offset", type=int, default=0)
    add_common(c)

    c = sub.add_parser("metrics", help="get complex metrics (tool: get_complex_metrics)")
    c.add_argument("--id", dest="id", default=None)
    c.add_argument("--kapt-code", dest="kapt_code", default=None)
    c.add_argument("--name", default=None)
    add_common(c)

    c = sub.add_parser("recommend", help="sort complexes by budget & school weight (tool: recommend_by_budget)")
    c.add_argument("--budget", dest="budget_eok", type=float, default=None)
    c.add_argument("--sido", default=None)
    c.add_argument("--region", default=None)
    c.add_argument("--profile", dest="age_profile", default="plan")
    c.add_argument("--school-weight", dest="school_weight", type=float, default=None)
    c.add_argument("--weights", default=None, help="JSON object of axis weights")
    c.add_argument("--min-households", dest="min_households", type=int, default=None)
    c.add_argument("--built-after", dest="built_after", type=int, default=None)
    c.add_argument("--min-sale-count-3m", dest="min_sale_count_3m", type=int, default=None)
    c.add_argument("--limit", type=int, default=10)
    c.add_argument("--offset", type=int, default=0)
    add_common(c)

    c = sub.add_parser("meta", help="dataset metadata, coverage, field dictionary")
    add_common(c)

    c = sub.add_parser("serve", help="run the REST + MCP(HTTP/SSE) server")
    c.add_argument("--host", default="0.0.0.0")
    c.add_argument("--port", type=int, default=8787)
    c.add_argument("--api-key", default=None)
    c.add_argument("--rapidapi-proxy-secret", default=None)
    c.add_argument("--allowed-origins", default=None)
    c.add_argument("--rate-limit-per-min", type=int, default=None)
    c.add_argument("--rapidapi-daily-per-user", type=int, default=None, help="Optional per-RapidAPI-user daily request cap (env KR_APT_MCP_RAPIDAPI_DAILY_PER_USER)")
    c.add_argument("--request-timeout", type=float, default=None, help="Per-connection socket timeout in seconds (env KR_APT_MCP_REQUEST_TIMEOUT_S, default 15)")
    c.add_argument("--max-concurrent", type=int, default=None, help="Max concurrent connections (env KR_APT_MCP_MAX_CONCURRENT, default 64)")
    c.add_argument("--data-dir", default=None)

    c = sub.add_parser("mcp", help="run the MCP stdio server")
    c.add_argument("--data-dir", default=None)

    c = sub.add_parser("call", help="call any MCP tool with a JSON arguments object")
    c.add_argument("tool")
    c.add_argument("--args", default="{}")
    add_common(c)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    pretty = not getattr(args, "compact", False)
    try:
        if args.cmd == "serve":
            from .server_http import run_http
            run_http(host=args.host, port=args.port, data_dir=args.data_dir, api_key=args.api_key,
                     rapidapi_proxy_secret=args.rapidapi_proxy_secret, allowed_origins=args.allowed_origins,
                     rate_limit_per_min=args.rate_limit_per_min,
                     rapidapi_daily_per_user=args.rapidapi_daily_per_user,
                     request_timeout_s=args.request_timeout, max_concurrent=args.max_concurrent)
            return 0
        if args.cmd == "mcp":
            from .server_mcp import run_stdio
            ds = Dataset(data_dir=args.data_dir)
            run_stdio(ds)
            return 0
        ds = Dataset(data_dir=getattr(args, "data_dir", None))
        if args.cmd == "regions":
            out = ds.list_regions(sido=args.sido)
        elif args.cmd == "search":
            out = ds.search_complex(
                q=args.q, sido=args.sido, region=args.region, budget_max_eok=args.budget_max_eok,
                budget_min_eok=args.budget_min_eok, min_school_score=args.min_school_score,
                min_balance_score=args.min_balance_score, max_maint_fee_84=args.max_maint_fee_84,
                min_households=args.min_households, built_after=args.built_after,
                max_station_walk_min=args.max_station_walk_min, sort=args.sort,
                limit=args.limit, offset=args.offset,
            )
        elif args.cmd == "metrics":
            out = ds.get_complex_metrics(id=args.id, kapt_code=args.kapt_code, name=args.name)
        elif args.cmd == "recommend":
            weights = json.loads(args.weights) if args.weights else None
            out = ds.recommend_by_budget(
                budget_eok=args.budget_eok, sido=args.sido, region=args.region, age_profile=args.age_profile,
                school_weight=args.school_weight, weights=weights, min_households=args.min_households,
                built_after=args.built_after, min_sale_count_3m=args.min_sale_count_3m,
                limit=args.limit, offset=args.offset,
            )
        elif args.cmd == "meta":
            out = {"ok": True, **ds.public_meta()}
        elif args.cmd == "call":
            out = call_tool(ds, args.tool, json.loads(args.args))
        else:
            parser.error("unknown command")
            return 2
        _print(out, pretty)
        return 0
    except ApiError as e:
        _print({"ok": False, "error": e.to_dict()}, pretty)
        return 1
    except (json.JSONDecodeError, TypeError):
        _print({"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": "Invalid JSON input or arguments."}}, pretty)
        return 1


if __name__ == "__main__":
    sys.exit(main())
