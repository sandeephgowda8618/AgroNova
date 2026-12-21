-- Generated from AGN-DOC-09 for SVC-09 (market-data-service). Do not edit by hand.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE ingestion_kind AS ENUM ('DAILY', 'BACKFILL', 'REPLAY');
CREATE TYPE data_source AS ENUM ('API', 'ARCHIVE');
CREATE TYPE ingestion_run AS ENUM ('CREATED', 'RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED');
CREATE TYPE series_measure AS ENUM ('MODAL', 'ARRIVALS');
CREATE TYPE alert_direction AS ENUM ('ABOVE', 'BELOW');
CREATE TYPE price_alert AS ENUM ('ARMED', 'TRIGGERED', 'EXPIRED', 'DELETED');
CREATE TYPE granularity AS ENUM ('WEEKLY', 'MONTHLY');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE commodities (
  id int NOT NULL,
  crop_code varchar(30) NOT NULL,
  name varchar(60) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_commodities PRIMARY KEY (id)
);
CREATE TRIGGER trg_commodities_updated BEFORE UPDATE ON commodities FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE markets (
  id int NOT NULL,
  code varchar(40) NOT NULL,
  name varchar(80) NOT NULL,
  district_code varchar(8),
  location geography(Point,4326),
  in_scope boolean NOT NULL DEFAULT false,
  completeness numeric(5,4),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_markets PRIMARY KEY (id),
  CONSTRAINT uq_markets_code UNIQUE (code)
);
CREATE INDEX ix_markets_location ON markets USING gist (location) WHERE location IS NOT NULL;
CREATE INDEX ix_markets_scope ON markets USING btree (in_scope);
CREATE TRIGGER trg_markets_updated BEFORE UPDATE ON markets FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE market_holidays (
  market_id int NOT NULL,
  holiday_date date NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_market_holidays PRIMARY KEY (market_id, holiday_date),
  CONSTRAINT fk_market_holidays_market_id FOREIGN KEY (market_id) REFERENCES markets (id) ON DELETE CASCADE
);
CREATE TABLE ingestion_runs (
  id uuid NOT NULL,
  kind ingestion_kind NOT NULL,
  source data_source NOT NULL,
  status ingestion_run NOT NULL DEFAULT 'CREATED',
  range_from date NOT NULL,
  range_to date NOT NULL,
  records_in int NOT NULL DEFAULT 0,
  upserted int NOT NULL DEFAULT 0,
  unchanged int NOT NULL DEFAULT 0,
  quarantined int NOT NULL DEFAULT 0,
  requested_by uuid,
  started_at timestamptz,
  finished_at timestamptz,
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_ingestion_runs PRIMARY KEY (id)
);
CREATE INDEX ix_ingestion_runs_recent ON ingestion_runs USING btree (started_at DESC);
CREATE TRIGGER trg_ingestion_runs_updated BEFORE UPDATE ON ingestion_runs FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE raw_payloads (
  id uuid NOT NULL,
  run_id uuid NOT NULL,
  request jsonb NOT NULL,
  response_gz bytea NOT NULL,
  fetched_at timestamptz NOT NULL DEFAULT now(),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_raw_payloads PRIMARY KEY (id, fetched_at),
  CONSTRAINT fk_raw_payloads_run_id FOREIGN KEY (run_id) REFERENCES ingestion_runs (id)
)
PARTITION BY RANGE (fetched_at);
CREATE TABLE raw_payloads_default PARTITION OF raw_payloads DEFAULT;
CREATE TABLE price_observations (
  id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  trade_date date NOT NULL,
  market_id int NOT NULL,
  commodity_id int NOT NULL,
  variety varchar(60) NOT NULL,
  grade varchar(30) NOT NULL,
  min_price numeric(10,2) NOT NULL,
  max_price numeric(10,2) NOT NULL,
  modal_price numeric(10,2) NOT NULL,
  arrivals_tonnes numeric(12,3),
  revision smallint NOT NULL DEFAULT 1,
  source data_source NOT NULL,
  run_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_price_observations PRIMARY KEY (id, trade_date),
  CONSTRAINT fk_price_observations_market_id FOREIGN KEY (market_id) REFERENCES markets (id),
  CONSTRAINT fk_price_observations_commodity_id FOREIGN KEY (commodity_id) REFERENCES commodities (id),
  CONSTRAINT fk_price_observations_run_id FOREIGN KEY (run_id) REFERENCES ingestion_runs (id),
  CONSTRAINT uq_price_observations_1 UNIQUE (trade_date, market_id, commodity_id, variety, grade),
  CONSTRAINT ck_price_observations_2 CHECK (min_price <= modal_price AND modal_price <= max_price)
)
PARTITION BY RANGE (trade_date);
CREATE INDEX ix_price_observations_series ON price_observations USING btree (commodity_id, market_id, trade_date DESC);
CREATE INDEX ix_price_observations_run ON price_observations USING btree (run_id);
CREATE TRIGGER trg_price_observations_updated BEFORE UPDATE ON price_observations FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE price_observations_default PARTITION OF price_observations DEFAULT;
CREATE TABLE price_observation_revisions (
  observation_id bigint NOT NULL,
  trade_date date NOT NULL,
  revision smallint NOT NULL,
  previous_values jsonb NOT NULL,
  replaced_at timestamptz NOT NULL DEFAULT now(),
  run_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_price_observation_revisions PRIMARY KEY (observation_id, revision),
  CONSTRAINT fk_price_observation_revisions_run_id FOREIGN KEY (run_id) REFERENCES ingestion_runs (id),
  CONSTRAINT fk_price_observation_revisions_1 FOREIGN KEY (observation_id, trade_date) REFERENCES price_observations (id, trade_date)
);
CREATE TABLE quarantine (
  id uuid NOT NULL,
  run_id uuid NOT NULL,
  raw jsonb NOT NULL,
  failed_check varchar(40) NOT NULL,
  resolved_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_quarantine PRIMARY KEY (id),
  CONSTRAINT fk_quarantine_run_id FOREIGN KEY (run_id) REFERENCES ingestion_runs (id)
);
CREATE INDEX ix_quarantine_run ON quarantine USING btree (run_id);
CREATE INDEX ix_quarantine_open ON quarantine USING btree (created_at) WHERE resolved_at IS NULL;
CREATE TRIGGER trg_quarantine_updated BEFORE UPDATE ON quarantine FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE series (
  id varchar(80) NOT NULL,
  commodity_id int NOT NULL,
  market_id int NOT NULL,
  measure series_measure NOT NULL,
  first_date date,
  last_date date,
  is_stale boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_series PRIMARY KEY (id),
  CONSTRAINT fk_series_commodity_id FOREIGN KEY (commodity_id) REFERENCES commodities (id),
  CONSTRAINT fk_series_market_id FOREIGN KEY (market_id) REFERENCES markets (id)
);
CREATE INDEX ix_series_pair ON series USING btree (commodity_id, market_id, measure);
CREATE TRIGGER trg_series_updated BEFORE UPDATE ON series FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE alerts (
  id uuid NOT NULL,
  user_id uuid NOT NULL,
  series_id varchar(80) NOT NULL,
  direction alert_direction NOT NULL,
  threshold numeric(10,2) NOT NULL,
  status price_alert NOT NULL DEFAULT 'ARMED',
  last_price numeric(10,2),
  triggered_at timestamptz,
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_alerts PRIMARY KEY (id),
  CONSTRAINT fk_alerts_series_id FOREIGN KEY (series_id) REFERENCES series (id)
);
CREATE INDEX ix_alerts_armed ON alerts USING btree (series_id) WHERE status IN ('ARMED','TRIGGERED');
CREATE INDEX ix_alerts_user ON alerts USING btree (user_id);
CREATE TRIGGER trg_alerts_updated BEFORE UPDATE ON alerts FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE forecasts_read (
  series_id varchar(80) NOT NULL,
  granularity granularity NOT NULL,
  model varchar(40) NOT NULL,
  model_version varchar(40) NOT NULL,
  trained_at timestamptz NOT NULL,
  mase real NOT NULL,
  baseline boolean NOT NULL DEFAULT false,
  horizon jsonb NOT NULL,
  source_event_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_forecasts_read PRIMARY KEY (series_id, granularity),
  CONSTRAINT fk_forecasts_read_series_id FOREIGN KEY (series_id) REFERENCES series (id)
);
CREATE TRIGGER trg_forecasts_read_updated BEFORE UPDATE ON forecasts_read FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE outbox_events (
  id uuid NOT NULL,
  seq bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  event_type varchar(80) NOT NULL,
  partition_key varchar(80) NOT NULL,
  payload jsonb NOT NULL,
  status outbox_record NOT NULL DEFAULT 'PENDING',
  created_at timestamptz NOT NULL DEFAULT now(),
  published_at timestamptz,
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_outbox_events PRIMARY KEY (id)
);
CREATE INDEX ix_outbox_events_pending ON outbox_events USING btree (seq) WHERE status = 'PENDING';
CREATE TRIGGER trg_outbox_events_updated BEFORE UPDATE ON outbox_events FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE processed_events (
  event_id uuid NOT NULL,
  event_type varchar(80) NOT NULL,
  status consumed_event NOT NULL DEFAULT 'RECEIVED',
  attempts smallint NOT NULL DEFAULT 0,
  last_error text,
  processed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_processed_events PRIMARY KEY (event_id)
);
CREATE INDEX ix_processed_events_age ON processed_events USING btree (processed_at);
