-- RC-039: incremental recomputation. A fingerprint of each series' latest observations per granularity: the daily
-- INCREMENTAL run recomputes only series whose fingerprint changed (Optimization and Data Set guidance §8).
ALTER TYPE training_trigger ADD VALUE IF NOT EXISTS 'INCREMENTAL';
CREATE TABLE series_inputs (
  series_id    varchar(80) NOT NULL REFERENCES series_registry(series_id) ON DELETE CASCADE,
  granularity  granularity NOT NULL,
  input_hash   char(64)    NOT NULL,
  regime       varchar(24),
  outcome      varchar(20) NOT NULL,
  updated_at   timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_series_inputs PRIMARY KEY (series_id, granularity)
);
