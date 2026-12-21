-- Generated from AGN-DOC-09 for SVC-10 (forecasting-service). Do not edit by hand.
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE forecast_kind AS ENUM ('PRICE', 'ARRIVAL', 'DEMAND');
CREATE TYPE series_class AS ENUM ('REGULAR', 'INTERMITTENT');
CREATE TYPE training_trigger AS ENUM ('SCHEDULE', 'DRIFT', 'MANUAL');
CREATE TYPE training_run AS ENUM ('CREATED', 'RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED');
CREATE TYPE granularity AS ENUM ('WEEKLY', 'MONTHLY');
CREATE TYPE forecast AS ENUM ('PENDING', 'BACKTESTING', 'PUBLISHED', 'BASELINE', 'OUTDATED', 'FAILED');
CREATE TYPE dealer_category AS ENUM ('SEED', 'FERTILISER', 'PESTICIDE', 'EQUIPMENT');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE series_registry (
  series_id varchar(80) NOT NULL,
  kind forecast_kind NOT NULL,
  classification series_class NOT NULL,
  history_weeks int NOT NULL DEFAULT 0,
  classified_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_series_registry PRIMARY KEY (series_id)
);
CREATE TRIGGER trg_series_registry_updated BEFORE UPDATE ON series_registry FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE training_runs (
  id uuid NOT NULL,
  trigger training_trigger NOT NULL,
  status training_run NOT NULL DEFAULT 'CREATED',
  series_count int NOT NULL DEFAULT 0,
  started_at timestamptz,
  finished_at timestamptz,
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_training_runs PRIMARY KEY (id)
);
CREATE TRIGGER trg_training_runs_updated BEFORE UPDATE ON training_runs FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE backtests (
  id uuid NOT NULL,
  run_id uuid NOT NULL,
  series_id varchar(80) NOT NULL,
  granularity granularity NOT NULL,
  model varchar(40) NOT NULL,
  folds smallint NOT NULL,
  mase real,
  mape real,
  coverage80 real,
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_backtests PRIMARY KEY (id),
  CONSTRAINT fk_backtests_run_id FOREIGN KEY (run_id) REFERENCES training_runs (id) ON DELETE CASCADE,
  CONSTRAINT fk_backtests_series_id FOREIGN KEY (series_id) REFERENCES series_registry (series_id)
);
CREATE INDEX ix_backtests_run_series ON backtests USING btree (run_id, series_id);
CREATE TABLE model_selections (
  id uuid NOT NULL,
  run_id uuid NOT NULL,
  series_id varchar(80) NOT NULL,
  granularity granularity NOT NULL,
  chosen_model varchar(40) NOT NULL,
  mase real NOT NULL,
  baseline boolean NOT NULL DEFAULT false,
  report jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_model_selections PRIMARY KEY (id),
  CONSTRAINT fk_model_selections_run_id FOREIGN KEY (run_id) REFERENCES training_runs (id) ON DELETE CASCADE,
  CONSTRAINT fk_model_selections_series_id FOREIGN KEY (series_id) REFERENCES series_registry (series_id)
);
CREATE INDEX ix_model_selections_series ON model_selections USING btree (series_id, granularity);
CREATE TABLE forecasts (
  id uuid NOT NULL,
  series_id varchar(80) NOT NULL,
  granularity granularity NOT NULL,
  selection_id uuid NOT NULL,
  status forecast NOT NULL DEFAULT 'PENDING',
  model_version varchar(40) NOT NULL,
  mlflow_run_id varchar(40) NOT NULL,
  horizon jsonb NOT NULL,
  is_current boolean NOT NULL DEFAULT false,
  published_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_forecasts PRIMARY KEY (id),
  CONSTRAINT fk_forecasts_series_id FOREIGN KEY (series_id) REFERENCES series_registry (series_id),
  CONSTRAINT fk_forecasts_selection_id FOREIGN KEY (selection_id) REFERENCES model_selections (id)
);
CREATE UNIQUE INDEX uq_forecasts_1 ON forecasts (series_id, granularity) WHERE is_current;
CREATE TRIGGER trg_forecasts_updated BEFORE UPDATE ON forecasts FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE demand_signals (
  district_code varchar(8) NOT NULL,
  category dealer_category NOT NULL,
  week_start date NOT NULL,
  inquiry_count int NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_demand_signals PRIMARY KEY (district_code, category, week_start)
);
CREATE TRIGGER trg_demand_signals_updated BEFORE UPDATE ON demand_signals FOR EACH ROW EXECUTE FUNCTION set_updated_at();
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
