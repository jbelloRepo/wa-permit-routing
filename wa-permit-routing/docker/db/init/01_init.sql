-- Runs once, the first time the database container starts.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgrouting;
CREATE EXTENSION IF NOT EXISTS hstore;

CREATE SCHEMA IF NOT EXISTS wsdot;  -- raw WSDOT layers, as downloaded
CREATE SCHEMA IF NOT EXISTS osm;    -- raw OSM import (osm2pgrouting + GDAL)
CREATE SCHEMA IF NOT EXISTS ref;    -- cleaned lookup tables and functions the app uses
CREATE SCHEMA IF NOT EXISTS app;    -- runs, test permits, results
