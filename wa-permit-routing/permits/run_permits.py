#!/usr/bin/env python3
"""
Run every test permit end to end against the routing database:

  permit text -> parse into legs -> resolve each leg's end to a point
              -> route each leg with ref.route_on (Dijkstra + permit penalty)
              -> join legs -> validate -> save

Results:  printed table, plus tables app.permit_result and app.permit_route (view in Pro).

Usage (database running in Docker on port 5433):
  pip install "psycopg[binary]"
  python run_permits.py            # all permits
  python run_permits.py P02 P05    # some permits
"""
from __future__ import annotations

import json
import sys

import psycopg

from parser import parse
from permits import PERMITS

DSN = "host=localhost port=5433 dbname=routing user=postgres password=postgres"
MILES = 1609.344
MIN_ON_ROAD = 0.80    # a leg must stay at least 80% on its named road to count as OK


def pt(lon: float, lat: float) -> str:
    return f"SRID=4326;POINT({lon} {lat})"


def wsdot_dir(d: str | None) -> str:
    """Permit direction -> WSDOT side. Mileposts increase south->north and west->east."""
    return "D" if d in ("S", "W") else "I"


# ------------------------------------------------------------------ lookups
def q1(cur, sql, args):
    cur.execute(sql, args)
    return cur.fetchone()


def resolve_milepost(cur, road, mp, d):
    for side in (wsdot_dir(d), "D" if wsdot_dir(d) == "I" else "I"):   # try the other side too
        rows = cur.execute(
            "SELECT ST_AsEWKT(geom), arm, matches FROM ref.milepost(%s, %s, %s)", (road, mp, side)
        ).fetchall()
        if rows:
            note = f"MP {mp} -> ARM {rows[0][1]:.2f} ({side} side)"
            if rows[0][2] > 1:
                note += f"; WARNING milepost occurs {rows[0][2]} times"
            return rows[0][0], note
    return None, f"MP {mp} not found on {road}"


def resolve_exit(cur, road, exit_no, near):
    """Several nodes (one per direction): take the one closest to where we are coming from."""
    row = q1(cur, """
        SELECT ST_AsEWKT(geom), exit_no, count(*) OVER () FROM ref.exit_point(%s, %s)
        ORDER BY geom <-> ST_GeomFromEWKT(%s) LIMIT 1""", (road, exit_no, near))
    if not row:
        return None, f"exit {exit_no} not found on {road}"
    return row[0], f"exit {row[1]} ({row[2]} node(s), nearest chosen)"


def resolve_junction(cur, road_a, road_b, near):
    row = q1(cur, """
        WITH a AS (SELECT source AS v FROM ref.edge WHERE %(a)s = ANY (refs)
                   UNION SELECT target FROM ref.edge WHERE %(a)s = ANY (refs)),
             b AS (SELECT source AS v FROM ref.edge WHERE %(b)s = ANY (refs)
                   UNION SELECT target FROM ref.edge WHERE %(b)s = ANY (refs))
        SELECT ST_AsEWKT(v.the_geom)
        FROM osm.ways_vertices_pgr v JOIN a ON a.v = v.id JOIN b ON b.v = v.id
        ORDER BY v.the_geom <-> ST_GeomFromEWKT(%(near)s) LIMIT 1""",
        {"a": road_a, "b": road_b, "near": near})
    if row:
        return row[0], f"junction {road_a} x {road_b} (shared point, nearest to previous point)"
    # Freeway-to-freeway interchanges: the two roads cross on bridges and only ramps
    # connect them, so they share no point. Use the spot on road A closest to road B.
    row = q1(cur, """
        SELECT ST_AsEWKT(ST_ClosestPoint(a.geom, b.geom)),
               ST_Distance(a.geom::geography, b.geom::geography)
        FROM ref.edge a
        JOIN ref.edge b ON ST_DWithin(a.geom, b.geom, 0.012)          -- about 1 km
        WHERE %(a)s = ANY (a.refs) AND %(b)s = ANY (b.refs)
        ORDER BY ST_ClosestPoint(a.geom, b.geom) <-> ST_GeomFromEWKT(%(near)s)
        LIMIT 1""", {"a": road_a, "b": road_b, "near": near})
    if not row:
        return None, f"no junction found between {road_a} and {road_b}"
    return row[0], f"interchange {road_a} x {road_b} (no shared point; roads {row[1]:.0f} m apart, via ramps)"


def route_leg(cur, start, end, road, start_road=None):
    """start_road: begin on the previous leg's road, so the ramps between roads are routed."""
    rows = cur.execute("""
        SELECT edge, on_road, length_m, ST_AsEWKT(geom), road_class
        FROM ref.route_on(ST_GeomFromEWKT(%s), ST_GeomFromEWKT(%s), %s::text[], 0.1, %s::text[])""",
        (start, end, [road] if road else None, [start_road] if start_road else None)).fetchall()
    return rows


# ------------------------------------------------------------------ one permit
def run_permit(conn, permit: dict) -> dict:
    parsed = parse(permit["text"])
    res = {"id": permit["id"], "case": permit["case"], "legs": [], "warnings": [],
           "unknown_words": parsed.unknown, "status": "OK", "miles": 0.0, "route": []}
    if not parsed.legs:
        res["status"] = "LOW_CONFIDENCE"
        res["warnings"].append("no legs parsed")
        return res

    with conn.cursor() as cur:
        # starting point: origin, or the first leg's starting milepost
        first = parsed.legs[0]
        if first.start_mp is not None:
            current, note = resolve_milepost(cur, first.road, first.start_mp, first.dir)
            if current is None:
                res["warnings"].append("start: " + note)
        elif permit.get("origin"):
            current = pt(*permit["origin"])
        else:
            current = None
        if current is None:
            res["status"] = "LOW_CONFIDENCE"
            res["warnings"].append("no starting point")
            return res

        for i, leg in enumerate(parsed.legs):
            end = leg.end or ({"kind": "junction", "road": parsed.legs[i + 1].road}
                              if i + 1 < len(parsed.legs) else {"kind": "dest"})
            if end["kind"] == "exit":
                target, note = resolve_exit(cur, leg.road, end["exit"], current)
            elif end["kind"] == "mp":
                target, note = resolve_milepost(cur, leg.road, end["mp"], leg.dir)
            elif end["kind"] == "junction":
                target, note = resolve_junction(cur, leg.road, end["road"], current)
            else:
                target = pt(*permit["dest"]) if permit.get("dest") else None
                note = "destination" if target else "no destination given"

            leg_out = {"road": leg.road, "dir": leg.dir, "end": end, "resolve": note}
            res["legs"].append(leg_out)
            if target is None:
                res["status"] = "LOW_CONFIDENCE"
                res["warnings"].append(f"leg {i + 1} ({leg.road}): {note}")
                break

            try:
                prev_road = parsed.legs[i - 1].road if i > 0 else None
                rows = route_leg(cur, current, target, leg.road, prev_road)
            except psycopg.Error as e:
                conn.rollback()
                res["status"] = "LOW_CONFIDENCE"
                res["warnings"].append(f"leg {i + 1} ({leg.road}): routing error: {e.diag.message_primary}")
                break
            if not rows:
                res["status"] = "LOW_CONFIDENCE"
                res["warnings"].append(f"leg {i + 1} ({leg.road}): no path found")
                break

            total = sum(r[2] for r in rows)
            main = [r for r in rows if not (r[4] or "").endswith("_link")]   # ramps don't count
            main_len = sum(r[2] for r in main)
            on = sum(r[2] for r in main if r[1])
            share = on / main_len if main_len else 1.0
            leg_out.update(miles=round(total / MILES, 2), on_road=round(100 * share, 1))
            if share < MIN_ON_ROAD:
                res["status"] = "LOW_CONFIDENCE"
                res["warnings"].append(f"leg {i + 1} ({leg.road}): only {share:.0%} on the named road")
            res["miles"] += total / MILES
            res["route"] += [(i + 1, r[0], r[1], r[2], r[3]) for r in rows]
            res["off_road_m"] = res.get("off_road_m", 0) + (main_len - on)
            current = target

    res["miles"] = round(res["miles"], 2)
    if parsed.unknown:
        res["warnings"].append("unknown words: " + " ".join(parsed.unknown))
    return res


# ------------------------------------------------------------------ main
def save(conn, results: list[dict]) -> None:
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS app.permit_result (
              permit_id text PRIMARY KEY, permit_case text, permit_text text, status text,
              expected text, miles double precision, legs jsonb, warnings jsonb,
              run_at timestamptz DEFAULT now());
            CREATE TABLE IF NOT EXISTS app.permit_route (
              permit_id text, leg int, seq int, edge bigint, on_road boolean,
              length_m double precision, geom geometry(LineString, 4326));""")
        for r in results:
            p = next(x for x in PERMITS if x["id"] == r["id"])
            cur.execute("DELETE FROM app.permit_route WHERE permit_id = %s", (r["id"],))
            cur.execute("""
                INSERT INTO app.permit_result (permit_id, permit_case, permit_text, status, expected, miles, legs, warnings)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (permit_id) DO UPDATE SET permit_case = EXCLUDED.permit_case,
                  permit_text = EXCLUDED.permit_text, status = EXCLUDED.status, expected = EXCLUDED.expected,
                  miles = EXCLUDED.miles, legs = EXCLUDED.legs, warnings = EXCLUDED.warnings, run_at = now()""",
                (r["id"], r["case"], p["text"], r["status"], p["expect"], r["miles"],
                 json.dumps(r["legs"]), json.dumps(r["warnings"])))
            for seq, (leg, edge, on, length, geom) in enumerate(r["route"], 1):
                cur.execute("""INSERT INTO app.permit_route VALUES
                               (%s,%s,%s,%s,%s,%s, ST_GeometryN(ST_Force2D(ST_GeomFromEWKT(%s)), 1))""",
                            (r["id"], leg, seq, edge, on, length, geom))
    conn.commit()


def main() -> None:
    wanted = set(sys.argv[1:])
    permits = [p for p in PERMITS if not wanted or p["id"] in wanted]
    results = []
    with psycopg.connect(DSN) as conn:
        try:
            before = {r[0]: (r[1], r[2]) for r in conn.execute(
                "SELECT permit_id, status, miles FROM app.permit_result").fetchall()}
        except psycopg.Error:
            conn.rollback()
            before = {}
        for p in permits:
            r = run_permit(conn, p)
            conn.commit()
            results.append(r)
        save(conn, results)

    print(f"\n{'ID':4} {'expected':15} {'before':15} {'now':15} {'match':5} {'miles':>7}  case")
    print("-" * 110)
    agree = 0
    for r in results:
        p = next(x for x in PERMITS if x["id"] == r["id"])
        ok = r["status"] == p["expect"]
        agree += ok
        prev = before.get(r["id"], ("-", None))[0]
        print(f"{r['id']:4} {p['expect']:15} {prev:15} {r['status']:15} {'yes' if ok else 'NO':5} "
              f"{r['miles']:7.1f}  {r['case']}")
    print(f"\n{agree}/{len(results)} permits behaved as expected\n")

    for r in results:
        print(f"--- {r['id']}: {next(x for x in PERMITS if x['id'] == r['id'])['text']}")
        for i, leg in enumerate(r["legs"], 1):
            extra = f"  {leg['miles']} mi, {leg['on_road']}% on road" if "miles" in leg else ""
            print(f"    leg {i}: {leg['road']} {leg['dir'] or ''} -> {leg['end']}  [{leg['resolve']}]{extra}")
        for w in r["warnings"]:
            print(f"    ! {w}")
    print("\nSaved: app.permit_result (one row per permit), app.permit_route (lines, view in Pro).")


if __name__ == "__main__":
    main()
