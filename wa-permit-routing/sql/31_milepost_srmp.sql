-- Fix: WSDOT line M values are ARM (actual distance), but permits use SRMP (posted milepost).
-- So: SRMP -> ARM using WSDOT's route points, then find that ARM on the line.

-- SRMP -> ARM. Route points are ~0.01 mi apart: take the nearest one and add the small
-- remainder. More than one row = the milepost exists twice (an "equation"; ahead/back).
CREATE OR REPLACE FUNCTION ref.srmp_to_arm(p_route_id text, p_srmp double precision, p_dir text DEFAULT 'I')
RETURNS TABLE (arm double precision, ahead_back text)
LANGUAGE sql STABLE AS $$
  SELECT DISTINCT ON (COALESCE(p.aheadbackind::text, ''))
         p.arm + (p_srmp - p.srmp), p.aheadbackind::text
  FROM wsdot.route_points p
  WHERE p.routeid = p_route_id
    AND upper(left(p.direction::text, 1)) = upper(p_dir)
    AND p.srmp BETWEEN p_srmp - 0.011 AND p_srmp + 0.011
  ORDER BY COALESCE(p.aheadbackind::text, ''), abs(p.srmp - p_srmp)
$$;

DROP FUNCTION IF EXISTS ref.milepost(text, double precision, text);
CREATE FUNCTION ref.milepost(p_road text, p_mp double precision, p_dir text DEFAULT 'I')
RETURNS TABLE (route_id text, arm double precision, geom geometry, matches int)
LANGUAGE sql STABLE AS $$
  WITH r AS (
    SELECT w.route_id, w.geom FROM ref.wsdot_routes w
    WHERE w.road = p_road AND w.dir = upper(p_dir) AND w.related_type IS NULL
  ), a AS (
    SELECT r.route_id, r.geom, x.arm FROM r, ref.srmp_to_arm(r.route_id, p_mp, p_dir) x
  ), hits AS (
    SELECT a.route_id, a.arm, (ST_Dump(ST_LocateAlong(a.geom, a.arm))).geom AS g FROM a
  ), uniq AS (
    SELECT DISTINCT ON (ST_AsText(ST_SnapToGrid(ST_Force2D(g), 0.000001)))
           route_id, arm, ST_SetSRID(ST_Force2D(g), 4326) AS g
    FROM hits
  )
  SELECT route_id, arm, g, (count(*) OVER ())::int FROM uniq
$$;
