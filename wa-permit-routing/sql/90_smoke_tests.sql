\pset border 2
\echo
\echo '=== 1. Row counts'
SELECT 'wsdot.routes_inc' AS tbl, count(*) FROM wsdot.routes_inc
UNION ALL SELECT 'wsdot.routes_dec', count(*) FROM wsdot.routes_dec
UNION ALL SELECT 'wsdot.route_points', count(*) FROM wsdot.route_points
UNION ALL SELECT 'ref.edge', count(*) FROM ref.edge
UNION ALL SELECT 'ref.osm_exit', count(*) FROM ref.osm_exit;

\echo
\echo '=== 2. How many routing edges carry a road name (ref)?'
SELECT road_class, count(*) AS edges,
       round(100.0 * count(*) FILTER (WHERE cardinality(refs) > 0) / count(*), 1) AS pct_named
FROM ref.edge GROUP BY road_class ORDER BY edges DESC LIMIT 12;

\echo
\echo '=== 3. Same road names in WSDOT and OSM? (WSDOT main roads with no OSM edges)'
SELECT DISTINCT w.road
FROM ref.wsdot_routes w
WHERE w.related_type IS NULL
  AND NOT EXISTS (SELECT 1 FROM ref.edge e WHERE w.road = ANY (e.refs))
ORDER BY 1 LIMIT 25;

\echo
\echo '=== 4. Milepost check: our point vs WSDOT point (distance_m should be small)'
SELECT * FROM ref.check_milepost('SR 20', 75, 'I')
UNION ALL SELECT * FROM ref.check_milepost('I-5', 230, 'I')
UNION ALL SELECT * FROM ref.check_milepost('US-2', 50, 'I');

\echo
\echo '=== 5. Exits on I-5: how many have a number?'
SELECT count(*) AS i5_exits, count(*) FILTER (WHERE exit_no IS NULL) AS without_number
FROM ref.osm_exit WHERE 'I-5' = ANY (roads);
SELECT exit_no, name, ST_AsText(geom) AS where_ FROM ref.exit_point('I-5', '230');

\echo
\echo '=== 6. Test route: I-5 Exit 230 -> SR 20 MP 75, staying on SR 20'
DROP TABLE IF EXISTS app.smoke_route;
CREATE TABLE app.smoke_route AS
SELECT * FROM ref.route_on(
  (SELECT geom FROM ref.exit_point('I-5', '230') LIMIT 1),
  (SELECT geom FROM ref.milepost('SR 20', 75, 'I') LIMIT 1),
  ARRAY['SR 20']);
SELECT count(*) AS edges,
       round((sum(length_m) / 1609.34)::numeric, 2) AS miles,
       round((100 * sum(length_m) FILTER (WHERE on_road) / NULLIF(sum(length_m), 0))::numeric, 1) AS pct_on_sr20
FROM app.smoke_route;
\echo 'Open app.smoke_route in ArcGIS Pro to see the line.'
