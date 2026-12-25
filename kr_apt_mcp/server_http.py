"""HTTP server for kr-apt-school-mcp.

Serves:
  * REST JSON API under /v1/* (RapidAPI-ready, CORS enabled)
  * MCP Streamable HTTP endpoint at POST /mcp — dual-era, stateless:
      - MCP 2026-07-28 modern protocol (per-request _meta, server/discover,
        MCP-Protocol-Version / Mcp-Method / Mcp-Name headers, resultType "complete")
      - Legacy initialize-based clients (2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05)
  * Legacy MCP HTTP+SSE transport at GET /sse + POST /messages
  * /health, /healthz, /v1/meta, /v1/sources, /openapi.yaml, /llms.txt

Standard library only (ThreadingHTTPServer). Works as an Apify Server Actor
(listens on ACTOR_WEB_SERVER_PORT with usesStandbyMode + webServerMcpPath "/mcp")
and on Smithery / MCPize containers (PORT env).

Security posture (100% read-only):
  * No write endpoints, no user-controlled filesystem paths, no upstream network calls.
  * Strict JSON parsing: application/json only, no NaN/Infinity, depth/node limits, 64 KB body cap.
  * Strict input validation (schema.py + data.py); error messages are bounded/sanitized and
    raw exceptions / stack traces are never returned to clients.
  * Per-IP sliding-window rate limit (default 120 req/min), socket read timeout (default 15 s),
    concurrent-connection cap (default 64), SSE session cap (50).
  * Origin / DNS-rebinding check on MCP endpoints, constant-time auth compare, no server banner leak.
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import queue
import socket
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from . import PRODUCT, __version__
from .charging import charge_tool, get_charge_stats
from .data import ApiError, Dataset
from .mcp import (
    HEADER_MISMATCH,
    LEGACY_PROTOCOLS,
    MODERN_PROTOCOL,
    SUPPORTED_PROTOCOLS,
    UNSUPPORTED_PROTOCOL_VERSION,
    McpHandler,
    message_protocol_version,
)
from .schema import TOOL_NAMES, call_tool, sanitize_text

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_BODY_BYTES = 64 * 1024  # 64 KB
MAX_QUERY_STRING = 2048
MAX_JSON_DEPTH = 8
MAX_JSON_NODES = 50000
MAX_PARAMS = 32
MAX_SSE_SESSIONS = 50
SSE_IDLE_TIMEOUT_S = 300
DEFAULT_RATE_LIMIT_PER_MIN = 120
DEFAULT_REQUEST_TIMEOUT_S = 15
DEFAULT_MAX_CONCURRENT = 64

SEARCH_PARAMS = {
    "q", "sido", "region", "budget_max_eok", "budget_min_eok", "min_school_score", "min_balance_score",
    "max_maint_fee_84", "min_households", "built_after", "max_station_walk_min", "sort", "limit", "offset",
}
METRICS_PARAMS = {"id", "kapt_code", "name"}
RECOMMEND_PARAMS = {"budget_eok", "sido", "region", "age_profile", "school_weight", "weights", "min_households", "built_after", "min_sale_count_3m", "limit", "offset"}
REGIONS_PARAMS = {"sido"}
POST_API_PATHS = {"/v1/search_complex", "/v1/get_complex_metrics", "/v1/complex", "/v1/recommend_by_budget"}


def _reject_json_constant(value: str) -> None:
    raise ValueError("non-finite number")


def _check_json_shape(obj: Any) -> None:
    """Bound nesting depth and total node count of a parsed JSON value (DoS guard)."""
    stack = [(obj, 0)]
    nodes = 0
    while stack:
        cur, depth = stack.pop()
        nodes += 1
        if nodes > MAX_JSON_NODES:
            raise ApiError("INVALID_JSON", "Request body has too many values.", 400)
        if depth > MAX_JSON_DEPTH:
            raise ApiError("INVALID_JSON", "Request body is nested too deeply.", 400)
        if isinstance(cur, dict):
            if len(cur) > 1000:
                raise ApiError("INVALID_JSON", "Object has too many keys.", 400)
            for v in cur.values():
                stack.append((v, depth + 1))
        elif isinstance(cur, list):
            if len(cur) > 1000:
                raise ApiError("INVALID_JSON", "Array has too many items.", 400)
            for v in cur:
                stack.append((v, depth + 1))


def decode_mcp_header_value(raw: str) -> Optional[str]:
    """Decode an Mcp-Name header value (plain ASCII or =?base64?<b64>?= sentinel, 2026-07-28 §Value Encoding)."""
    v = (raw or "").strip()
    if v.startswith("=?base64?") and v.endswith("?="):
        payload = v[len("=?base64?"):-2]
        try:
            return base64.b64decode(payload.encode("ascii"), validate=True).decode("utf-8")
        except Exception:
            return None
    if any((ord(c) < 0x20 and c != "\t") or ord(c) > 0x7E for c in v):
        return None
    return v


class HttpConfig:
    def __init__(self, api_key: Optional[str] = None, rapidapi_proxy_secret: Optional[str] = None,
                 allowed_origins: Optional[str] = None, rate_limit_per_min: Optional[int] = None,
                 rapidapi_daily_per_user: int = 0, request_timeout_s: Optional[float] = None,
                 max_concurrent: Optional[int] = None):
        self.api_key = api_key
        self.rapidapi_proxy_secret = rapidapi_proxy_secret
        self.allowed_origins = {o.strip().lower() for o in (allowed_origins or "").split(",") if o.strip()}
        self.rate_limit_per_min = DEFAULT_RATE_LIMIT_PER_MIN if rate_limit_per_min is None else int(rate_limit_per_min)
        # Optional per-user daily cap for RapidAPI traffic (keyed by the X-RapidAPI-User header
        # injected by RapidAPI). 0 = off. Helps prevent a single monthly tier from being used
        # to bulk-enumerate the whole dataset in one session.
        self.rapidapi_daily_per_user = int(rapidapi_daily_per_user or 0)
        self.request_timeout_s = float(DEFAULT_REQUEST_TIMEOUT_S if request_timeout_s is None else request_timeout_s)
        self.max_concurrent = max(1, int(DEFAULT_MAX_CONCURRENT if max_concurrent is None else max_concurrent))


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, addr, ds: Dataset, config: HttpConfig):
        super().__init__(addr, RequestHandler)
        self.ds = ds
        self.mcp = McpHandler(ds)
        self.config = config
        self.sse_sessions: Dict[str, "queue.Queue[Any]"] = {}
        self.sse_lock = threading.Lock()
        self.rate_lock = threading.Lock()
        self.rate_hits: Dict[str, list] = {}
        self.user_quota_lock = threading.Lock()
        self.user_quota: Dict[str, list] = {}  # user -> [utc_date, count]
        self._conn_lock = threading.Lock()
        self._active_connections = 0

    # ------------------------------------------------------------------ connection cap
    def process_request(self, request, client_address):
        with self._conn_lock:
            if self._active_connections >= self.config.max_concurrent:
                over = True
            else:
                self._active_connections += 1
                over = False
        if over:
            body = b'{"ok":false,"error":{"code":"SERVER_BUSY","message":"Too many concurrent connections. Retry shortly."}}'
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Content-Type: application/json; charset=utf-8\r\n"
                    b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n"
                    b"Retry-After: 5\r\nConnection: close\r\n"
                    b"X-Content-Type-Options: nosniff\r\n\r\n" + body
                )
            except OSError:
                pass
            finally:
                try:
                    request.close()
                except OSError:
                    pass
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            with self._conn_lock:
                self._active_connections = max(0, self._active_connections - 1)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._conn_lock:
                self._active_connections = max(0, self._active_connections - 1)


class RequestHandler(BaseHTTPRequestHandler):
    server_version = f"{PRODUCT}/{__version__}"
    sys_version = ""  # do not advertise the Python runtime version
    protocol_version = "HTTP/1.1"
    timeout = DEFAULT_REQUEST_TIMEOUT_S

    # ------------------------------------------------------------------ utils
    def version_string(self):
        return self.server_version

    def setup(self):
        # Socket timeout guard (slowloris-proof body/header reads; also caps SSE writes).
        self.timeout = float(self.server.config.request_timeout_s)  # type: ignore[attr-defined]
        super().setup()

    def log_message(self, fmt, *args):
        sys.stderr.write("[http] %s - %s\n" % (self.address_string(), fmt % args))

    @property
    def ds(self) -> Dataset:
        return self.server.ds  # type: ignore[attr-defined]

    @property
    def cfg(self) -> HttpConfig:
        return self.server.config  # type: ignore[attr-defined]

    def _start(self):
        self._t0 = time.perf_counter()
        self._rl_remaining: Optional[int] = None

    def _elapsed_ms(self) -> str:
        return f"{(time.perf_counter() - getattr(self, '_t0', time.perf_counter())) * 1000:.2f}"

    def _cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Accept, Authorization, x-api-key, x-rapidapi-key, x-rapidapi-host, "
            "X-RapidAPI-User, MCP-Protocol-Version, Mcp-Method, Mcp-Name, Last-Event-ID",
        )
        self.send_header(
            "Access-Control-Expose-Headers",
            "X-Elapsed-Ms, X-RateLimit-Limit, X-RateLimit-Remaining, Retry-After",
        )
        self.send_header("Access-Control-Max-Age", "86400")

    def _security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")

    def _rate_headers(self):
        limit = self.cfg.rate_limit_per_min
        rem = getattr(self, "_rl_remaining", None)
        if limit > 0 and rem is not None:
            self.send_header("X-RateLimit-Limit", str(limit))
            self.send_header("X-RateLimit-Remaining", str(rem))

    def _send_json(self, status: int, obj: Any, headers: Optional[Dict[str, str]] = None):
        body = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Elapsed-Ms", self._elapsed_ms())
        self.send_header("Cache-Control", "no-store")
        if status == 429:
            self.send_header("Retry-After", "60")
        self._rate_headers()
        self._cors_headers()
        self._security_headers()
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(body)

    def _send_text(self, status: int, text: str, content_type: str):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Elapsed-Ms", self._elapsed_ms())
        self._cors_headers()
        self._security_headers()
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(body)

    def _send_empty(self, status: int, extra_headers: Optional[Dict[str, str]] = None):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self._cors_headers()
        self._security_headers()
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _send_json_rpc_error(self, status: int, req_id: Any, code: int, message: str, data: Any = None):
        err: Dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        self._send_json(status, {"jsonrpc": "2.0", "id": req_id, "error": err})

    def send_error(self, code, message=None, explain=None):
        """Never emit the stdlib HTML error page (avoids banner/version and reflected-text leaks)."""
        try:
            short = message or self.responses.get(code, ("Error",))[0]
        except Exception:
            short = "Error"
        body = json.dumps({"ok": False, "error": {"code": "HTTP_ERROR", "message": str(short)[:100]}}).encode("utf-8")
        try:
            self.send_response(code, message)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD" and code >= 200 and code not in (204, 205, 304):
                self.wfile.write(body)
        except OSError:
            pass

    def _authorized(self) -> bool:
        if not self.cfg.api_key and not self.cfg.rapidapi_proxy_secret:
            return True
        if self.cfg.api_key and hmac.compare_digest(self.headers.get("x-api-key") or "", self.cfg.api_key):
            return True
        if self.cfg.rapidapi_proxy_secret and hmac.compare_digest(
            self.headers.get("X-RapidAPI-Proxy-Secret") or "", self.cfg.rapidapi_proxy_secret
        ):
            return True
        return False

    def _rapidapi_daily_exceeded(self) -> bool:
        """Per-RapidAPI-user daily request cap (uses X-RapidAPI-User header). 0 = disabled."""
        limit = getattr(self.cfg, "rapidapi_daily_per_user", 0) or 0
        if limit <= 0:
            return False
        secret_ok = bool(self.cfg.rapidapi_proxy_secret) and hmac.compare_digest(
            self.headers.get("X-RapidAPI-Proxy-Secret") or "", self.cfg.rapidapi_proxy_secret
        )
        user = (self.headers.get("X-RapidAPI-User") or "").strip()[:100]
        if not secret_ok and not user:
            return False
        key = user or "rapidapi-proxy"
        day = time.strftime("%Y-%m-%d", time.gmtime())
        with self.server.user_quota_lock:  # type: ignore[attr-defined]
            rec = self.server.user_quota.get(key)  # type: ignore[attr-defined]
            if not rec or rec[0] != day:
                rec = [day, 0]
                self.server.user_quota[key] = rec  # type: ignore[attr-defined]
            rec[1] += 1
            return rec[1] > limit

    def _origin_ok(self) -> bool:
        """DNS-rebinding protection for MCP endpoints (Origin must be same-host, loopback, or allowlisted)."""
        origin = self.headers.get("Origin")
        if not origin:
            return True  # non-browser MCP clients do not send Origin
        o = origin.strip().lower()
        if len(o) > 512:
            return False
        if o in self.cfg.allowed_origins:
            return True
        try:
            op = urlparse(o)
        except Exception:
            return False
        if op.hostname in ("localhost", "127.0.0.1", "::1"):
            return True
        host = (self.headers.get("Host") or "").strip().lower()
        if host and op.netloc == host:
            return True
        return False

    def _rate_limited(self) -> bool:
        limit = self.cfg.rate_limit_per_min
        if limit <= 0:
            return False
        key = self.client_address[0] if self.client_address else "unknown"
        now = time.time()
        with self.server.rate_lock:  # type: ignore[attr-defined]
            hits = self.server.rate_hits.get(key, [])  # type: ignore[attr-defined]
            hits = [t for t in hits if now - t < 60.0]
            if len(hits) >= limit:
                self.server.rate_hits[key] = hits  # type: ignore[attr-defined]
                self._rl_remaining = 0
                return True
            hits.append(now)
            self.server.rate_hits[key] = hits  # type: ignore[attr-defined]
            self._rl_remaining = max(0, limit - len(hits))
            if len(self.server.rate_hits) > 4096:  # type: ignore[attr-defined]
                stale = [k for k, v in self.server.rate_hits.items() if not v or now - v[-1] >= 60.0]  # type: ignore[attr-defined]
                for k in stale:
                    self.server.rate_hits.pop(k, None)  # type: ignore[attr-defined]
        return False

    def _guard_common(self) -> bool:
        """URI length, rate limit, auth and RapidAPI daily quota. Returns True if the request must stop."""
        if len(self.path or "") > MAX_QUERY_STRING:
            self._send_json(414, {"ok": False, "error": {"code": "URI_TOO_LONG", "message": "Request URI too long."}})
            return True
        if self._rate_limited():
            self._send_json(429, {"ok": False, "error": {"code": "RATE_LIMITED", "message": "Too many requests. Slow down or upgrade your plan."}})
            return True
        if not self._authorized():
            self._send_json(401, {"ok": False, "error": {"code": "UNAUTHORIZED", "message": "Provide a valid x-api-key header (or a valid RapidAPI proxy secret)."}})
            return True
        if self._rapidapi_daily_exceeded():
            self._send_json(429, {"ok": False, "error": {"code": "RATE_LIMITED", "message": "Daily request quota exceeded for this RapidAPI user. Upgrade your RapidAPI plan or try again tomorrow (UTC)."}})
            return True
        return False

    def _json_content_type_ok(self) -> bool:
        ct = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        return ct == "application/json"

    def _read_json_body(self) -> Any:
        if self.headers.get("Transfer-Encoding"):
            raise ApiError("INVALID_REQUEST", "Transfer-Encoding is not supported; send a Content-Length request body.", 400)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError("INVALID_REQUEST", "Invalid Content-Length header.", 400)
        if length < 0:
            raise ApiError("INVALID_REQUEST", "Invalid Content-Length header.", 400)
        if length > MAX_BODY_BYTES:
            raise ApiError("INVALID_REQUEST", f"Request body too large (max {MAX_BODY_BYTES // 1024} KB).", 413)
        try:
            raw = self.rfile.read(length) if length else b""
        except (TimeoutError, socket.timeout, OSError):
            raise ApiError("REQUEST_TIMEOUT", f"Timed out while reading the request body (limit {self.cfg.request_timeout_s:g} s).", 408)
        if not raw:
            return {}
        try:
            obj = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise ApiError("INVALID_JSON", "Request body is not valid JSON.", 400)
        _check_json_shape(obj)
        return obj

    def _query_flat(self) -> Dict[str, str]:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query, keep_blank_values=False)
        if len(qs) > MAX_PARAMS:
            raise ApiError("INVALID_ARGUMENT", f"Too many query parameters (max {MAX_PARAMS}).", 400)
        return {k: v[-1] for k, v in qs.items() if v}

    @staticmethod
    def _pick(params: Dict[str, Any], allowed: set, strict: bool = True) -> Dict[str, Any]:
        if strict:
            unknown = [k for k in params if k not in allowed]
            if unknown:
                shown = ", ".join(sanitize_text(k, 30) for k in sorted(unknown, key=str)[:5])
                raise ApiError("INVALID_ARGUMENT", f"Unknown parameter(s): {shown}.", 400)
        out = {}
        for k in allowed:
            if k in params and params[k] is not None and params[k] != "":
                out[k] = params[k]
        if "weights" in out and isinstance(out["weights"], str):
            try:
                out["weights"] = json.loads(out["weights"], parse_constant=_reject_json_constant)
            except (json.JSONDecodeError, ValueError):
                raise ApiError("INVALID_ARGUMENT", "weights must be a JSON object in query strings, e.g. weights={\"school\":0.5}.")
        return out

    # ------------------------------------------------------------------ charging helpers
    def _charge(self, tool: str):
        charge_tool(tool, request_id=self.headers.get("X-Actor-Request-ID"))

    def _charge_mcp(self, msg: Any, resp: Any):
        if msg is None or resp is None:
            return
        pairs = zip(msg, resp) if isinstance(msg, list) and isinstance(resp, list) else [(msg, resp)]
        for m, r in pairs:
            if not isinstance(m, dict):
                continue
            if m.get("method") == "tools/call":
                result = r.get("result") if isinstance(r, dict) else None
                if isinstance(result, dict) and result.get("isError") is False:
                    name = (m.get("params") or {}).get("name")
                    if isinstance(name, str):
                        charge_tool(name, request_id=self.headers.get("X-Actor-Request-ID"))

    def _internal_error(self, context: str) -> None:
        err_id = uuid.uuid4().hex[:8]
        sys.stderr.write(f"[http] internal error {err_id} in {context}\n")
        traceback.print_exc(file=sys.stderr)
        try:
            self._send_json(500, {"ok": False, "error": {"code": "INTERNAL_ERROR", "message": f"Internal server error (ref {err_id})."}})
        except OSError:
            pass

    # ------------------------------------------------------------------ verbs
    def do_OPTIONS(self):
        self._start()
        self._send_empty(204)

    def _method_not_allowed(self, allow: str = "GET, POST, OPTIONS"):
        self._start()
        self._send_json(405, {"ok": False, "error": {"code": "METHOD_NOT_ALLOWED", "message": "Method not allowed on this endpoint."}}, headers={"Allow": allow})

    def do_PUT(self):
        self._method_not_allowed()

    def do_PATCH(self):
        self._method_not_allowed()

    def do_TRACE(self):
        self._method_not_allowed()

    def do_CONNECT(self):
        self._method_not_allowed()

    def do_HEAD(self):
        self._start()
        self._send_empty(405, {"Allow": "GET, POST, OPTIONS"})

    def do_GET(self):
        self._start()
        if self._guard_common():
            return
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            qp = self._query_flat()
            if path == "/":
                self._send_json(200, {
                    "ok": True,
                    "product": PRODUCT,
                    "version": __version__,
                    "description": "Korean apartment · resale price · maintenance fee · school data MCP server & REST API (Seoul/Gyeonggi/Incheon/Busan/Daegu/Daejeon/Gwangju/Ulsan/Sejong, 12,498 complexes)",
                    "data_as_of": self.ds.meta.get("data_as_of"),
                    "endpoints": {
                        "rest": ["/health", "/healthz", "/v1/meta", "/v1/sources", "/v1/regions", "/v1/search_complex",
                                 "/v1/complex/{id}", "/v1/get_complex_metrics", "/v1/recommend_by_budget"],
                        "mcp_streamable_http": "/mcp (POST JSON-RPC 2.0; MCP 2026-07-28 stateless + legacy dual-era)",
                        "mcp_http_sse": "/sse (GET) + /messages?sessionId=... (POST)",
                        "mcp_stdio": "python -m kr_apt_mcp mcp",
                        "docs": ["/openapi.yaml", "/llms.txt"],
                    },
                    "protocols": {"modern": [MODERN_PROTOCOL], "legacy": list(LEGACY_PROTOCOLS)},
                    "tools": list(TOOL_NAMES),
                    "read_only": True,
                })
                return
            if path in ("/health", "/healthz"):
                self._send_json(200, {
                    "ok": True, "status": "ok", "product": PRODUCT, "version": __version__,
                    "dataset_version": self.ds.meta.get("dataset_version"),
                    "data_as_of": self.ds.meta.get("data_as_of"),
                    "complexes": len(self.ds.items),
                    "regions": len(self.ds.regions),
                    "load_ms": self.ds.load_ms,
                    "charging": get_charge_stats(),
                })
                return
            if path == "/v1/meta":
                self._send_json(200, {"ok": True, **self.ds.public_meta()})
                return
            if path == "/v1/sources":
                self._send_json(200, {"ok": True, "sources": self.ds.sources, "meta": self.ds.meta_block()})
                return
            if path == "/v1/regions":
                out = self.ds.list_regions(**self._pick(qp, REGIONS_PARAMS))
                self._send_json(200, out)
                return
            if path == "/v1/search_complex":
                out = self.ds.search_complex(**self._pick(qp, SEARCH_PARAMS))
                self._charge("search_complex")
                self._send_json(200, out)
                return
            if path == "/v1/get_complex_metrics":
                out = self.ds.get_complex_metrics(**self._pick(qp, METRICS_PARAMS))
                self._charge("get_complex_metrics")
                self._send_json(200, out)
                return
            if path.startswith("/v1/complex/"):
                if qp:
                    raise ApiError("INVALID_ARGUMENT", "Query parameters are not accepted on /v1/complex/{id}.", 400)
                cid = unquote(path[len("/v1/complex/"):])
                out = self.ds.get_complex_metrics(id=cid)
                self._charge("get_complex_metrics")
                self._send_json(200, out)
                return
            if path == "/v1/recommend_by_budget":
                out = self.ds.recommend_by_budget(**self._pick(qp, RECOMMEND_PARAMS))
                self._charge("recommend_by_budget")
                self._send_json(200, out)
                return
            if path == "/openapi.yaml":
                fp = os.path.join(PROJECT_ROOT, "openapi.yaml")
                if os.path.isfile(fp):
                    self._send_text(200, open(fp, encoding="utf-8").read(), "application/yaml; charset=utf-8")
                else:
                    self._send_json(404, {"ok": False, "error": {"code": "NOT_FOUND", "message": "openapi.yaml not found"}})
                return
            if path == "/llms.txt":
                fp = os.path.join(PROJECT_ROOT, "llms.txt")
                if os.path.isfile(fp):
                    self._send_text(200, open(fp, encoding="utf-8").read(), "text/plain; charset=utf-8")
                else:
                    self._send_json(404, {"ok": False, "error": {"code": "NOT_FOUND", "message": "llms.txt not found"}})
                return
            if path == "/mcp":
                # 2026-07-28 removed the standalone GET stream endpoint; the MCP endpoint is POST-only.
                self._send_json(405, {"jsonrpc": "2.0", "id": None, "error": {"code": -32601, "message": "Method not allowed: use POST /mcp"}}, headers={"Allow": "POST"})
                return
            if path == "/sse":
                if not self._origin_ok():
                    self._send_json(403, {"ok": False, "error": {"code": "FORBIDDEN_ORIGIN", "message": "Origin not allowed for MCP endpoint."}})
                    return
                self._handle_sse_stream()
                return
            self._send_json(404, {"ok": False, "error": {"code": "NOT_FOUND", "message": f"Unknown path {sanitize_text(parsed.path, 100)}. See GET / for endpoints."}})
        except ApiError as e:
            self._send_json(e.status, {"ok": False, "error": e.to_dict(), "meta": self.ds.meta_block()})
        except (TypeError, ValueError):
            self._send_json(400, {"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": "Invalid argument."}, "meta": self.ds.meta_block()})
        except Exception:
            self._internal_error("GET " + path)

    def do_POST(self):
        self._start()
        if self._guard_common():
            return
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            if path == "/mcp":
                if not self._origin_ok():
                    self._send_json_rpc_error(403, None, -32600, "Forbidden Origin for MCP endpoint")
                    return
                self._handle_mcp_post()
                return
            if path == "/messages":
                if not self._origin_ok():
                    self._send_json_rpc_error(403, None, -32600, "Forbidden Origin for MCP endpoint")
                    return
                qp = self._query_flat()
                self._handle_sse_message(qp.get("sessionId"))
                return
            if path not in POST_API_PATHS:
                self._send_json(404, {"ok": False, "error": {"code": "NOT_FOUND", "message": f"Unknown path {sanitize_text(parsed.path, 100)}. See GET / for endpoints."}})
                return
            if not self._json_content_type_ok():
                self._send_json(415, {"ok": False, "error": {"code": "UNSUPPORTED_MEDIA_TYPE", "message": "Content-Type must be application/json."}})
                return
            body = self._read_json_body()
            if not isinstance(body, dict):
                raise ApiError("INVALID_JSON", "Request body must be a JSON object.")
            if path == "/v1/search_complex":
                out = self.ds.search_complex(**self._pick(body, SEARCH_PARAMS))
                self._charge("search_complex")
                self._send_json(200, out)
                return
            if path in ("/v1/get_complex_metrics", "/v1/complex"):
                out = self.ds.get_complex_metrics(**self._pick(body, METRICS_PARAMS))
                self._charge("get_complex_metrics")
                self._send_json(200, out)
                return
            if path == "/v1/recommend_by_budget":
                out = self.ds.recommend_by_budget(**self._pick(body, RECOMMEND_PARAMS))
                self._charge("recommend_by_budget")
                self._send_json(200, out)
                return
        except ApiError as e:
            self._send_json(e.status, {"ok": False, "error": e.to_dict(), "meta": self.ds.meta_block()})
        except (TypeError, ValueError):
            self._send_json(400, {"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": "Invalid argument."}, "meta": self.ds.meta_block()})
        except Exception:
            self._internal_error("POST " + path)

    # ------------------------------------------------------------------ MCP streamable HTTP (dual-era)
    def do_DELETE(self):
        self._start()
        if self._guard_common():
            return
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        if path == "/mcp":
            # Dual-era compatibility: legacy 2025-03-26..2025-11-25 clients send DELETE to end a session.
            # This stateless server never mints session ids, so termination is a 204 no-op.
            self._send_empty(204)
            return
        self._send_json(404, {"ok": False, "error": {"code": "NOT_FOUND", "message": "Unknown path."}})

    def _accepts_sse(self) -> bool:
        return "text/event-stream" in (self.headers.get("Accept") or "").lower()

    def _mcp_protocol_check(self, body: Any) -> Tuple[bool, Optional[Tuple[int, int, str, Any]]]:
        """Validate 2026-07-28 request metadata headers.

        Returns (is_modern, error) where error = (http_status, jsonrpc_code, message, data).
        Requests without any modern signal are served as legacy dual-era requests.
        """
        hdr_pv = self.headers.get("MCP-Protocol-Version")
        hdr_pv = hdr_pv.strip() if hdr_pv is not None else None
        method = body.get("method") if isinstance(body, dict) else None
        body_pv = message_protocol_version(body)
        if isinstance(body, list):
            if hdr_pv is not None:
                return False, (400, HEADER_MISMATCH, "HeaderMismatch: batch requests are not supported with MCP-Protocol-Version headers.", None)
            return False, None
        signal = hdr_pv is not None or body_pv is not None or method == "server/discover"
        if not signal:
            return False, None
        if hdr_pv is None:
            return True, (400, HEADER_MISMATCH, "HeaderMismatch: missing MCP-Protocol-Version header.", None)
        if hdr_pv == "":
            return True, (400, HEADER_MISMATCH, "HeaderMismatch: empty MCP-Protocol-Version header.", None)
        if len(hdr_pv) > 32 or any(ord(c) < 0x20 for c in hdr_pv):
            return True, (400, HEADER_MISMATCH, "HeaderMismatch: malformed MCP-Protocol-Version header.", None)
        if hdr_pv in LEGACY_PROTOCOLS:
            if body_pv is not None and body_pv != hdr_pv:
                return False, (400, HEADER_MISMATCH, "HeaderMismatch: MCP-Protocol-Version header does not match params._meta protocolVersion.", None)
            return False, None
        if hdr_pv != MODERN_PROTOCOL:
            return True, (400, UNSUPPORTED_PROTOCOL_VERSION, "Unsupported protocol version",
                          {"supported": list(SUPPORTED_PROTOCOLS), "requested": sanitize_text(hdr_pv, 40)})
        # ---- modern protocol path (2026-07-28) ----
        if not isinstance(body, dict):
            return True, (400, -32600, "Invalid Request: expected a JSON object.", None)
        if body_pv != MODERN_PROTOCOL:
            return True, (400, HEADER_MISMATCH,
                          "HeaderMismatch: params._meta['io.modelcontextprotocol/protocolVersion'] must equal '2026-07-28'.", None)
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        hdr_method = self.headers.get("Mcp-Method")
        if hdr_method is None or hdr_method.strip() == "":
            return True, (400, HEADER_MISMATCH, "HeaderMismatch: missing Mcp-Method header.", None)
        hdr_method = hdr_method.strip()
        if len(hdr_method) > 100 or not isinstance(method, str) or hdr_method != method:
            return True, (400, HEADER_MISMATCH, "HeaderMismatch: Mcp-Method header does not match the JSON-RPC method.", None)
        if method == "tools/call":
            name = params.get("name")
            raw_name = self.headers.get("Mcp-Name")
            if raw_name is None:
                return True, (400, HEADER_MISMATCH, "HeaderMismatch: missing Mcp-Name header for tools/call.", None)
            decoded = decode_mcp_header_value(raw_name)
            if decoded is None or not isinstance(name, str) or decoded != name:
                return True, (400, HEADER_MISMATCH, "HeaderMismatch: Mcp-Name header does not match params.name.", None)
        elif method in ("resources/read", "prompts/get"):
            field = "uri" if method == "resources/read" else "name"
            val = params.get(field)
            raw_name = self.headers.get("Mcp-Name")
            if raw_name is None:
                return True, (400, HEADER_MISMATCH, f"HeaderMismatch: missing Mcp-Name header for {method}.", None)
            decoded = decode_mcp_header_value(raw_name)
            if decoded is None or not isinstance(val, str) or decoded != val:
                return True, (400, HEADER_MISMATCH, f"HeaderMismatch: Mcp-Name header does not match params.{field}.", None)
        return True, None

    def _handle_mcp_post(self):
        if not self._json_content_type_ok():
            self._send_json_rpc_error(415, None, -32600, "Content-Type must be application/json.")
            return
        try:
            body = self._read_json_body()
        except ApiError as e:
            code = -32700 if e.code == "INVALID_JSON" else -32600
            self._send_json_rpc_error(e.status, None, code, e.message)
            return
        req_id = body.get("id") if isinstance(body, dict) else None
        if isinstance(body, dict) and not (
            req_id is None or (isinstance(req_id, int) and not isinstance(req_id, bool))
            or (isinstance(req_id, str) and len(req_id) <= 128 and not any(ord(c) < 0x20 for c in req_id))
        ):
            self._send_json_rpc_error(400, None, -32600, "Invalid Request: id must be a string (<=128 chars), integer, or null.")
            return
        is_modern, err = self._mcp_protocol_check(body)
        if err is not None:
            status, code, message, data = err
            self._send_json_rpc_error(status, req_id if isinstance(req_id, (str, int)) and not isinstance(req_id, bool) else None, code, message, data)
            return
        resp = self.server.mcp.handle(body, modern=True if is_modern else False)  # type: ignore[attr-defined]
        if resp is None:
            self._send_empty(202)
            return
        self._charge_mcp(body, resp)
        status = 200
        if is_modern and isinstance(resp, dict) and isinstance(resp.get("error"), dict) and resp["error"].get("code") == -32601:
            status = 404  # 2026-07-28: unknown RPC method on Streamable HTTP -> 404 + -32601
        if self._accepts_sse():
            self._send_sse_single(resp, status)
        else:
            self._send_json(status, resp)

    def _send_sse_single(self, resp: Any, status: int = 200):
        data = json.dumps(resp, ensure_ascii=False, allow_nan=False)
        body = ("event: message\ndata: " + data + "\n\n").encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self._rate_headers()
        self._cors_headers()
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------ legacy MCP HTTP+SSE
    def _handle_sse_stream(self):
        with self.server.sse_lock:  # type: ignore[attr-defined]
            if len(self.server.sse_sessions) >= MAX_SSE_SESSIONS:  # type: ignore[attr-defined]
                self._send_json(503, {"ok": False, "error": {"code": "TOO_MANY_SESSIONS", "message": "Too many concurrent SSE sessions."}})
                return
            session_id = uuid.uuid4().hex
            q: "queue.Queue[Any]" = queue.Queue()
            self.server.sse_sessions[session_id] = q  # type: ignore[attr-defined]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self._cors_headers()
        self._security_headers()
        self.end_headers()
        self.close_connection = True
        started = time.time()
        try:
            self.wfile.write(f"event: endpoint\ndata: /messages?sessionId={session_id}\n\n".encode("utf-8"))
            self.wfile.flush()
            while time.time() - started < SSE_IDLE_TIMEOUT_S:
                try:
                    item = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if item is None:
                    break
                data = json.dumps(item, ensure_ascii=False, allow_nan=False)
                self.wfile.write(f"event: message\ndata: {data}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        finally:
            with self.server.sse_lock:  # type: ignore[attr-defined]
                self.server.sse_sessions.pop(session_id, None)  # type: ignore[attr-defined]

    def _handle_sse_message(self, session_id: Optional[str]):
        sessions = self.server.sse_sessions  # type: ignore[attr-defined]
        q = sessions.get(session_id or "")
        if q is None:
            self._send_json(404, {"ok": False, "error": {"code": "SESSION_NOT_FOUND", "message": "Open GET /sse first and use the returned sessionId."}})
            return
        if not self._json_content_type_ok():
            self._send_json_rpc_error(415, None, -32600, "Content-Type must be application/json.")
            return
        try:
            msg = self._read_json_body()
        except ApiError as e:
            self._send_json_rpc_error(e.status, None, -32700 if e.code == "INVALID_JSON" else -32600, e.message)
            return
        resp = self.server.mcp.handle(msg, modern=None)  # type: ignore[attr-defined]
        if resp is not None:
            self._charge_mcp(msg, resp)
            q.put(resp)
        self._send_empty(202)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def run_http(host: str = "0.0.0.0", port: Optional[int] = None, data_dir: Optional[str] = None,
             api_key: Optional[str] = None, rapidapi_proxy_secret: Optional[str] = None,
             allowed_origins: Optional[str] = None, rate_limit_per_min: Optional[int] = None,
             rapidapi_daily_per_user: Optional[int] = None, request_timeout_s: Optional[float] = None,
             max_concurrent: Optional[int] = None) -> None:
    if port is None:
        port = int(os.environ.get("ACTOR_WEB_SERVER_PORT") or os.environ.get("ACTOR_STANDBY_PORT") or os.environ.get("PORT") or 8787)
    if api_key is None:
        api_key = os.environ.get("KR_APT_MCP_API_KEY") or None
    if rapidapi_proxy_secret is None:
        rapidapi_proxy_secret = os.environ.get("KR_APT_MCP_RAPIDAPI_PROXY_SECRET") or None
    if allowed_origins is None:
        allowed_origins = os.environ.get("KR_APT_MCP_ALLOWED_ORIGINS") or None
    if rate_limit_per_min is None:
        # Default ON (120 req/min per IP). Set KR_APT_MCP_RATE_LIMIT_PER_MIN=0 to disable.
        rate_limit_per_min = _env_int("KR_APT_MCP_RATE_LIMIT_PER_MIN", DEFAULT_RATE_LIMIT_PER_MIN)
    if rapidapi_daily_per_user is None:
        rapidapi_daily_per_user = _env_int("KR_APT_MCP_RAPIDAPI_DAILY_PER_USER", 0)
    if request_timeout_s is None:
        request_timeout_s = _env_float("KR_APT_MCP_REQUEST_TIMEOUT_S", DEFAULT_REQUEST_TIMEOUT_S)
    if max_concurrent is None:
        max_concurrent = _env_int("KR_APT_MCP_MAX_CONCURRENT", DEFAULT_MAX_CONCURRENT)
    ds = Dataset(data_dir=data_dir)
    server = AppServer((host, port), ds, HttpConfig(
        api_key=api_key, rapidapi_proxy_secret=rapidapi_proxy_secret,
        allowed_origins=allowed_origins, rate_limit_per_min=rate_limit_per_min,
        rapidapi_daily_per_user=rapidapi_daily_per_user, request_timeout_s=request_timeout_s,
        max_concurrent=max_concurrent,
    ))
    print(
        f"[kr-apt-school-mcp] HTTP listening on http://{host}:{port} (dataset {ds.meta.get('dataset_version')}, "
        f"{len(ds.items)} complexes, load {ds.load_ms} ms, rate_limit {rate_limit_per_min}/min, "
        f"timeout {request_timeout_s:g}s, max_concurrent {max_concurrent})",
        file=sys.stderr, flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
