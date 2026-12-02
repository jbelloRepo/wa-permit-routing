-- Routing edges built from osm2pgrouting's output, with OSM road names attached.
-- OSM 'ref' looks like 'I 5', 'US 2', 'WA 20', or 'I 5;US 2' (concurrency).
-- We convert each to the same names WSDOT uses: 'I-5', 'US-2', 'SR 20'.

CREATE OR REPLACE FUNCTION ref.osm_road(r text)
RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN r ~* '^\s*I[\s-]*\d'       THEN 'I-'  || (regexp_match(r, '\d+'))[1]
    WHEN r ~* '^\s*US[\s-]*\d'      THEN 'US-' || (regexp_match(r, '\d+'))[1]
    WHEN r ~* '^\s*(WA|SR)[\s-]*\d' THEN 'SR ' || (regexp_match(r, '\d+'))[1]
    ELSE NULLIF(trim(r), '')
  END
$$;

DROP TABLE IF EXISTS ref.edge CASCADE;
CREATE TABLE ref.edge AS
SELECT w.gid::bigint     AS id,
       w.source::bigint  AS source,
       w.target::bigint  AS target,
       c.tag_value       AS road_class,          -- motorway, motorway_link, primary, ...
       w.length_m,
       CASE WHEN w.cost         < 0 THEN -1 ELSE w.length_m END AS cost,          -- -1 = can't drive this way
       CASE WHEN w.reverse_cost < 0 THEN -1 ELSE w.length_m END AS reverse_cost,
       w.osm_id,
       w.name,
       COALESCE(r.refs, '{}'::text[]) AS refs,   -- e.g. {I-5,US-2}
       w.the_geom AS geom
FROM osm.ways w
LEFT JOIN osm.configuration c ON c.tag_id = w.tag_id
LEFT JOIN LATERAL (
  SELECT array_agg(DISTINCT ref.osm_road(x)) FILTER (WHERE ref.osm_road(x) IS NOT NULL) AS refs
  FROM osm.lines l,
       unnest(string_to_array((l.other_tags::hstore) -> 'ref', ';')) AS x
  WHERE l.osm_id = w.osm_id::text
) r ON true;

ALTER TABLE ref.edge ADD PRIMARY KEY (id);
CREATE INDEX ON ref.edge (source);
CREATE INDEX ON ref.edge (target);
CREATE INDEX ON ref.edge USING gist (geom);
CREATE INDEX ON ref.edge USING gin (refs);
ANALYZE ref.edge;

-- Exit nodes from OSM, tagged with the motorway they sit on.
DROP TABLE IF EXISTS ref.osm_exit CASCADE;
CREATE TABLE ref.osm_exit AS
SELECT p.osm_id,
       NULLIF(trim(p.ref), '') AS exit_no,       -- '230', '230A', or NULL if untagged
       p.name,
       e.refs AS roads,
       p.geom
FROM osm.points p
LEFT JOIN LATERAL (
  SELECT e.refs FROM ref.edge e
  WHERE e.road_class IN ('motorway', 'trunk')
    AND cardinality(e.refs) > 0
    AND ST_DWithin(e.geom::geography, p.geom::geography, 30)
  ORDER BY e.geom <-> p.geom
  LIMIT 1
) e ON true
WHERE p.highway = 'motorway_junction';

CREATE INDEX ON ref.osm_exit USING gin (roads);
CREATE INDEX ON ref.osm_exit USING gist (geom);
