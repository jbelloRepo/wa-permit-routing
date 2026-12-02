# Official Postgres 16 on Debian bookworm, plus PostGIS 3 and pgRouting from the
# PostgreSQL apt repository (already set up in this image).
FROM postgres:16-bookworm
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      postgresql-16-postgis-3 \
      postgresql-16-postgis-3-scripts \
      postgresql-16-pgrouting \
 && rm -rf /var/lib/apt/lists/*
