-- RC-038: weather, soil and crop statistics beside the prices (Optimization and Data Set guidance §8).
-- Daily weather at each in-scope market: ERA5 reanalysis history and the Open-Meteo forecast (CC-BY 4.0).
CREATE TABLE weather_daily (
  market_id        integer      NOT NULL REFERENCES markets(id) ON DELETE CASCADE,
  day              date         NOT NULL,
  kind             varchar(8)   NOT NULL CHECK (kind IN ('observed', 'forecast')),
  temp_max_c       numeric(5,2),
  temp_min_c       numeric(5,2),
  precipitation_mm numeric(7,2),
  rain_mm          numeric(7,2),
  precipitation_h  numeric(5,2),
  et0_mm           numeric(6,2),
  radiation_mj_m2  numeric(6,2),
  wind_max_kmh     numeric(6,2),
  soil_moisture_0_7   numeric(6,4),
  soil_moisture_7_28  numeric(6,4),
  source           varchar(40)  NOT NULL,
  fetched_at       timestamptz  NOT NULL DEFAULT now(),
  CONSTRAINT pk_weather_daily PRIMARY KEY (market_id, day, kind)
);
CREATE INDEX ix_weather_daily_day ON weather_daily (day);

-- ISRIC SoilGrids v2.0 mean topsoil properties at each market (CC-BY 4.0): static, fetched once
CREATE TABLE soil_profiles (
  market_id   integer     NOT NULL PRIMARY KEY REFERENCES markets(id) ON DELETE CASCADE,
  properties  jsonb       NOT NULL,
  source      varchar(40) NOT NULL,
  fetched_at  timestamptz NOT NULL DEFAULT now()
);

-- Crop area, production and yield (Directorate of Economics and Statistics; national and district rows)
CREATE TABLE crop_statistics (
  id            bigserial    PRIMARY KEY,
  crop          varchar(80)  NOT NULL,
  commodity_id  integer      REFERENCES commodities(id),
  season        varchar(30)  NOT NULL,
  year          varchar(9)   NOT NULL,
  scope         varchar(10)  NOT NULL CHECK (scope IN ('national', 'state', 'district')),
  state         varchar(60),
  district      varchar(80),
  area_kha      numeric(12,3),
  production_kt numeric(14,3),
  yield_kg_ha   numeric(10,2),
  source        varchar(60)  NOT NULL,
  CONSTRAINT uq_crop_statistics UNIQUE NULLS NOT DISTINCT (crop, season, year, scope, state, district)
);
CREATE INDEX ix_crop_statistics_commodity ON crop_statistics (commodity_id, scope);
