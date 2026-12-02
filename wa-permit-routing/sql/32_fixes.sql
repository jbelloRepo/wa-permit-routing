-- Fixes found by the 10-permit test run.
--  A. Fill missing OSM road names from WSDOT geometry.
--  B. route_on can start on the previous leg's road, so ramps between roads are routed.

-- ---------------------------------------------------------------------------
-- A. WSDOT main-road lines cut into small pieces (fast spatial matching)
-- ---------------------------------------------------------------------------
DROP TABLE IF EXISTS ref.wsdot_piece;
CREATE TABLE ref.wsdot_piece AS
SELECT road, ST_Subdivide(ST_Force2D(geom), 32) AS geom
FROM ref.wsdot_routes
WHERE related_type IS NULL AND road IS NOT NULL;
CREATE INDEX ON ref.wsdot_piece USING gist (geom);
ANALYZE ref.wsdot_piece;

-- Remember which names came from WSDOT (so it can be reported and undone).
ALTER TABLE ref.edge ADD COLUMN IF NOT EXISTS refs_from_wsdot text[] NOT NULL DEFAULT '{}';

-- An OSM segment gets a WSDOT road name when its start, middle AND end all lie
-- within 20 m of that WSDOT route (so side streets that merely touch it don't).
-- Ramps (_link) are skipped: they are not part of the route itself.
WITH matches AS (
  SELECT e.id, array_agg(DISTINCT p.road) AS roads
  FROM ref.edge e
  JOIN ref.wsdot_piece p ON ST_DWithin(e.geom, p.geom, 0.0003)          -- quick ~25-30 m prefilter
  WHERE e.road_class NOT LIKE '%\_link'
    AND NOT (p.road = ANY (e.refs))
    AND ST_DWithin(ST_StartPoint(e.geom)::geography, p.geom::geography, 20)
    AND ST_DWithin(ST_EndPoint(e.geom)::geography, p.geom::geography, 20)
    AND ST_DWithin(ST_LineInterpolatePoint(e.geom, 0.5)::geography, p.geom::geography, 20)
  GROUP BY e.id
)
UPDATE ref.edge e
SET refs_from_wsdot = m.roads,
    refs = (SELECT array_agg(DISTINCT r) FROM unnest(e.refs || m.roads) AS r)
FROM matches m
WHERE e.id = m.id;
ANALYZE ref.edge;

\echo '=== Segments that gained a road name from WSDOT, by road (top 20)'
SELECT r AS road, count(*) AS segments, round((sum(length_m) / 1609.344)::numeric, 1) AS miles
FROM ref.edge, unnest(refs_from_wsdot) AS r
GROUP BY r ORDER BY miles DESC LIMIT 20;

-- ---------------------------------------------------------------------------
-- B. route_on with an optional start road
-- ---------------------------------------------------------------------------
DROP FUNCTION IF EXISTS ref.route_on(geometry, geometry, text[], double precision);
CREATE FUNCTION ref.route_on(p_from geometry, p_to geometry, p_roads text[] DEFAULT NULL,
                             p_pad_deg double precision DEFAULT 0.1,
                             p_start_roads text[] DEFAULT NULL)
RETURNS TABLE (seq int, edge bigint, road_class text, refs text[], on_road boolean,
               length_m double precision, geom geometry)
LANGUAGE plpgsql STABLE AS $$
DECLARE
  s   bigint := ref.snap(p_from, COALESCE(p_start_roads, p_roads));  -- start on the previous road if given
  t   bigint := ref.snap(p_to, p_roads);
  box geometry := ST_Expand(ST_Envelope(ST_Collect(p_from, p_to)), p_pad_deg);
  q   text;
BEGIN
  IF p_from IS NULL OR p_to IS NULL THEN
    RAISE EXCEPTION 'start or end point is missing';
  END IF;
  IF s IS NULL OR t IS NULL THEN
    RAISE EXCEPTION 'could not snap start or end to roads %', p_roads;
  END IF;
  q := format($q$
    SELECT id, source, target,
      CASE WHEN cost < 0 THEN -1 ELSE cost *
        CASE WHEN %1$L::text[] IS NULL OR refs && %1$L::text[] THEN 1
             WHEN road_class LIKE '%%_link' THEN 3 ELSE 1000 END END AS cost,
      CASE WHEN reverse_cost < 0 THEN -1 ELSE reverse_cost *
        CASE WHEN %1$L::text[] IS NULL OR refs && %1$L::text[] THEN 1
             WHEN road_class LIKE '%%_link' THEN 3 ELSE 1000 END END AS reverse_cost
    FROM ref.edge
    WHERE geom && %2$L::geometry
  $q$, p_roads, box);

  RETURN QUERY
  SELECT d.seq::int, d.edge, e.road_class, e.refs,
         (p_roads IS NULL OR e.refs && p_roads), e.length_m, e.geom
  FROM pgr_dijkstra(q, s, t, directed => true) d
  JOIN ref.edge e ON e.id = d.edge
  ORDER BY d.seq;
END
$$;
