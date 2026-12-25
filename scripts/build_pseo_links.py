#!/usr/bin/env python3
"""Build data/pseo_links.json.gz — the exact 학군 (hakgun.pages.dev) pSEO deep-link map.

Source (confirmed pSEO URL map, 13,721 pages = 1 directory + 93 regions + 1,129 dongs + 12,498 complexes):
    ../hakgun_pseo/urls.json
Companion 관리비미터 (apt-fee-meter.pages.dev) complex pages (keyed by K-apt code; count = intersection with the dataset):
    ../apt_fee_meter/dist/search.json

Usage:
    python scripts/build_pseo_links.py \
        --urls ../hakgun_pseo/urls.json \
        --fee-search ../apt_fee_meter/dist/search.json \
        --out data/pseo_links.json.gz

The build cross-checks the mapping 1:1 against data/index.json.gz (complex id, name, region id,
dong, URL patterns) and exits non-zero without writing the artifact when anything mismatches.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import time
from typing import Any, Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HAKGUN_BASE = "https://hakgun.pages.dev"
HAKGUN_SITE = HAKGUN_BASE + "/"
HAKGUN_WIZARD = HAKGUN_BASE + "/#recommendHero"
HAKGUN_DIRECTORY = HAKGUN_BASE + "/region/"
FEE_METER_SITE = "https://apt-fee-meter.pages.dev/"
FEE_METER_COMPLEX_BASE = FEE_METER_SITE + "complex/"
LITTLY_URL = "https://litt.ly/cranbeldor"


def _die(msg: str) -> None:
    print("ERROR: " + msg, file=sys.stderr)
    sys.exit(1)


def build(urls_path: str, fee_search_path: str, data_dir: str) -> Dict[str, Any]:
    with open(urls_path, encoding="utf-8") as f:
        urls = json.load(f)
    if urls.get("base_url") != HAKGUN_BASE:
        _die(f"unexpected base_url in {urls_path}: {urls.get('base_url')!r}")

    with gzip.open(os.path.join(data_dir, "index.json.gz"), "rt", encoding="utf-8") as f:
        idx = json.load(f)
    items: List[dict] = idx.get("items", [])
    regions_ds: List[dict] = idx.get("regions", [])

    u_complexes = urls.get("complexes") or {}
    u_regions = urls.get("regions") or {}

    if len(items) != len(u_complexes):
        _die(f"complex count mismatch: dataset {len(items)} vs urls.json {len(u_complexes)}")
    if len(regions_ds) != len(u_regions):
        _die(f"region count mismatch: dataset {len(regions_ds)} vs urls.json {len(u_regions)}")

    # regions + dongs
    out_regions: Dict[str, dict] = {}
    dong_total = 0
    for r in regions_ds:
        rid = r["id"]
        ur = u_regions.get(rid)
        if not ur:
            _die(f"region {rid} missing from urls.json")
        if ur.get("label") != r.get("label") or ur.get("sido") != r.get("sido"):
            _die(f"region {rid} label/sido mismatch: {ur.get('label')}/{ur.get('sido')} vs {r.get('label')}/{r.get('sido')}")
        slug = ur.get("slug")
        if ur.get("url") != f"{HAKGUN_BASE}/region/{slug}/":
            _die(f"region {rid} URL does not follow the confirmed pattern: {ur.get('url')!r}")
        dongs_out: Dict[str, str] = {}
        for dong_name, dv in (ur.get("dongs") or {}).items():
            durl = dv.get("url") if isinstance(dv, dict) else None
            dslug = dv.get("slug") if isinstance(dv, dict) else None
            if durl != f"{HAKGUN_BASE}/region/{slug}/{dslug}/":
                _die(f"dong {rid}/{dong_name} URL does not follow the confirmed pattern: {durl!r}")
            dongs_out[dong_name] = durl
        dong_total += len(dongs_out)
        out_regions[rid] = {"slug": slug, "url": ur["url"], "dongs": dongs_out}

    # complexes (1:1 with dataset ids and names)
    out_complexes: Dict[str, str] = {}
    for it in items:
        cid = it["id"]
        uc = u_complexes.get(cid)
        if not uc:
            _die(f"complex {cid} missing from urls.json")
        if uc.get("name") != it.get("name"):
            _die(f"complex {cid} name mismatch: dataset {it.get('name')!r} vs urls.json {uc.get('name')!r}")
        if uc.get("region_id") != it.get("region_id") or uc.get("dong") != it.get("dong"):
            _die(f"complex {cid} region/dong mismatch with urls.json")
        if uc.get("url") != f"{HAKGUN_BASE}/apt/{cid}/":
            _die(f"complex {cid} URL does not follow the confirmed pattern: {uc.get('url')!r}")
        rd = out_regions.get(it["region_id"])
        if not rd:
            _die(f"complex {cid} region {it['region_id']} has no region pSEO page")
        # 205 presale/public-sale complexes have no dong (dong == ""): they get url + region_url only.
        if it.get("dong") and it["dong"] not in rd["dongs"]:
            _die(f"complex {cid} dong {it.get('dong')!r} has no dong pSEO page in region {it['region_id']}")
        out_complexes[cid] = uc["url"]

    counts = urls.get("counts") or {}
    no_dong = sum(1 for it in items if not it.get("dong"))
    expected_pages = 1 + len(out_regions) + dong_total + len(out_complexes)
    if counts.get("pages_total") not in (None, expected_pages):
        _die(f"pages_total mismatch: urls.json {counts.get('pages_total')} vs computed {expected_pages}")

    # 관리비미터 complex pages (K-apt code, intersected with the dataset)
    fee_codes: List[str] = []
    fee_meta: Dict[str, Any] = {"base_url": FEE_METER_COMPLEX_BASE, "count": 0, "kapt_codes": fee_codes}
    if fee_search_path and os.path.isfile(fee_search_path):
        with open(fee_search_path, encoding="utf-8") as f:
            fee_rows = json.load(f)
        kapts_in_ds = {it.get("kapt_code") for it in items if it.get("kapt_code")}
        seen = set()
        for row in fee_rows:
            code = (row.get("c") or "").strip() if isinstance(row, dict) else ""
            if not code or code in seen:
                continue
            seen.add(code)
            if code in kapts_in_ds:
                fee_codes.append(code)
        fee_codes.sort()
        fee_meta["count"] = len(fee_codes)
        fee_meta["source_count"] = len(fee_rows)
    else:
        print(f"WARN: fee-meter search index not found at {fee_search_path}; fee_meter_url will be omitted", file=sys.stderr)

    artifact: Dict[str, Any] = {
        "schema": "pseo-links/1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "학군 pSEO URL map (work/hakgun_pseo/urls.json) + 관리비미터 search index (work/apt_fee_meter/dist/search.json)",
        "base_url": HAKGUN_BASE,
        "data_as_of": urls.get("data_asof"),
        "pseo_build_date": urls.get("build_date"),
        "patterns": urls.get("patterns") or {},
        "counts": {
            "regions": len(out_regions),
            "dongs": dong_total,
            "complexes": len(out_complexes),
            "pages_total": expected_pages,
            "fee_meter_complexes": fee_meta["count"],
            "complexes_without_dong": no_dong,
        },
        "cta": {
            "hakgun": HAKGUN_SITE,
            "wizard": HAKGUN_WIZARD,
            "directory": HAKGUN_DIRECTORY,
            "fee_meter": FEE_METER_SITE,
            "littly": LITTLY_URL,
        },
        "regions": out_regions,
        "complexes": out_complexes,
        "fee_meter": fee_meta,
    }
    return artifact


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build data/pseo_links.json.gz from the 학군 pSEO URL map")
    ap.add_argument("--urls", default=os.path.join(os.path.dirname(ROOT), "hakgun_pseo", "urls.json"),
                    help="path to hakgun_pseo/urls.json (default: ../hakgun_pseo/urls.json)")
    ap.add_argument("--fee-search", default=os.path.join(os.path.dirname(ROOT), "apt_fee_meter", "dist", "search.json"),
                    help="path to apt_fee_meter/dist/search.json (optional; enables fee_meter_url)")
    ap.add_argument("--data-dir", default=os.path.join(ROOT, "data"), help="dataset directory (default: ./data)")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "pseo_links.json.gz"),
                    help="output gzip JSON (default: ./data/pseo_links.json.gz)")
    ns = ap.parse_args(argv)

    if not os.path.isfile(ns.urls):
        _die(f"urls.json not found: {ns.urls}")
    artifact = build(ns.urls, ns.fee_search, ns.data_dir)

    os.makedirs(os.path.dirname(os.path.abspath(ns.out)), exist_ok=True)
    raw = json.dumps(artifact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with open(ns.out, "wb") as rawf, gzip.GzipFile(filename="", mode="wb", compresslevel=9, fileobj=rawf, mtime=0) as f:
        f.write(raw)
    c = artifact["counts"]
    print(f"wrote {ns.out}: {os.path.getsize(ns.out):,} bytes (raw {len(raw):,})")
    print(f"  complexes {c['complexes']}, regions {c['regions']}, dongs {c['dongs']}, pages_total {c['pages_total']}, fee_meter {c['fee_meter_complexes']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
