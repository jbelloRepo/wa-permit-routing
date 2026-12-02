-- ---------------------------------------------------------------------------
-- milepost('SR 20', 75)  ->  the point(s) where SR 20's posted milepost = 75
-- Uses the M values on WSDOT's route lines. More than one row means the
-- milepost appears twice (a milepost "equation" where numbering jumps):
-- the app should flag that instead of guessing.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION ref.milepost(p_road text, p_mp double precision, p_dir text DEFAULT 'I')
RETURNS TABLE (route_id text, geom geometry, matches int)
LANGUAGE sql STABLE AS $$
  WITH hits AS (
    SELECT r.route_id, (ST_Dump(ST_LocateAlong(r.geom, p_mp))).geom AS g
    FROM ref.wsdot_routes r
    WHERE r.road = p_road AND r.dir = upper(p_dir) AND r.related_type IS NULL
  ), uniq AS (
    SELECT DISTINCT ON (ST_AsText(ST_SnapToGrid(ST_Force2D(g), 0.000001)))
           route_id, ST_SetSRID(ST_Force2D(g), 4326) AS g
    FROM hits
  )
  SELECT route_id, g, (count(*) OVER ())::int FROM uniq
$$;

-- ---------------------------------------------------------------------------
-- check_milepost: compare our milepost point with WSDOT's own point for the
-- same posted milepost (SRMP). distance_m should be a few meters at most.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION ref.check_milepost(p_road text, p_mp double precision, p_dir text DEFAULT 'I')
RETURNS TABLE (road text, mp double precision, wsdot_srmp double precision, wsdot_arm double precision,
               distance_m double precision, matches int)
LANGUAGE sql STABLE AS $$
  WITH ours AS (SELECT * FROM ref.milepost(p_road, p_mp, p_dir) LIMIT 1),
  pt AS (
    SELECT p.srmp::double precision AS srmp, p.arm::double precision AS arm, p.geom
    FROM wsdot.route_points p, ours o
    WHERE p.routeid = o.route_id
      AND upper(left(p.direction::text, 1)) = upper(p_dir)
    ORDER BY abs(p.srmp - p_mp), p.geom <-> o.geom
    LIMIT 1
  )
  SELECT p_road, p_mp, pt.srmp, pt.arm,
         ST_Distance(o.geom::geography, pt.geom::geography), o.matches
  FROM ours o LEFT JOIN pt ON true
$$;

-- ---------------------------------------------------------------------------
-- exit_point('I-5', '230')  ->  OSM exit node. Falls back to '230A'/'230B'
-- when there is no plain '230'.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION ref.exit_point(p_road text, p_exit text)
RETURNS TABLE (exit_no text, name text, geom geometry)
LANGUAGE sql STABLE AS $$
  WITH exact AS (
    SELECT e.exit_no, e.name, e.geom FROM ref.osm_exit e
    WHERE p_road = ANY (e.roads) AND upper(e.exit_no) = upper(p_exit)
  )
  SELECT * FROM exact
  UNION ALL
  SELECT e.exit_no, e.name, e.geom FROM ref.osm_exit e
  WHERE p_road = ANY (e.roads) AND upper(e.exit_no) LIKE upper(p_exit) || '_'
    AND NOT EXISTS (SELECT 1 FROM exact)
$$;

-- ---------------------------------------------------------------------------
-- snap: nearest graph vertex, preferring edges on the given roads.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION ref.snap(p geometry, p_roads text[] DEFAULT NULL)
RETURNS bigint LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN ST_Distance(ST_StartPoint(e.geom), p) <= ST_Distance(ST_EndPoint(e.geom), p)
              THEN e.source ELSE e.target END
  FROM ref.edge e
  WHERE p_roads IS NULL OR e.refs && p_roads
  ORDER BY e.geom <-> p
  LIMIT 1
$$;

-- ---------------------------------------------------------------------------
-- route_on(from, to, ARRAY['SR 20'])  ->  path that stays on the named roads.
-- Permit penalty: edges on the named roads cost their length; ramps/links x3;
-- anything else x1000. Only edges inside a padded box around the two points
-- are searched, which keeps pgRouting fast.
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION ref.route_on(p_from geometry, p_to geometry, p_roads text[] DEFAULT NULL,
                                        p_pad_deg double precision DEFAULT 0.1)
RETURNS TABLE (seq int, edge bigint, road_class text, refs text[], on_road boolean,
               length_m double precision, geom geometry)
LANGUAGE plpgsql STABLE AS $$
DECLARE
  s   bigint := ref.snap(p_from, p_roads);
  t   bigint := ref.snap(p_to, p_roads);
  box geometry := ST_Expand(ST_Envelope(ST_Collect(p_from, p_to)), p_pad_deg);
  q   text;
BEGIN
  IF s IS NULL OR t IS NULL THEN
    RAISE EXCEPTION 'Could not snap start or end to roads %', p_roads;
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
