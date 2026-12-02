#!/usr/bin/env bash
# Build the cleaned lookup tables and functions in schema "ref".
set -euo pipefail
for f in /sql/10_wsdot.sql /sql/20_osm_graph.sql /sql/30_functions.sql /sql/31_milepost_srmp.sql /sql/32_fixes.sql; do
  echo "== $f"
  psql -v ON_ERROR_STOP=1 -q -f "$f"
done
echo "ref schema built."
