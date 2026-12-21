#!/usr/bin/env python3
"""Export the OpenStreetMap-derived portion of the dataset as a standalone ODbL 1.0 offer.

ODbL 1.0 (§§4.4 / 4.6) requires that a derivative database made from OSM-derived data be
offered under ODbL 1.0. This script writes `odbl/osm_derived_fields.json.gz` containing, for
every complex, the OSM-derived raw fields plus the OSM-dependent score columns and a short
provenance header. Publish this folder at a public URL when deploying the API and list the
URL in ATTRIBUTION.md / /v1/sources.
"""
import gzip
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kr_apt_mcp.data import Dataset  # noqa: E402


def main():
    ds = Dataset()
    out = []
    for it in ds.items:
        d = ds.details().get(it["id"], {})
        tr = d.get("transit") or {}
        lf = d.get("life") or {}
        out.append({
            "id": it["id"],
            "name": it["name"],
            "sido": it.get("sido"),
            "lat": it.get("lat"),
            "lng": it.get("lng"),
            "coord_approx": it.get("coord_approx", False),
            "station": tr.get("station"),
            "station_lines": tr.get("station_lines"),
            "station_dist_m": tr.get("station_dist_m"),
            "station_walk_min": tr.get("station_walk_min"),
            "stations_1_5km": tr.get("stations_1_5km"),
            "lines_1_5km": tr.get("lines_1_5km"),
            "elem_cross_bigroad": (d.get("school") or {}).get("elem_cross_bigroad"),
            "park_dist_m": lf.get("park_dist_m"),
            "library_dist_m": lf.get("lib_dist_m"),
            "library_1km": lf.get("lib_cnt_1km"),
            "bigmart_dist_m": lf.get("bigmart_dist_m"),
            "mart_convenience_500m": lf.get("mart_cnt"),
            "scores_osm_dependent": it.get("scores"),
        })
    doc = {
        "title": "kr-apt-school-mcp — OpenStreetMap-derived fields (ODbL 1.0 offer)",
        "license": "ODbL 1.0 — Open Database License, https://opendatacommons.org/licenses/odbl/1-0/",
        "attribution": "© OpenStreetMap contributors, https://www.openstreetmap.org/copyright",
        "dataset_version": ds.meta.get("dataset_version"),
        "data_as_of": ds.meta.get("data_as_of"),
        "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "contains": "OSM-derived raw fields and OSM-dependent percentile scores (transit, life, balance, profile.*). Non-OSM data is NOT included. Score formulas are documented in README.md and GET /v1/meta (score_definition).",
        "share_alike_note": "If you publicly use a derivative database built from this file, offer it under ODbL 1.0 and keep it accessible (ODbL §§4.4/4.6).",
        "records": out,
    }
    os.makedirs(os.path.join(ROOT, "odbl"), exist_ok=True)
    path = os.path.join(ROOT, "odbl", "osm_derived_fields.json.gz")
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    print("wrote", path, os.path.getsize(path), "bytes;", len(out), "records")


if __name__ == "__main__":
    main()
