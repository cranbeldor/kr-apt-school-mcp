"""Model Context Protocol (JSON-RPC 2.0) handler — dual-era, read-only.

Supports:
  * MCP 2026-07-28 "modern" stateless protocol
      - per-request metadata in params._meta
        (io.modelcontextprotocol/protocolVersion, clientInfo, clientCapabilities)
      - server/discover (MUST be implemented by servers)
      - every result carries resultType "complete" and
        _meta["io.modelcontextprotocol/serverInfo"]
      - CacheableResult fields (ttlMs, cacheScope) on discover / list / read / prompts
      - initialize / ping / session ids removed
  * Legacy initialize-based protocol versions:
      2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05
    (responses keep the legacy shape without resultType).

Shared by the stdio and HTTP/SSE transports. All tools are strictly read-only.
No third-party dependencies.
"""
from __future__ import annotations

import json
import sys
import uuid
from typing import Any, Dict, List, Optional, Union

from . import PRODUCT, __version__
from .data import ApiError, Dataset
from .schema import TOOLS, TOOL_NAMES, call_tool, sanitize_text

MODERN_PROTOCOL = "2026-07-28"
LEGACY_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SUPPORTED_PROTOCOLS = (MODERN_PROTOCOL,) + LEGACY_PROTOCOLS
DEFAULT_LEGACY_PROTOCOL = "2025-06-18"

CACHE_TTL_MS = 3600000  # static dataset snapshot; clients may cache list/read results for 1 hour

# MCP 2026-07-28 protocol-defined JSON-RPC error codes
HEADER_MISMATCH = -32020
UNSUPPORTED_PROTOCOL_VERSION = -32022

META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
META_CLIENT_CAPS = "io.modelcontextprotocol/clientCapabilities"
META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"

INSTRUCTIONS = (
    "kr-apt-school-mcp serves a 2026-12-23 normalized snapshot of 12,498 apartment complexes in 93 city/district "
    "regions of Seoul, Gyeonggi, Incheon, Busan, Daegu, Daejeon, Gwangju, Ulsan and Sejong, South Korea: MOLIT resale/lease prices, K-apt maintenance fees & parking, assigned elementary "
    "schools, schoolinfo advancement rates, academy counts, transit and living amenities, and transparent 0-100 "
    "percentile scores. Start with list_regions if you need region ids. All tools are read-only and require no API "
    "key inside this server. Scores are relative reference indices, not quality rankings or appraisals. "
    "Every complex card carries exact deep links into the companion 학군 pSEO pages (url = "
    "https://hakgun.pages.dev/apt/{complex_id}/, region_url, dong_url) and fee_meter_url (관리비미터) when available; "
    "every response includes top-level 'links' CTA (wizard https://hakgun.pages.dev/#recommendHero, 관리비미터, "
    "리틀리 https://litt.ly/cranbeldor). All companion sites are free (0 KRW)."
)

RESOURCES = [
    {"uri": "kr-apt://meta", "name": "Dataset metadata, coverage, score definitions, field dictionary", "mimeType": "application/json"},
    {"uri": "kr-apt://sources", "name": "Source and license registry (MOLIT, K-apt, schoolinfo, OSM ODbL, ...)", "mimeType": "application/json"},
]

MODERN_CAPABILITIES = {
    "tools": {"listChanged": False},
    "resources": {"subscribe": False, "listChanged": False},
}


def _error_response(req_id: Any, code: int, message: str, data: Any = None) -> dict:
    err: dict = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _valid_id(value: Any) -> bool:
    """JSON-RPC id: string (bounded), integer, or null. Never a bool/list/dict or unbounded string."""
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return True
    if isinstance(value, str):
        return len(value) <= 128 and not any(ord(c) < 0x20 for c in value)
    return False


def _server_meta() -> dict:
    return {META_SERVER_INFO: {"name": PRODUCT, "version": __version__}}


def _cache_fields() -> dict:
    return {"ttlMs": CACHE_TTL_MS, "cacheScope": "public"}


def message_protocol_version(message: Any) -> Optional[str]:
    """Return params._meta['io.modelcontextprotocol/protocolVersion'] when present."""
    if not isinstance(message, dict):
        return None
    params = message.get("params")
    if not isinstance(params, dict):
        return None
    meta = params.get("_meta")
    if isinstance(meta, dict):
        pv = meta.get(META_VERSION)
        if isinstance(pv, str):
            return pv
    return None


def is_modern_message(message: Any) -> bool:
    """Heuristic for transports without HTTP headers (stdio): a request is 2026-07-28 style when it
    carries per-request _meta protocolVersion or calls server/discover."""
    if not isinstance(message, dict):
        return False
    if message.get("method") == "server/discover":
        return True
    return message_protocol_version(message) is not None


class McpHandler:
    def __init__(self, ds: Dataset):
        self.ds = ds

    # ------------------------------------------------------------------ public
    def handle(self, message: Any, modern: Optional[bool] = None) -> Optional[Union[dict, List[dict]]]:
        """Handle one JSON-RPC message or a legacy batch. Returns None for notifications.

        modern=True  -> serve as MCP 2026-07-28 (stateless modern semantics)
        modern=False -> serve as a legacy initialize-based protocol version
        modern=None  -> auto-detect from the message (stdio / headerless transports)
        """
        if modern is None:
            modern = is_modern_message(message)
        if modern:
            return self._handle_modern(message)
        return self._handle_legacy(message)

    # ------------------------------------------------------------------ modern (2026-07-28)
    def _handle_modern(self, message: Any) -> Optional[Union[dict, List[dict]]]:
        if isinstance(message, list):
            return _error_response(None, -32600, f"Invalid Request: JSON-RPC batch is not supported in {MODERN_PROTOCOL}")
        if not isinstance(message, dict):
            return _error_response(None, -32600, "Invalid Request: expected a JSON object")
        req_id = message.get("id")
        is_notification = "id" not in message
        if not _valid_id(req_id):
            return _error_response(None, -32600, "Invalid Request: invalid id (string <=128 chars or integer)")
        if message.get("jsonrpc") not in (None, "2.0"):
            return _error_response(req_id, -32600, "Invalid Request: jsonrpc must be 2.0")
        method = message.get("method")
        if not isinstance(method, str) or len(method) > 100:
            if is_notification:
                return None
            return _error_response(req_id, -32600, "Invalid Request: missing method")
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _error_response(req_id, -32602, "Invalid params: expected an object")
        meta = params.get("_meta")
        if meta is None:
            meta = {}
        if not isinstance(meta, dict):
            return _error_response(req_id, -32602, "Invalid params: _meta must be an object")
        pv = meta.get(META_VERSION)
        if pv is None:
            if method == "server/discover":
                pv = MODERN_PROTOCOL
            else:
                return _error_response(
                    req_id, -32602,
                    f"Invalid params: params._meta['{META_VERSION}'] is required in {MODERN_PROTOCOL}",
                )
        if pv != MODERN_PROTOCOL:
            return _error_response(
                req_id, UNSUPPORTED_PROTOCOL_VERSION, "Unsupported protocol version",
                {"supported": list(SUPPORTED_PROTOCOLS), "requested": sanitize_text(pv, 40)},
            )
        if is_notification:
            # 2026-07-28 defines no client-to-server notifications over Streamable HTTP.
            return None

        if method == "server/discover":
            result = {
                "resultType": "complete",
                "supportedVersions": list(SUPPORTED_PROTOCOLS),
                "capabilities": MODERN_CAPABILITIES,
                "instructions": INSTRUCTIONS,
                "_meta": _server_meta(),
                **_cache_fields(),
            }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        if method == "tools/list":
            result = {"resultType": "complete", "tools": TOOLS, "_meta": _server_meta(), **_cache_fields()}
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        if method == "tools/call":
            return self._tools_call(req_id, params, modern=True)

        if method == "resources/list":
            result = {"resultType": "complete", "resources": RESOURCES, "_meta": _server_meta(), **_cache_fields()}
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        if method == "resources/read":
            return self._resources_read(req_id, params, modern=True)

        if method == "prompts/list":
            result = {"resultType": "complete", "prompts": [], "_meta": _server_meta(), **_cache_fields()}
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        # Removed in 2026-07-28: initialize, ping, logging/setLevel, resources/subscribe, ...
        return _error_response(req_id, -32601, f"Method not found: {sanitize_text(method, 60)}")

    # ------------------------------------------------------------------ legacy (<= 2025-11-25)
    def _handle_legacy(self, message: Any) -> Optional[Union[dict, List[dict]]]:
        """Handle one JSON-RPC message or a batch. Returns None for notifications."""
        if isinstance(message, list):
            if not message:
                return _error_response(None, -32600, "Invalid Request: empty batch")
            if len(message) > 20:
                return _error_response(None, -32600, "Invalid Request: batch too large (max 20)")
            out = []
            for m in message:
                r = self._handle_legacy(m)
                if r is not None:
                    out.append(r)
            return out or None
        if not isinstance(message, dict):
            return _error_response(None, -32600, "Invalid Request: expected a JSON object")
        req_id = message.get("id")
        if not _valid_id(req_id):
            return _error_response(None, -32600, "Invalid Request: invalid id")
        if message.get("jsonrpc") not in (None, "2.0"):
            return _error_response(req_id, -32600, "Invalid Request: jsonrpc must be 2.0")
        method = message.get("method")
        is_notification = "id" not in message
        if not isinstance(method, str) or len(method) > 100:
            if is_notification:
                return None
            return _error_response(req_id, -32600, "Invalid Request: missing method")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            params = {}

        # notifications (no id): no response
        if method in ("notifications/initialized", "notifications/cancelled", "notifications/roots/list_changed"):
            return None
        if is_notification and method.startswith("notifications/"):
            return None

        if method == "initialize":
            requested = params.get("protocolVersion") if isinstance(params, dict) else None
            pv = requested if requested in SUPPORTED_PROTOCOLS else DEFAULT_LEGACY_PROTOCOL
            result = {
                "protocolVersion": pv,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
                "serverInfo": {"name": PRODUCT, "version": __version__},
                "instructions": INSTRUCTIONS,
            }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

        if method == "tools/call":
            return self._tools_call(req_id, params, modern=False)

        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": RESOURCES}}

        if method == "resources/read":
            return self._resources_read(req_id, params, modern=False)

        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}

        if is_notification:
            return None
        return _error_response(req_id, -32601, f"Method not found: {sanitize_text(method, 60)}")

    # ------------------------------------------------------------------ shared methods
    def _resources_read(self, req_id: Any, params: Any, modern: bool) -> dict:
        uri = params.get("uri") if isinstance(params, dict) else None
        if not isinstance(uri, str) or len(uri) > 200 or any(ord(c) < 0x20 for c in uri):
            return _error_response(req_id, -32602, "Invalid params: 'uri' must be a string (max 200 chars).")
        if uri == "kr-apt://meta":
            body = self.ds.public_meta()
        elif uri == "kr-apt://sources":
            body = {"sources": self.ds.sources}
        else:
            code = -32602 if modern else -32002
            return _error_response(req_id, code, f"Resource not found: {sanitize_text(uri, 80)}")
        result: Dict[str, Any] = {
            "contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(body, ensure_ascii=False)}]
        }
        if modern:
            result.update({"resultType": "complete", "_meta": _server_meta(), **_cache_fields()})
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    # ------------------------------------------------------------------ tools/call
    def _tools_call(self, req_id: Any, params: Any, modern: bool = False) -> dict:
        if not isinstance(params, dict):
            return _error_response(req_id, -32602, "Invalid params: expected an object")
        name = params.get("name")
        if not isinstance(name, str) or name not in TOOL_NAMES:
            shown = sanitize_text(name, 40) if isinstance(name, str) else "?"
            # Protocol-level error: unknown tool name is invalid params (JSON-RPC -32602).
            return _error_response(req_id, -32602, f"Unknown tool: {shown}. Available: {', '.join(TOOL_NAMES)}")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        try:
            if not isinstance(arguments, dict):
                raise ApiError("INVALID_ARGUMENT", "arguments must be a JSON object.")
            payload = call_tool(self.ds, name, arguments)
            text = json.dumps(payload, ensure_ascii=False, allow_nan=False)
            result: Dict[str, Any] = {
                "content": [{"type": "text", "text": text}],
                "structuredContent": payload,
                "isError": False,
            }
            if modern:
                result.update({"resultType": "complete", "_meta": _server_meta()})
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except ApiError as e:
            payload = {"ok": False, "tool": name, "error": e.to_dict(), "links": self.ds.cta_links(), "meta": self.ds.meta_block()}
        except Exception:
            err_id = uuid.uuid4().hex[:8]
            print(f"[mcp] internal error {err_id} in tools/call {name}", file=sys.stderr, flush=True)
            payload = {
                "ok": False, "tool": name,
                "error": {"code": "INTERNAL_ERROR", "message": f"Internal server error (ref {err_id})."},
                "links": self.ds.cta_links(),
                "meta": self.ds.meta_block(),
            }
        # On errors omit structuredContent so it is never validated against the success outputSchema.
        result = {
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            "isError": True,
        }
        if modern:
            result.update({"resultType": "complete", "_meta": _server_meta()})
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
