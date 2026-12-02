# Permit route reconstruction: Washington proof of concept

Turns oversize/overweight permit route text, such as
*"I-5 NB to Exit 230. SR-20 EB to MP 75."*, into a route that follows exactly the roads
the permit names, using official WSDOT milepost data and OpenStreetMap.

**Result:** on 10 test permits, **9 of 10 behave as expected (up from 8)**, and every
failure is reported with its reason instead of being drawn as a wrong route.

![P02: I-5 north from Tacoma, onto I-90 east at the Seattle interchange, to Exit 109](docs/images/p02_route.png)

*P02, "I-5 N to I-90. I-90 EB to Exit 109.": 146.1 miles, 99–100% on the named roads.
This permit failed before the interchange fix.*

## How it works

```mermaid
flowchart LR
    T["Permit text<br/>I-5 NB to Exit 230.<br/>SR-20 EB to MP 75."] --> P["Parse<br/>legs: road, direction,<br/>where each ends"]
    P --> R["Resolve<br/>exit, milepost or<br/>junction to a point"]
    R --> O["Route<br/>Dijkstra; leaving the<br/>named road costs x1000"]
    O --> V["Validate<br/>80%+ on named road,<br/>else flagged"]
    W[("WSDOT<br/>posted to actual mileposts")] --> R
    G[("OSM road graph<br/>names filled from WSDOT")] --> O
```

1. **Parse** the text into legs: road, direction, optional starting milepost, and where the leg ends.
2. **Resolve** each end to a point: an exit (OSM exit nodes), a milepost (WSDOT linear referencing), a junction between two named roads, or the destination.
3. **Route** each leg with `pgr_dijkstra`. Segments on the named road cost their length, unnamed ramps ×3, anything else ×1000, so the cheapest path follows the permit.
4. **Validate** each leg: at least 80% of its length on the named road (ramps excluded), otherwise `LOW_CONFIDENCE` with the leg and the reason.

## What the data revealed

| Finding | Effect | Fix |
| --- | --- | --- |
| WSDOT line measures are **actual distance (ARM)**, but permits use **posted mileposts (SRMP)** | Milepost lookups 32 m (I-5 MP 230) to ~700 m (SR 20 MP 75) off | Convert SRMP → ARM through WSDOT's 1.55M route points, then locate on the line. Now under 1 cm from WSDOT's own markers |
| WSDOT's "main road" marker for SR 20 is a **space**, not empty | SR 20 silently disappeared | Trim every WSDOT text value |
| Freeways cross on bridges and **share no point**; only ramps connect them | "I-5 to I-90" found no junction | Fall back to the closest approach (within ~1 km) and route the ramps |
| OSM road names have **gaps** off the freeways (primary roads ~50% named) | Routes left the named road | Give an OSM segment a WSDOT route's name when its start, middle and end lie within 20 m of that route |
| OSM exit numbers: **76 of 385 I-5 exits (20%) unnumbered**; divided highways have one exit node per direction | Missing or ambiguous exits | Nearest node to the previous point; a numbering fallback is listed as open work |

## Test results

| ID | Permit text | Tests | Expected | Before | After | Miles |
| --- | --- | --- | --- | --- | --- | --- |
| P01 | I-5 NB to Exit 230. SR-20 EB to MP 75. | Exit, then milepost | OK | OK | OK | 19.1 |
| P02 | I-5 N to I-90. I-90 EB to Exit 109. | Freeway-to-freeway interchange | OK | Failed: no junction | **OK** | 146.1 |
| P03 | I-90 EB to US-97. US-97 NB to US-2. US-2 EB to destination. | Three roads chained | OK | Flagged | Flagged | 94.5 |
| P04 | I-90 E to US-395. US-395 S to destination. | Shared pavement | OK | OK | OK | 138.5 |
| P05 | US-2 EB from MP 14 to MP 50. | Milepost to milepost | OK | OK | OK | 36.0 |
| P06 | US-101 N to SR 8. SR-8 WB to US-12. US-12 WB to destination. | US, state, US | OK | OK (69.2 mi) | OK | 62.0 |
| P07 | Interstate 5 northbound to exit 230; State Route 20 eastbound thru milepost 75.0 | Messy wording | OK | OK | OK | 19.1 |
| P08 | SR-16 WB to SR 3. SR-3 NB to MP 40. | State-route junction, milepost | OK | OK (leg 1: 82% on road) | OK (92%) | 38.0 |
| P09 | I-5 SB to Exit 999. | Nonexistent exit | Rejected | Rejected | Rejected | – |
| P10 | US-2 EB to SR 41. SR-41 NB to MP 3. | Bad permit | Rejected | Rejected: SR 41 unknown | Rejected: MP 3 not on SR 41 | – |

**Checks that point to correctness**

- **P05:** MP 14 → MP 50 routes to 36.0 miles, matching the posted distance.
- **P02:** the I-90 leg from Seattle to Exit 109 is 109.7 miles. Washington numbers exits by milepost, so that's consistent.
- **P01 and P07** give identical routes from clean and messy wording of the same trip.
- **P06** dropped from 69.2 to 62.0 miles once each leg started on the previous road: the extra miles were a wrong-side start that looped back.
- **P10** now fails for the right reason. The name fix made SR 41 routable without being written for it, and only the permit's nonexistent milepost remains.

**Limits.** Correctness was judged by on-road share and plausible mileage, and every route can be
inspected in ArcGIS Pro. The routes were not scored against hand-drawn answer keys, and ten
permits demonstrate the approach rather than give a statistically meaningful score.
**P03** remains flagged: its US-97 leg is 60% on US-97, most likely a concurrency that WSDOT
files under another route number.

## Not done yet, and where it fits

| Not done | Where it fits |
| --- | --- |
| Scoring against hand-checked answer keys, train vs held-out | Replaces the on-road-share check with a geometry comparison per permit |
| Other states' permit wording | Per-state parser settings (abbreviations, route prefixes, patterns) |
| Concurrencies (P03) | A concurrency table from DOT data in the road-name lookup |
| Fallback for unnumbered exits | Exit lookup: DOT interchanges, or exit number as approximate milepost |
| Flagging milepost jumps | The lookup already returns both points; the validator should raise it |
| Local roads and addresses ("R on Cook Rd") | Street-name matching in the resolver; geocoding for origin/destination |
| Turn restrictions | `pgr_trsp` on the same graph |
| Production services (API, map UI, CI regression gate) | Designed, not built |

## Run it yourself

Requires Docker Desktop and Python 3.11+.

```bash
pip install -r requirements.txt

# 1. Download WSDOT layers + Washington OSM into ./data  (~30 min; 1.5M milepost points)
python download/download_data.py

# 2. Database (PostGIS + pgRouting) and data loads
docker compose build
docker compose up -d db
docker compose run --rm tools /scripts/load_wsdot.sh
docker compose run --rm tools /scripts/load_osm.sh
docker compose run --rm tools /scripts/build_ref.sh
docker compose run --rm tools /scripts/smoke_test.sh

# 3. Run the 10 test permits
cd permits && python run_permits.py
```

The database listens on `localhost:5433` (user/password `postgres`, database `routing`).
Routes are saved to `app.permit_route`. In ArcGIS Pro, connect with instance `localhost,5433`
and color the layer by `permit_id`, or by `on_road` to see where a route left the named road.

## Repository layout

| Path | Contents |
| --- | --- |
| `download/` | `download_data.py`: paged WSDOT ArcGIS REST download (keeps M values) + OSM extract with checksum |
| `docker/`, `docker-compose.yml` | PostgreSQL 16 + PostGIS 3 + pgRouting; tools image with GDAL, osmium, osm2pgrouting |
| `scripts/` | Load WSDOT, build the OSM graph, build lookups, smoke test |
| `sql/` | Road-name standardization, routing edges, milepost/exit/junction lookups, `route_on` with the permit penalty, fixes |
| `permits/` | Parser, 10 test permits, end-to-end runner |
| `docs/build-log.md` | Step-by-step record of the build and the problems found |

## Data sources

- [WSDOT ArcGIS REST services](https://data.wsdot.wa.gov/arcgis/rest/services/Shared): state routes, route points, ramps (data dated 2025-12-31).
- [Geofabrik Washington extract](https://download.geofabrik.de/north-america/us/washington.html): © OpenStreetMap contributors, available under the [Open Database License](https://opendatacommons.org/licenses/odbl/).

Data files are not committed; the download script recreates them.
