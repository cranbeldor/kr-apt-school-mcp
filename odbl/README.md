# ODbL 1.0 offer — OpenStreetMap-derived data

`osm_derived_fields.json.gz` in this folder is the OpenStreetMap-derived portion of the
**kr-apt-school-mcp** dataset (dataset v1.9.4, data_as_of 2026-12-23; 12,498 records). It is offered under the
**Open Database License (ODbL) 1.0** — full license text:
<https://opendatacommons.org/licenses/odbl/1-0/>.

- **Attribution**: © OpenStreetMap contributors, <https://www.openstreetmap.org/copyright>
- **Contents**: OSM-derived raw fields (`station*`, `lines_1_5km`, `park_dist_m`,
  `library_dist_m`, `library_1km`, `bigmart_dist_m`, `mart_convenience_500m`,
  `elem_cross_bigroad`, and coordinates flagged `coord_approx`) plus the OSM-dependent
  percentile scores (`scores.transit`, `scores.life`, `scores.balance`, `scores.profile.*`).
  Non-OSM data (MOLIT transactions, K-apt maintenance fees, schoolinfo indicators, HIRA, etc.)
  is **not** included in this file.
- **Share-Alike**: if you publicly use a derivative database built from this file, you must
  offer that derivative database under ODbL 1.0 and keep it accessible (ODbL §§4.4 / 4.6).
- **Public offer URL (ODbL 1.0)**: this file is published at
  <https://cranbeldor.github.io/kr-apt-school-mcp/odbl/osm_derived_fields.json.gz>
  (notice: <https://cranbeldor.github.io/kr-apt-school-mcp/odbl/README.md>).
  The URL is recorded in `ATTRIBUTION.md`, `data/sources.json` and the `/v1/sources` response.
  The API's no-bulk-extraction note does not restrict rights granted by the ODbL (ODbL §4.7).

Regenerate with: `python scripts/export_osm_derived.py`
