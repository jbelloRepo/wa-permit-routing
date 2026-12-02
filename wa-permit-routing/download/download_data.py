#!/usr/bin/env python3
"""
Download the data for the Washington permit-routing demo.

  1. WSDOT layers (ArcGIS REST)  ->  data/wsdot.gpkg
       routes_inc    State Routes, increasing direction (lines WITH milepost M values)
       routes_dec    State Routes, decreasing direction (lines WITH milepost M values)
       route_points  All State Route Points (SRMP + ARM per point)
       ramps         State Route ramps
  2. OpenStreetMap extract       ->  data/washington-latest.osm.pbf  (checked against its .md5)
  3. A manifest                  ->  data/manifest.json  (counts, LRS dates, checksums, timestamps)

Usage:
  pip install "shapely>=2.1" geopandas pyogrio requests
  python download_data.py                      # everything
  python download_data.py --skip-osm           # WSDOT only
  python download_data.py --layers routes_inc  # one layer
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pyogrio
import pyogrio.raw
import requests
import shapely

if tuple(int(x) for x in shapely.__version__.split(".")[:2]) < (2, 1):
    sys.exit("shapely >= 2.1 is required (it is the first version that keeps M values).")

WSDOT = "https://data.wsdot.wa.gov/arcgis/rest/services/Shared"
LAYERS = {
    "routes_inc":   f"{WSDOT}/StateRoutes/MapServer/0",
    "routes_dec":   f"{WSDOT}/StateRoutes/MapServer/1",
    "route_points": f"{WSDOT}/AllStateRoutePoints/MapServer/0",
    "ramps":        f"{WSDOT}/StateRoutes/MapServer/3",
}
OSM_URL = "https://download.geofabrik.de/north-america/us/washington-latest.osm.pbf"

CHUNK = 500          # object IDs per request (kept under the server's 3000 cap)
RETRIES = 5
session = requests.Session()
session.headers["User-Agent"] = "permit-route-demo/0.1 (data download script)"


# ---------------------------------------------------------------- HTTP helpers
def request_json(url: str, params: dict) -> dict:
    """POST (long objectIds lists don't fit in a URL) with retries and backoff."""
    for attempt in range(1, RETRIES + 1):
        try:
            r = session.post(url, data=params, timeout=120)
            r.raise_for_status()
            data = r.json()
            if "error" in data:  # ArcGIS reports errors inside a 200 response
                raise RuntimeError(data["error"])
            return data
        except Exception as e:  # noqa: BLE001
            if attempt == RETRIES:
                raise
            wait = 2 ** attempt
            print(f"    retry {attempt}/{RETRIES - 1} in {wait}s ({e})")
            time.sleep(wait)
    raise AssertionError("unreachable")


# ------------------------------------------------- ESRI JSON -> shapely (with M)
def fmt(v: float) -> str:
    return repr(float(v))


def esri_to_shapely(g: dict | None, has_m: bool):
    """Convert one ESRI JSON geometry to shapely, keeping M when the layer has it.
    Paths come back as [x, y, m] when returnM=true (no Z on these layers)."""
    if not g:
        return None
    if "x" in g:  # point
        if g.get("x") is None:
            return None
        if has_m and g.get("m") is not None:
            return shapely.from_wkt(f"POINT M ({fmt(g['x'])} {fmt(g['y'])} {fmt(g['m'])})")
        return shapely.Point(g["x"], g["y"])
    if "paths" in g:  # polyline: always written as MultiLineString (WSDOT lines are multi-part)
        parts = []
        for path in g["paths"]:
            if len(path) < 2:
                continue
            if has_m:
                pts = ", ".join(
                    f"{fmt(p[0])} {fmt(p[1])} {fmt(p[2]) if len(p) > 2 and p[2] is not None else 'NaN'}"
                    for p in path
                )
            else:
                pts = ", ".join(f"{fmt(p[0])} {fmt(p[1])}" for p in path)
            parts.append(f"({pts})")
        if not parts:
            return None
        tag = "MULTILINESTRING M" if has_m else "MULTILINESTRING"
        return shapely.from_wkt(f"{tag} ({', '.join(parts)})")
    raise ValueError(f"Unsupported geometry: {list(g)[:5]}")


# ------------------------------------------------------------- layer download
def download_layer(name: str, url: str) -> tuple[gpd.GeoDataFrame, dict]:
    info = request_json(url, {"f": "json"})
    has_m = bool(info.get("hasM"))
    print(f"\n[{name}] {info.get('name')}  geometry={info.get('geometryType')}  hasM={has_m}")

    ids = request_json(f"{url}/query", {"where": "1=1", "returnIdsOnly": "true", "f": "json"})
    object_ids = sorted(ids.get("objectIds") or [])
    oid_field = ids.get("objectIdFieldName", "OBJECTID")
    print(f"    {len(object_ids):,} features to fetch")

    rows, geoms = [], []
    for i in range(0, len(object_ids), CHUNK):
        chunk = object_ids[i : i + CHUNK]
        data = request_json(
            f"{url}/query",
            {
                "objectIds": ",".join(map(str, chunk)),
                "outFields": "*",
                "returnGeometry": "true",
                "returnM": "true" if has_m else "false",
                "outSR": "4326",  # lon/lat; M values are unaffected by reprojection
                "f": "json",
            },
        )
        for feat in data.get("features", []):
            rows.append(feat.get("attributes", {}))
            geoms.append(esri_to_shapely(feat.get("geometry"), has_m))
        done = min(i + CHUNK, len(object_ids))
        print(f"    {done:,}/{len(object_ids):,}", end="\r")
    print()

    gdf = gpd.GeoDataFrame(rows, geometry=geoms, crs="EPSG:4326")
    if oid_field in gdf.columns:
        gdf = gdf.sort_values(oid_field).reset_index(drop=True)

    # Sanity checks
    m_kept = bool(has_m and len(gdf) and shapely.has_m(gdf.geometry.dropna().iloc[0]))
    if has_m and not m_kept:
        print("    WARNING: layer has M values but they did not come through.")
    missing = int(gdf.geometry.isna().sum())
    if missing:
        print(f"    note: {missing} features have no geometry")
    lrs_dates = sorted({str(v) for v in gdf.get("LRS_Date", [])} - {"None", "nan"})

    meta = {
        "url": url,
        "features": len(gdf),
        "expected": len(object_ids),
        "has_m": has_m,
        "m_kept": m_kept,
        "lrs_dates": lrs_dates,
        "missing_geometry": missing,
    }
    return gdf, meta


def write_layer(gdf: gpd.GeoDataFrame, gpkg: Path, name: str, has_m: bool) -> None:
    """Write one layer. The GeoPackage layer must be declared as 'Measured ...'
    up front, otherwise GDAL refuses geometries that carry M values."""
    if not has_m:
        gdf.to_file(gpkg, layer=name, driver="GPKG", engine="pyogrio")
        return
    # geopandas hands GDAL "extended" WKB, whose M flag GDAL rejects, so write
    # ISO WKB through pyogrio's raw API instead.
    kind = gdf.geometry.dropna().geom_type.iloc[0]  # e.g. MultiLineString / Point
    wkb = shapely.to_wkb(gdf.geometry.values, flavor="iso", output_dimension=4)
    attrs = gdf.drop(columns="geometry")
    pyogrio.raw.write(
        str(gpkg),
        geometry=wkb,
        field_data=[attrs[c].to_numpy() for c in attrs.columns],
        fields=list(attrs.columns),
        geometry_type="PointM" if kind == "Point" else f"Measured {kind}",
        crs="EPSG:4326",
        layer=name,
        driver="GPKG",
    )


def verify_m_in_gpkg(gpkg: Path, name: str) -> bool:
    """Read the first stored geometry straight from SQLite and confirm it has M.
    (pyogrio can write M but drops it on read, so we check the raw bytes.)"""
    import sqlite3

    with sqlite3.connect(gpkg) as con:
        row = con.execute(f'SELECT geom FROM "{name}" WHERE geom IS NOT NULL LIMIT 1').fetchone()
    if not row:
        return False
    blob = row[0]
    envelope = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(blob[3] >> 1) & 7]
    return bool(shapely.has_m(shapely.from_wkb(blob[8 + envelope :])))


# ------------------------------------------------------------------ OSM file
def download_osm(dest: Path) -> dict:
    print(f"\n[osm] {OSM_URL}")
    expected = session.get(OSM_URL + ".md5", timeout=60).text.split()[0]
    md5 = hashlib.md5()
    with session.get(OSM_URL, stream=True, timeout=600) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length", 0))
        got = 0
        with open(dest, "wb") as f:
            for block in r.iter_content(1 << 20):
                f.write(block)
                md5.update(block)
                got += len(block)
                if total:
                    print(f"    {got / 1e6:,.0f} / {total / 1e6:,.0f} MB", end="\r")
    print()
    actual = md5.hexdigest()
    if actual != expected:
        raise RuntimeError(f"OSM checksum mismatch: expected {expected}, got {actual}")
    print(f"    checksum OK ({actual})")
    return {"url": OSM_URL, "bytes": dest.stat().st_size, "md5": actual}


# ----------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", default="data")
    ap.add_argument("--layers", nargs="*", choices=list(LAYERS), default=list(LAYERS))
    ap.add_argument("--skip-osm", action="store_true")
    ap.add_argument("--skip-wsdot", action="store_true")
    args = ap.parse_args()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    gpkg = out / "wsdot.gpkg"
    manifest = {"downloaded_at": datetime.now(timezone.utc).isoformat(), "wsdot": {}, "osm": None}

    if not args.skip_wsdot:
        for name in args.layers:
            gdf, meta = download_layer(name, LAYERS[name])
            write_layer(gdf, gpkg, name, meta["has_m"])
            if meta["has_m"]:
                meta["m_kept"] = verify_m_in_gpkg(gpkg, name)
            meta["gpkg_layer"] = name
            manifest["wsdot"][name] = meta
            flag = "M kept" if meta["m_kept"] else ("no M on this layer" if not meta["has_m"] else "M LOST")
            print(f"    saved {meta['features']:,} features to {gpkg}:{name}  ({flag})")

    if not args.skip_osm:
        manifest["osm"] = download_osm(out / "washington-latest.osm.pbf")

    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"\nDone. Manifest: {out / 'manifest.json'}")


if __name__ == "__main__":
    main()
