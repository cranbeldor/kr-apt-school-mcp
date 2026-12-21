"""MCP stdio transport (newline-delimited JSON-RPC 2.0 over stdin/stdout)."""
from __future__ import annotations

import json
import sys

from .data import Dataset
from .mcp import McpHandler


def run_stdio(ds: Dataset | None = None) -> None:
    ds = ds or Dataset()
    handler = McpHandler(ds)
    # Log diagnostics only to stderr so stdout stays a clean JSON-RPC stream.
    print(f"[kr-apt-school-mcp] stdio ready (dataset {ds.meta.get('dataset_version')}, {len(ds.items)} complexes, load {ds.load_ms} ms)", file=sys.stderr, flush=True)
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {e.msg}"}}
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        resp = handler.handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
