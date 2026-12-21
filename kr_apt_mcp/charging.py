"""Optional Apify Pay-Per-Event (PPE) charging helper.

Uses the official Apify charge API directly (stdlib urllib) so the package keeps zero
dependencies and works both in a normal Apify Actor run and in a multi-tenant Server Actor.

Charging only happens when the Actor runs ON the Apify platform (APIFY_TOKEN + run id are
injected automatically). Locally it is a no-op. Configure the matching events in Apify
Console > Actor > Monetization before enabling paid pricing (see README "Pricing").

  event names: search-complex / get-complex-metrics / recommend-by-budget
  list_regions is free (no event).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import urllib.error
import urllib.request
import uuid

EVENT_BY_TOOL = {
    "search_complex": os.environ.get("KR_APT_MCP_EVENT_SEARCH", "search-complex"),
    "get_complex_metrics": os.environ.get("KR_APT_MCP_EVENT_METRICS", "get-complex-metrics"),
    "recommend_by_budget": os.environ.get("KR_APT_MCP_EVENT_RECOMMEND", "recommend-by-budget"),
}

_warned = set()
_warn_lock = threading.Lock()
_stats = {"charged_ok": 0, "failed": 0}


def get_charge_stats() -> dict:
    token = os.environ.get("APIFY_TOKEN")
    run_id = os.environ.get("APIFY_ACTOR_RUN_ID") or os.environ.get("ACTOR_RUN_ID")
    return {
        "apify_run_detected": bool(token and run_id),
        "charging_disabled": os.environ.get("KR_APT_MCP_DISABLE_CHARGE", "0").lower() in ("1", "true", "yes"),
        "events": dict(EVENT_BY_TOOL),
        "charged_ok": _stats["charged_ok"],
        "failed": _stats["failed"],
    }


def _warn_once(key: str, msg: str) -> None:
    with _warn_lock:
        if key in _warned:
            return
        _warned.add(key)
    print(f"[charge] {msg}", file=sys.stderr, flush=True)


def charge_tool(tool_name: str, request_id: str | None = None) -> bool:
    """Charge one PPE event for a successful tool call. Never raises."""
    if os.environ.get("KR_APT_MCP_DISABLE_CHARGE", "0").lower() in ("1", "true", "yes"):
        return False
    event = EVENT_BY_TOOL.get(tool_name)
    if not event:
        return False
    token = os.environ.get("APIFY_TOKEN")
    run_id = os.environ.get("APIFY_ACTOR_RUN_ID") or os.environ.get("ACTOR_RUN_ID")
    if not (token and run_id):
        return False
    body = {"eventName": event, "count": 1}
    if request_id:
        body["requestId"] = request_id
    req = urllib.request.Request(
        f"https://api.apify.com/v2/actor-runs/{run_id}/charge",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "idempotency-key": f"{uuid.uuid4()}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            if 200 <= r.status < 300:
                _stats["charged_ok"] += 1
                return True
            _stats["failed"] += 1
            return False
    except urllib.error.HTTPError as e:
        _stats["failed"] += 1
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:200]
        except Exception:
            pass
        _warn_once(f"{event}:{e.code}", f"charge event '{event}' failed HTTP {e.code} (is the event configured in Monetization?): {detail}")
    except Exception as e:  # network/timeout — never fail the user's request
        _stats["failed"] += 1
        _warn_once(f"{event}:exc", f"charge event '{event}' failed: {e}")
    return False
