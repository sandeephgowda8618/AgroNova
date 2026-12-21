# PostgreSQL 16 with PostGIS (dealer, market, profile) and pgvector (knowledge) — AGN-DOC-09 §3
FROM postgis/postgis:16-3.4
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-16-pgvector \
 && rm -rf /var/lib/apt/lists/*
COPY init-databases.sh /docker-entrypoint-initdb.d/10-init-databases.sh
