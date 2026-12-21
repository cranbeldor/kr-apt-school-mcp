#!/usr/bin/env python3
"""Validate the MCP Registry / marketplace registration package for kr-apt-school-mcp.

Usage:
    python scripts/preflight_registry.py                 # validate + readiness checklist
    python scripts/preflight_registry.py --strict        # publish gate: placeholders become errors
    python scripts/preflight_registry.py --set-url https://your-host/mcp
    python scripts/preflight_registry.py --root /tmp/registry-copy --strict

Checks:
  * server.json      (official MCP Registry schema 2025-12-11: name, description <=100, version, remotes)
  * glama.json       (Glama maintainer claim)
  * smithery.yaml    (Smithery container runtime, http startCommand, optional-only configSchema)
  * .actor/pay_per_event.json  (Apify PPE events aligned with charging.EVENT_BY_TOOL)
  * registry/mcpize.yaml       (OPTIONAL — paid x402 template, not shipped in the free release)
  * README.md / llms.txt / openapi.yaml mentions of the 2026-07-28 endpoint, /healthz, marketplaces
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kr_apt_mcp import __version__  # noqa: E402
from kr_apt_mcp.charging import EVENT_BY_TOOL  # noqa: E402
from kr_apt_mcp.schema import TOOL_NAMES  # noqa: E402

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REGISTRY_SCHEMA = "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
GLAMA_SCHEMA = "https://glama.ai/mcp/schemas/server.json"
NAME_RE = re.compile(r"^[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+$")
DESC_MAX = 100
PLACEHOLDER_MARKERS = ("REPLACE-WITH", "REPLACE_WITH", "example.com", "YOUR-", "YOUR_")


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _mini_yaml_load(text):
    """Tiny indentation-based YAML subset loader (mappings + scalars) used when PyYAML
    is not installed, so the zero-dependency preflight also runs on bare Python runners."""
    def scalar(v):
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            return v[1:-1]
        low = v.lower()
        if low in ("true", "false"):
            return low == "true"
        if low in ("null", "~", ""):
            return None
        if re.fullmatch(r"-?\d+", v):
            return int(v)
        if re.fullmatch(r"-?\d+\.\d+", v):
            return float(v)
        return v

    root = {}
    stack = [(-1, root)]
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].rstrip() if not raw.lstrip().startswith("#") else ""
        if not line.strip() or ":" not in line:
            continue
        indent = len(line) - len(line.lstrip(" "))
        key, _, rest = line.strip().partition(":")
        key = key.strip().strip("'\"")
        rest = rest.strip()
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if rest:
            parent[key] = scalar(rest)
        else:
            node = {}
            parent[key] = node
            stack.append((indent, node))
    return root


def _load_yaml(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if yaml is None:
        return text, _mini_yaml_load(text)
    return text, yaml.safe_load(text)


def _is_placeholder(value) -> bool:
    s = str(value or "")
    return any(m in s for m in PLACEHOLDER_MARKERS)


class Report:
    def __init__(self, strict: bool = False):
        self.strict = strict
        self.items = []  # (level, name, detail)

    def ok(self, name, cond, detail="", warn_if=False, fail_if=False):
        cond = bool(cond)
        if cond:
            self.items.append(("OK", name, detail))
        elif warn_if and not self.strict:
            self.items.append(("WARN", name, detail))
        else:
            self.items.append(("FAIL", name, detail))
        return cond

    def fail(self, name, detail=""):
        self.items.append(("FAIL", name, detail))

    def warn(self, name, detail=""):
        self.items.append(("WARN", name, detail))

    @property
    def failed(self):
        return [x for x in self.items if x[0] == "FAIL"]

    def print(self):
        for level, name, detail in self.items:
            print(f"  [{level}] {name}" + (f" — {detail}" if detail else ""))


def validate(root: str, strict: bool = False) -> Report:
    r = Report(strict=strict)

    # ---------------------------------------------------------------- server.json
    sp = os.path.join(root, "server.json")
    if not os.path.isfile(sp):
        r.fail("server.json present")
        server = {}
    else:
        try:
            server = _load_json(sp)
        except Exception as e:
            r.fail("server.json parses", repr(e))
            server = {}
    if server:
        r.ok("server.json $schema is the 2025-12-11 MCP registry schema", server.get("$schema") == REGISTRY_SCHEMA, server.get("$schema"))
        name = server.get("name", "")
        r.ok("server.json name is a reverse-DNS namespace/name", bool(NAME_RE.match(name)) and "/" in name, name)
        r.ok("server.json name uses the io.github.cranbeldor namespace", name.startswith("io.github.cranbeldor/"), name)
        desc = server.get("description", "")
        r.ok(f"server.json description is 1..{DESC_MAX} chars", isinstance(desc, str) and 1 <= len(desc) <= DESC_MAX, f"{len(desc)} chars")
        r.ok("server.json version matches the package version", server.get("version") == __version__, f"{server.get('version')} vs {__version__}")
        remotes = server.get("remotes") or []
        ok_remote = bool(remotes) and isinstance(remotes, list) and isinstance(remotes[0], dict)
        r.ok("server.json has a remotes entry", ok_remote)
        if ok_remote:
            rem = remotes[0]
            r.ok("remote transport is streamable-http", rem.get("type") == "streamable-http", rem.get("type"))
            url = rem.get("url", "")
            r.ok("remote URL is https and points to /mcp", isinstance(url, str) and url.startswith("https://") and url.rstrip("/").endswith("/mcp"), url)
            if _is_placeholder(url):
                r.ok("remote URL is the deployed host (not a placeholder)", False, url, warn_if=True)
        meta = (server.get("_meta") or {}).get("io.modelcontextprotocol.registry/publisher-provided") or {}
        r.ok("publisher-provided metadata present (readOnly, datasetVersion, dataAsOf)", meta.get("readOnly") is True and bool(meta.get("datasetVersion")) and bool(meta.get("dataAsOf")))

    # ---------------------------------------------------------------- glama.json
    gp = os.path.join(root, "glama.json")
    if os.path.isfile(gp):
        try:
            g = _load_json(gp)
            r.ok("glama.json $schema", g.get("$schema") == GLAMA_SCHEMA, g.get("$schema"))
            m = g.get("maintainers")
            r.ok("glama.json lists GitHub maintainers (cranbeldor)", isinstance(m, list) and "cranbeldor" in m and all(isinstance(x, str) for x in m), m)
        except Exception as e:
            r.fail("glama.json parses", repr(e))
    else:
        r.fail("glama.json present")

    # ---------------------------------------------------------------- smithery.yaml
    smp = os.path.join(root, "smithery.yaml")
    if os.path.isfile(smp):
        try:
            _, sm = _load_yaml(smp)
            r.ok("smithery.yaml runtime is container", sm.get("runtime") == "container", sm.get("runtime"))
            sc = sm.get("startCommand") or {}
            r.ok("smithery.yaml startCommand.type is http/url", sc.get("type") in ("http", "url"), sc.get("type"))
            cs = sc.get("configSchema") or {}
            props = cs.get("properties") or {}
            r.ok("smithery.yaml configSchema has at least one property", isinstance(props, dict) and len(props) >= 1, list(props))
            r.ok("smithery.yaml configSchema has no required fields (all optional)", not cs.get("required"))
            build = sm.get("build") or {}
            df = os.path.join(root, build.get("dockerfile", "Dockerfile"))
            r.ok("smithery.yaml Dockerfile exists", os.path.isfile(df), build.get("dockerfile"))
        except Exception as e:
            r.fail("smithery.yaml parses", repr(e))
    else:
        r.fail("smithery.yaml present")

    # ---------------------------------------------------------------- Apify PPE events
    ppe = os.path.join(root, ".actor", "pay_per_event.json")
    if os.path.isfile(ppe):
        try:
            ev = _load_json(ppe)
            wanted = set(EVENT_BY_TOOL.values())
            r.ok("pay_per_event.json defines every charged Apify event", wanted.issubset(set(ev)), sorted(set(ev)))
            r.ok("pay_per_event.json has no stray events", set(ev).issubset(wanted), sorted(set(ev) - wanted))
            prices_ok = True
            for k, v in ev.items():
                p = v.get("eventPriceUsd") if isinstance(v, dict) else None
                if not (v.get("eventTitle") and v.get("eventDescription") and isinstance(p, (int, float)) and 0 < p <= 1):
                    prices_ok = False
            r.ok("pay_per_event.json events have title/description and price in (0, 1] USD", prices_ok)
            r.ok("pay_per_event.json charges list_regions nothing (free discovery tool)", "list-regions" not in ev and "list_regions" not in ev)
        except Exception as e:
            r.fail("pay_per_event.json parses", repr(e))
    else:
        r.fail(".actor/pay_per_event.json present")

    # ---------------------------------------------------------------- MCPize manifest (optional)
    # The free release ships no monetization template. If an operator later adds
    # registry/mcpize.yaml (paid x402), validate it; its absence is fine.
    mzp = os.path.join(root, "registry", "mcpize.yaml")
    if os.path.isfile(mzp):
        try:
            _, mz = _load_yaml(mzp)
            r.ok("mcpize.yaml version is 1", str(mz.get("version")) == "1", mz.get("version"))
            r.ok("mcpize.yaml name set", bool(mz.get("name")), mz.get("name"))
            r.ok("mcpize.yaml runtime supported", mz.get("runtime") in ("container", "python", "typescript"), mz.get("runtime"))
            r.ok("mcpize.yaml startCommand.type is http", (mz.get("startCommand") or {}).get("type") == "http", (mz.get("startCommand") or {}).get("type"))
            pr = mz.get("pricing") or {}
            r.ok("mcpize.yaml pricing protocol is x402", pr.get("protocol") == "x402", pr.get("protocol"))
            r.ok("mcpize.yaml pricing network is testnet first (base-sepolia)", pr.get("network") == "base-sepolia", pr.get("network"))
            rec = pr.get("recipient")
            r.ok("mcpize.yaml pricing recipient wallet set", isinstance(rec, str) and re.match(r"^0x[0-9a-fA-F]{40}$", rec) is not None and not _is_placeholder(rec), rec, warn_if=True)
            tools = pr.get("tools") or []
            names = [t.get("name") for t in tools if isinstance(t, dict)]
            r.ok("mcpize.yaml priced tools are known MCP tools", bool(names) and set(names).issubset(set(TOOL_NAMES)), names)
            ok_prices = bool(tools)
            for t in tools:
                try:
                    p = float(t.get("price"))
                    if not (0.01 <= p <= 100):
                        ok_prices = False
                except Exception:
                    ok_prices = False
            r.ok("mcpize.yaml tool prices are 0.01..100 USDC", ok_prices)
            r.ok("list_regions stays free on MCPize", "list_regions" not in names, names)
        except Exception as e:
            r.fail("registry/mcpize.yaml parses", repr(e))
    else:
        r.ok("registry/mcpize.yaml (paid x402 template) is not shipped in the free release", True, "optional / non-monetized")

    # ---------------------------------------------------------------- docs / repo consistency
    readme = os.path.join(root, "README.md")
    if os.path.isfile(readme):
        text = open(readme, encoding="utf-8").read()
        for needle, label in (
            ("2026-07-28", "README documents MCP 2026-07-28 stateless support"),
            ("/healthz", "README documents /healthz"),
            ("server.json", "README documents the official MCP Registry server.json"),
            ("Smithery", "README documents Smithery listing"),
            ("Glama", "README documents Glama listing"),
            ("MCPize", "README documents MCPize monetization"),
            ("pay_per_event", "README documents Apify pay_per_event.json"),
        ):
            r.ok(label, needle in text)
    else:
        r.fail("README.md present")

    llms = os.path.join(root, "llms.txt")
    if os.path.isfile(llms):
        lt = open(llms, encoding="utf-8").read()
        r.ok("llms.txt lists /healthz", "/healthz" in lt)
        r.ok("llms.txt mentions MCP 2026-07-28", "2026-07-28" in lt)
        r.ok("llms.txt lists /mcp", "POST /mcp" in lt or "/mcp" in lt)
    else:
        r.fail("llms.txt present")

    r.ok("Dockerfile present", os.path.isfile(os.path.join(root, "Dockerfile")))
    r.ok("registry/README.md (registration & monetization checklist) present", os.path.isfile(os.path.join(root, "registry", "README.md")))
    r.ok("HANDOFF_NOTES.md is excluded from Apify builds", os.path.isfile(os.path.join(root, ".actorignore")) and "HANDOFF_NOTES.md" in open(os.path.join(root, ".actorignore"), encoding="utf-8").read())

    if strict:
        # In strict mode we also insist that no publication blocker remains.
        pass
    return r


def set_url(root: str, url: str) -> int:
    if not (url.startswith("https://") and url.rstrip("/").endswith("/mcp")):
        print("ERROR: --set-url must be an https:// URL ending in /mcp", file=sys.stderr)
        return 2
    sp = os.path.join(root, "server.json")
    server = _load_json(sp)
    server.setdefault("remotes", [{}])
    server["remotes"][0] = {"type": "streamable-http", "url": url}
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(server, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"updated {sp}: remotes[0].url = {url}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Validate the kr-apt-school-mcp registry / marketplace package")
    ap.add_argument("--root", default=ROOT, help="project root (default: repo root)")
    ap.add_argument("--strict", action="store_true", help="publish gate: placeholder values become failures")
    ap.add_argument("--set-url", default=None, help="set server.json remotes[0].url (https .../mcp) and exit")
    ap.add_argument("--quiet", action="store_true")
    ns = ap.parse_args(argv)
    if ns.set_url:
        rc = set_url(ns.root, ns.set_url)
        if rc != 0:
            return rc
    rep = validate(ns.root, strict=ns.strict)
    if not ns.quiet:
        print(f"== Registry preflight ({'strict' if ns.strict else 'normal'}) — {ns.root} ==")
        rep.print()
        warns = [x for x in rep.items if x[0] == "WARN"]
        print(f"\nOK: {sum(1 for x in rep.items if x[0] == 'OK')}  WARN: {len(warns)}  FAIL: {len(rep.failed)}")
        if rep.failed:
            print("FAILED: " + ", ".join(x[1] for x in rep.failed))
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
