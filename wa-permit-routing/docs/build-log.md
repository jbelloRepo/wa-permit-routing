# Build log

A step-by-step record of how the Washington proof of concept was built, and what each step revealed.

## 1. Downloading the data

`download/download_data.py` fetches four WSDOT layers into one GeoPackage, plus the Washington OSM extract.

| File / layer | Source | Rows | What it is |
| --- | --- | --- | --- |
| `routes_inc` | WSDOT StateRoutes, layer 0 | 254 | State highway lines, increasing-milepost direction, with a measure (M) at every vertex |
| `routes_dec` | WSDOT StateRoutes, layer 1 | 233 | Same, decreasing direction (divided highways) |
| `route_points` | WSDOT AllStateRoutePoints | 1,552,201 | A point roughly every 0.01 mile, with posted (SRMP) and actual (ARM) mileage |
| `ramps` | WSDOT StateRoutes, layer 3 | 2,510 | Interchange ramps, with measures |
| `washington-latest.osm.pbf` | Geofabrik | 367 MB | OpenStreetMap for Washington |

- **Paging:** WSDOT returns at most 3,000 features per request, so the script fetches all feature IDs first, then requests them 500 at a time with retries (~3,100 requests for the points).
- **Measures:** requests use `outSR=4326` and `returnM=true`; without the flag the milepost values are dropped.
- **Keeping M in the file:** geopandas writes M in a form GDAL rejects, so the script writes ISO WKB and declares the layer "Measured MultiLineString". It then verifies by reading the raw GeoPackage bytes through SQLite.
- **Integrity:** the OSM file's checksum is compared with Geofabrik's published one. `manifest.json` records counts, WSDOT's data date (2025-12-31), checksum and download time.

## 2. Checking the data in ArcGIS Pro

- Route lines show as **Polyline M**. On US 2, vertex spacing matched M differences (about 2,320 ft ≈ 0.44 mi for an M change of 0.43), so M is miles along the road.
- Milepost points sit exactly on the route lines.
- `RelRouteType` blank means the main road; codes mark couplets (CO), spurs (SP) and similar.
- Routes are split into parts (US 2: "Part 1 of 3") where milepost numbering jumps.

## 3. Database setup (Docker)

| Container | Contents |
| --- | --- |
| `db` | PostgreSQL 16 + PostGIS 3 + pgRouting, on port 5433 |
| `tools` | GDAL (`ogr2ogr`), osmium, osm2pgrouting, psql; run on demand |

The first base image (`postgis/postgis:16-3.4`) is built on Debian bullseye, whose PostgreSQL package
repository is gone, so the build failed with a 404. The image now starts from `postgres:16-bookworm`.

Schemas: `wsdot` (raw WSDOT), `osm` (raw OSM import), `ref` (cleaned tables and lookups), `app` (outputs).

## 4. Loading WSDOT

`scripts/load_wsdot.sh` loads the lines with `ogr2ogr -dim XYM` (keeps measures) and
`PROMOTE_TO_MULTI`, and the points as 2D, then indexes route/direction/milepost.
All route lines kept their measures (`all_have_m = t`).

## 5. Building the OSM road network

`scripts/load_osm.sh`:

1. **osmium** keeps truck-relevant roads: motorway through unclassified, plus `_link` ramps.
2. **osmium** converts to XML, which osm2pgrouting requires.
3. **osm2pgrouting** splits roads at junctions: 164,771 segments, 140,231 junctions.
4. **GDAL** loads the `ref` road-name tags (dropped by osm2pgrouting) and 1,386 exit nodes.

## 6. Lookups and permit-penalty routing

`scripts/build_ref.sh` runs the SQL in `sql/`:

- **One name format** for WSDOT (`IS 005` → `I-5`, `SR 020` → `SR 20`) and OSM (`I 5` → `I-5`, `WA 20` → `SR 20`).
- `ref.edge`: the routing table, with each segment's standard road names (`{I-5, US-2}` where highways share pavement).
- `ref.osm_exit`: exit nodes with their number and the motorway they sit on.
- Functions: `milepost`, `check_milepost`, `exit_point`, `snap`, and `route_on`. `route_on` snaps both ends, limits the search to a padded box, prices segments ×1 / ×3 / ×1000, and runs `pgr_dijkstra` respecting one-ways.

## 7. First smoke test

| Test | Result |
| --- | --- |
| Named OSM segments | Motorway 98.6%, trunk 95.7%, primary 50.4%, links ~5% |
| WSDOT roads with no OSM name match | SR 41 only |
| Mileposts | I-5 off by 32 m, US-2 by 129 m, SR 20 missing |
| I-5 exits | 385 nodes, 76 without a number; Exit 230 has two nodes (one per direction) |
| Test route I-5 Exit 230 → SR 20 MP 75 | 0 segments (end point missing) |

## 8. Fixes from the smoke test

**Posted vs actual mileposts.** Each milepost error equaled WSDOT's ARM − SRMP difference at that spot
(I-5: 229.98 − 230 = 0.02 mi = 32 m; US-2: 50.08 − 50 = 0.08 mi = 129 m). WSDOT's line measures are ARM;
permits use SRMP. `ref.srmp_to_arm()` converts through the route points, and `ref.milepost()` then locates
the ARM on the line. On SR 20, MP 75 is ARM 74.56, about 700 m apart.

**The hidden space.** SR 20's `RelRouteType` was a single space, so it was treated as a related route
and filtered out. All WSDOT text values are now trimmed.

After both fixes: milepost errors 0.008 m (SR 20), 0.0005 m (I-5, US-2); the test route is
92 segments, 15.76 miles, 100% on SR 20.

## 9. Ten test permits, and the fixes they drove

The first run of `permits/run_permits.py` gave 8/10 as expected. Two causes:

- **Freeway-to-freeway junctions** (P02): I-5 and I-90 share no point; they cross on bridges joined by
  ramps. Fallback: the closest approach within ~1 km, with routing across the ramps.
- **Gaps in OSM road names** (P03, P08): fill names from WSDOT when a segment's start, middle and end lie
  within 20 m of a WSDOT route (`sql/32_fixes.sql`).

Each leg now also starts on the previous leg's road, so ramps are drawn, and a wrong-side start no longer
loops back (P06: 69.2 → 62.0 miles). Second run: 9/10 as expected. The name fill also made SR 41
routable (P10 now fails only on its nonexistent milepost). P03's US-97 leg stays flagged at 60% on road.
