#!/usr/bin/env bash
# Load the WSDOT GeoPackage into schema "wsdot", keeping milepost M values on the lines.
set -euo pipefail

GPKG=/data/wsdot.gpkg
PG="PG:host=$PGHOST port=$PGPORT dbname=$PGDATABASE user=$PGUSER password=$PGPASSWORD"
[ -f "$GPKG" ] || { echo "Missing $GPKG (check DATA_DIR)"; exit 1; }

for layer in routes_inc routes_dec ramps; do
  echo "== $layer (with M values)"
  ogr2ogr -f PostgreSQL "$PG" "$GPKG" "$layer" \
    -nln "$layer" -lco SCHEMA=wsdot -lco GEOMETRY_NAME=geom -lco SPATIAL_INDEX=GIST \
    -nlt PROMOTE_TO_MULTI -dim XYM -overwrite -progress
done

echo "== route_points (1.5M points, takes a few minutes)"
ogr2ogr -f PostgreSQL "$PG" "$GPKG" route_points \
  -nln route_points -lco SCHEMA=wsdot -lco GEOMETRY_NAME=geom -lco SPATIAL_INDEX=GIST \
  -dim XY -overwrite -progress --config PG_USE_COPY YES

psql -v ON_ERROR_STOP=1 -q <<'SQL'
CREATE INDEX IF NOT EXISTS route_points_lookup ON wsdot.route_points (routeid, direction, srmp);
ANALYZE wsdot.routes_inc; ANALYZE wsdot.routes_dec; ANALYZE wsdot.ramps; ANALYZE wsdot.route_points;
SELECT 'routes_inc' AS layer, count(*) AS rows, bool_and(ST_HasM(geom)) AS all_have_m FROM wsdot.routes_inc
UNION ALL SELECT 'routes_dec', count(*), bool_and(ST_HasM(geom)) FROM wsdot.routes_dec
UNION ALL SELECT 'ramps', count(*), bool_and(ST_HasM(geom)) FROM wsdot.ramps
UNION ALL SELECT 'route_points', count(*), NULL FROM wsdot.route_points;
SQL
echo "WSDOT load done."
