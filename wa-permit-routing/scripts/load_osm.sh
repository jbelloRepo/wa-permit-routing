#!/usr/bin/env bash
# Build the OSM routing graph:
#   1. keep only roads trucks use (osmium)          -> /work/roads.osm.pbf
#   2. convert to XML, which osm2pgrouting needs     -> /work/roads.osm
#   3. osm2pgrouting builds the graph                -> osm.ways, osm.ways_vertices_pgr
#   4. GDAL loads tags we need (ref, exit numbers)   -> osm.lines, osm.points
# Set INCLUDE_RESIDENTIAL=1 to also keep residential streets (bigger, slower).
set -euo pipefail

IN=/data/washington-latest.osm.pbf
PG="PG:host=$PGHOST port=$PGPORT dbname=$PGDATABASE user=$PGUSER password=$PGPASSWORD"
[ -f "$IN" ] || { echo "Missing $IN (check DATA_DIR)"; exit 1; }

CLASSES="motorway,motorway_link,trunk,trunk_link,primary,primary_link,secondary,secondary_link,tertiary,tertiary_link,unclassified"
if [ "${INCLUDE_RESIDENTIAL:-0}" = "1" ]; then CLASSES="$CLASSES,residential"; fi

echo "== 1. filtering roads: $CLASSES"
osmium tags-filter --overwrite -o /work/roads.osm.pbf "$IN" "w/highway=$CLASSES"
osmium fileinfo -e /work/roads.osm.pbf | grep -E "Number of (nodes|ways)" || true

echo "== 2. converting to XML for osm2pgrouting"
osmium cat --overwrite -o /work/roads.osm /work/roads.osm.pbf
ls -lh /work/roads.osm

echo "== 3. osm2pgrouting (builds source/target topology)"
CONF=/usr/share/osm2pgrouting/mapconfig_for_cars.xml
[ -f "$CONF" ] || CONF=/usr/share/osm2pgrouting/mapconfig.xml
osm2pgrouting --f /work/roads.osm --conf "$CONF" \
  --host "$PGHOST" --port "$PGPORT" --dbname "$PGDATABASE" \
  --username "$PGUSER" --password "$PGPASSWORD" \
  --schema osm --clean

echo "== 4. tags: road lines (for the 'ref' road names) and exit nodes"
ogr2ogr -f PostgreSQL "$PG" /work/roads.osm.pbf lines \
  -nln lines -lco SCHEMA=osm -lco GEOMETRY_NAME=geom -overwrite -progress \
  -where "highway IS NOT NULL"
ogr2ogr -f PostgreSQL "$PG" /work/roads.osm.pbf points \
  -nln points -lco SCHEMA=osm -lco GEOMETRY_NAME=geom -overwrite -progress \
  -where "highway = 'motorway_junction'"

psql -v ON_ERROR_STOP=1 -q <<'SQL'
CREATE INDEX IF NOT EXISTS lines_osm_id ON osm.lines (osm_id);
ANALYZE osm.ways; ANALYZE osm.lines; ANALYZE osm.points;
SELECT 'ways (graph edges)' AS what, count(*) FROM osm.ways
UNION ALL SELECT 'vertices', count(*) FROM osm.ways_vertices_pgr
UNION ALL SELECT 'lines (tags)', count(*) FROM osm.lines
UNION ALL SELECT 'exit nodes', count(*) FROM osm.points;
SQL
echo "OSM load done."
