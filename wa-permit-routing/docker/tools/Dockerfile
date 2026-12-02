FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      gdal-bin osmium-tool osm2pgrouting postgresql-client ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /work
