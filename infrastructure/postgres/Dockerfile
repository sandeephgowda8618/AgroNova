# PostgreSQL 16 with PostGIS (dealer, market, profile) and pgvector (knowledge), AGN-DOC-09 §3.
# The official multi-arch image (amd64 for CI, arm64 natively on the reference Mac) plus the PostGIS and pgvector
# packages from the PostgreSQL apt repository it already uses. postgis/postgis:16-3.4 was amd64-only and based on
# Debian bullseye, which that repository no longer serves (RC-032). Base pinned by digest (AGN-DOC-20 §10).
FROM postgres:16-bookworm@sha256:13549a9e842d6c688c77087e518976f54fa998fb961eeb642e9f86ff0af27caa
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-16-postgis-3 postgresql-16-postgis-3-scripts \
      postgresql-16-pgvector \
 && rm -rf /var/lib/apt/lists/*
COPY init-databases.sh /docker-entrypoint-initdb.d/10-init-databases.sh
