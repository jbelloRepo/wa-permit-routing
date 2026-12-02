-- WSDOT routes with one canonical road name per row.
--   IS + 005 -> 'I-5'     US + 002 -> 'US-2'     SR + 020 -> 'SR 20'
-- dir: 'I' = increasing-milepost side, 'D' = decreasing side.
-- related_type is NULL for the main road (couplets, spurs, HOV lanes etc. have a code).

CREATE OR REPLACE FUNCTION ref.wsdot_road(rt_type text, route_no text)
RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE upper(rt_type)
    WHEN 'IS' THEN 'I-'  || ltrim(route_no, '0')
    WHEN 'US' THEN 'US-' || ltrim(route_no, '0')
    WHEN 'SR' THEN 'SR ' || ltrim(route_no, '0')
  END
$$;

DROP MATERIALIZED VIEW IF EXISTS ref.wsdot_routes CASCADE;
CREATE MATERIALIZED VIEW ref.wsdot_routes AS
SELECT 'I'::text AS dir,
       trim(routeid::text) AS route_id,
       ref.wsdot_road(trim(rt_typea), trim(stateroutenumber)) AS road,
       NULLIF(trim(relroutetype), '') AS related_type,
       NULLIF(trim(relroutequal), '') AS related_qual,
       lrs_date::text AS lrs_date,
       geom
FROM wsdot.routes_inc
UNION ALL
SELECT 'D', trim(routeid::text), ref.wsdot_road(trim(rt_typea), trim(stateroutenumber)),
       NULLIF(trim(relroutetype), ''), NULLIF(trim(relroutequal), ''), lrs_date::text, geom
FROM wsdot.routes_dec;

CREATE INDEX ON ref.wsdot_routes (road, dir);
CREATE INDEX ON ref.wsdot_routes USING gist (geom);

-- Quick look: main roads and their milepost range.
CREATE OR REPLACE VIEW ref.wsdot_road_summary AS
SELECT road, dir, route_id,
       round(ST_M(ST_StartPoint(ST_GeometryN(geom, 1)))::numeric, 2) AS first_mp,
       round(ST_M(ST_EndPoint(ST_GeometryN(geom, ST_NumGeometries(geom))))::numeric, 2) AS last_mp,
       ST_NumGeometries(geom) AS parts
FROM ref.wsdot_routes
WHERE related_type IS NULL;
