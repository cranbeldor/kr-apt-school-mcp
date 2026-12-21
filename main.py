#!/usr/bin/env python3
"""Entrypoint for the kr-apt-school-mcp Apify Actor and local batch runs.

Modes
-----
1. Apify Server Actor / standby (env ACTOR_WEB_SERVER_PORT set):
   starts the REST + MCP (Streamable HTTP / legacy SSE) server on that port.
   Pair with .actor/actor.json "usesStandbyMode": true and "webServerMcpPath": "/mcp".
2. Apify platform run (apify SDK + APIFY_IS_AT_HOME):
   reads the Actor input, runs one tool call, charges the Pay-Per-Event event (if configured),
   pushes the result to the default dataset and the key-value store record "OUTPUT".
3. Local run: reads input JSON from --input FILE, --args, env ACTOR_INPUT, stdin, or ./INPUT.json
   and prints the JSON result to stdout.

Input shape (see .actor/INPUT_SCHEMA.json):
  {"tool": "search_complex" | "get_complex_metrics" | "recommend_by_budget" | "list_regions",
   ...arguments for that tool}
or {"tool": "...", "args": {...}}.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from kr_apt_mcp import PRODUCT, __version__
from kr_apt_mcp.charging import EVENT_BY_TOOL, charge_tool
from kr_apt_mcp.data import ApiError, Dataset
from kr_apt_mcp.schema import (
    GET_COMPLEX_METRICS_SCHEMA,
    LIST_REGIONS_SCHEMA,
    RECOMMEND_BY_BUDGET_SCHEMA,
    SEARCH_COMPLEX_SCHEMA,
    TOOL_NAMES,
    call_tool,
    sanitize_text,
)

ALLOWED_KEYS = {
    "search_complex": set(SEARCH_COMPLEX_SCHEMA["properties"].keys()),
    "get_complex_metrics": set(GET_COMPLEX_METRICS_SCHEMA["properties"].keys()),
    "recommend_by_budget": set(RECOMMEND_BY_BUDGET_SCHEMA["properties"].keys()),
    "list_regions": set(LIST_REGIONS_SCHEMA["properties"].keys()),
}


def normalize_input(raw: dict) -> tuple[str, dict]:
    if not isinstance(raw, dict):
        raise ApiError("INVALID_ARGUMENT", "Actor input must be a JSON object.")
    tool = raw.get("tool") or raw.get("mode") or "search_complex"
    if tool in ("get_metrics", "metrics"):
        tool = "get_complex_metrics"
    if tool in ("recommend", "recommend_complex"):
        tool = "recommend_by_budget"
    if tool not in TOOL_NAMES:
        raise ApiError("INVALID_ARGUMENT", f"Unknown tool '{sanitize_text(tool, 40)}'. Use one of: {', '.join(TOOL_NAMES)}")
    if isinstance(raw.get("args"), dict):
        args = dict(raw["args"])
    else:
        args = {k: v for k, v in raw.items() if k not in ("tool", "mode", "args", "chargeEventName")}
    args = {k: v for k, v in args.items() if k in ALLOWED_KEYS[tool] and v is not None}
    return tool, args


def run_tool(ds: Dataset, raw_input: dict) -> dict:
    tool, args = normalize_input(raw_input)
    return call_tool(ds, tool, args)


def _read_local_input(ns) -> dict:
    if ns.args:
        d = json.loads(ns.args)
        if ns.tool:
            d.setdefault("tool", ns.tool)
        return d
    if ns.input:
        with open(ns.input, encoding="utf-8") as f:
            return json.load(f)
    if os.environ.get("ACTOR_INPUT"):
        return json.loads(os.environ["ACTOR_INPUT"])
    if not sys.stdin.isatty():
        data = sys.stdin.read().strip()
        if data:
            return json.loads(data)
    for cand in ("INPUT.json", os.path.join(os.path.dirname(os.path.abspath(__file__)), "INPUT.json")):
        if os.path.isfile(cand):
            with open(cand, encoding="utf-8") as f:
                return json.load(f)
    return {"tool": "list_regions"}


async def _run_on_apify() -> int:
    from apify import Actor  # imported lazily: only present inside the Apify container

    async with Actor:
        raw_input = (await Actor.get_input()) or {}
        tool, args = normalize_input(raw_input)
        ds = Dataset()
        try:
            payload = call_tool(ds, tool, args)
        except ApiError as e:
            payload = {"ok": False, "tool": tool, "error": e.to_dict(), "meta": ds.meta_block()}
            await Actor.set_value("OUTPUT", payload)
            await Actor.fail(status_message=f"kr-apt-school-mcp: {e.code}: {e.message}")
            return 1
        await Actor.push_data(payload)
        await Actor.set_value("OUTPUT", payload)
        event = EVENT_BY_TOOL.get(tool)
        if event:
            try:
                await Actor.charge(event_name=event, count=1)
            except TypeError:
                try:
                    await Actor.charge(event)
                except Exception as ce:  # event not configured yet -> never fail the request
                    print(f"[charge] event '{event}' not charged: {ce}", file=sys.stderr)
            except Exception as ce:
                print(f"[charge] event '{event}' not charged: {ce}", file=sys.stderr)
        print(json.dumps({"ok": True, "tool": tool, "items": len(payload.get("results", [])) if isinstance(payload.get("results"), list) else 1}, ensure_ascii=False))
        return 0


def _api_request(method: str, url: str, body=None, content_type="application/json"):
    import urllib.error
    import urllib.request

    data = None
    headers = {"Authorization": f"Bearer {os.environ.get('APIFY_TOKEN', '')}"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as r:
        raw = r.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else None


def _run_on_apify_rest() -> int:
    """Zero-dependency platform mode using the Apify REST API (used when the SDK is absent)."""
    token = os.environ.get("APIFY_TOKEN", "")
    store_id = os.environ.get("APIFY_DEFAULT_KEY_VALUE_STORE_ID") or os.environ.get("ACTOR_KEY_VALUE_STORE_ID")
    dataset_id = os.environ.get("APIFY_DEFAULT_DATASET_ID") or os.environ.get("ACTOR_DEFAULT_DATASET_ID")
    api = "https://api.apify.com/v2"
    if store_id:
        raw_input = _api_request("GET", f"{api}/key-value-stores/{store_id}/records/INPUT?token={token}") or {}
    else:
        raw_input = json.loads(os.environ.get("ACTOR_INPUT") or "{}")
    tool, args = normalize_input(raw_input)
    ds = Dataset()
    try:
        payload = call_tool(ds, tool, args)
        ok = True
    except ApiError as e:
        payload = {"ok": False, "tool": tool, "error": e.to_dict(), "meta": ds.meta_block()}
        ok = False
    if dataset_id:
        try:
            _api_request("POST", f"{api}/datasets/{dataset_id}/items?token={token}", [payload])
        except Exception as e:
            print(f"[apify] push_data failed: {e}", file=sys.stderr)
    if store_id:
        try:
            _api_request("PUT", f"{api}/key-value-stores/{store_id}/records/OUTPUT?token={token}", payload)
        except Exception as e:
            print(f"[apify] set_value OUTPUT failed: {e}", file=sys.stderr)
    if ok:
        charge_tool(tool)
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=f"{PRODUCT} Actor entrypoint")
    parser.add_argument("--input", help="path to an input JSON file (local run)")
    parser.add_argument("--tool", help="tool name for local --args runs")
    parser.add_argument("--args", help="JSON arguments object for local runs")
    parser.add_argument("--pretty", action="store_true", help="pretty-print local output")
    ns = parser.parse_args(argv)

    # 1) Server Actor / standby mode (Apify, Smithery, MCPize, plain PORT container)
    web_port = (
        os.environ.get("ACTOR_WEB_SERVER_PORT")
        or os.environ.get("ACTOR_STANDBY_PORT")
        or os.environ.get("PORT")
    )
    if web_port and not (ns.input or ns.tool or ns.args):
        from kr_apt_mcp.server_http import run_http
        run_http(host="0.0.0.0", port=int(web_port))
        return 0

    # 2) Apify platform run
    at_home = os.environ.get("APIFY_IS_AT_HOME") == "1" and os.environ.get("APIFY_TOKEN")
    if at_home and not (ns.input or ns.tool or ns.args):
        try:
            import apify  # noqa: F401
            return asyncio.run(_run_on_apify())
        except Exception as e:  # SDK not installed / init failure -> zero-dependency REST mode
            print(f"[kr-apt-school-mcp] Apify SDK path unavailable ({e}); using REST API mode.", file=sys.stderr)
            return _run_on_apify_rest()

    # 3) Local run
    try:
        raw_input = _read_local_input(ns)
        ds = Dataset()
        payload = run_tool(ds, raw_input)
        if payload.get("ok"):
            tool = payload.get("tool")
            if tool:
                charge_tool(tool)  # no-op outside Apify (no APIFY_TOKEN/run id)
        print(json.dumps(payload, ensure_ascii=False, indent=2 if ns.pretty else None))
        return 0 if payload.get("ok") else 1
    except ApiError as e:
        print(json.dumps({"ok": False, "error": e.to_dict()}, ensure_ascii=False))
        return 1
    except (json.JSONDecodeError, TypeError):
        print(json.dumps({"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": "Invalid JSON input or arguments."}}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
