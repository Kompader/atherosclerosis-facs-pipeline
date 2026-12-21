PRAGMA foreign_keys = ON;

CREATE TABLE analysis_run (
  run_id TEXT PRIMARY KEY,
  source TEXT NOT NULL CHECK(source IN ('synthetic_demo','flowjo')),
  panel_id TEXT NOT NULL,
  flowjo_version TEXT,
  export_sha256 TEXT NOT NULL,
  manifest_sha256 TEXT NOT NULL,
  config_sha256 TEXT NOT NULL,
  workspace_sha256 TEXT,
  min_events INTEGER NOT NULL CHECK(min_events > 0),
  min_live_pct REAL NOT NULL CHECK(min_live_pct BETWEEN 0 AND 100),
  min_cd45 INTEGER NOT NULL CHECK(min_cd45 > 0),
  CHECK(source <> 'flowjo' OR (flowjo_version IS NOT NULL AND workspace_sha256 IS NOT NULL))
);
CREATE TABLE cohort (
  cohort_id TEXT PRIMARY KEY,
  genotype TEXT NOT NULL,
  diet TEXT NOT NULL,
  week INTEGER NOT NULL CHECK(week >= 0),
  UNIQUE(genotype,diet,week)
);
CREATE TABLE animal (
  mouse_id TEXT PRIMARY KEY,
  cohort_id TEXT NOT NULL REFERENCES cohort(cohort_id),
  sex TEXT NOT NULL CHECK(sex IN ('F','M','U'))
);
CREATE TABLE sample (
  sample_id TEXT PRIMARY KEY,
  mouse_id TEXT NOT NULL UNIQUE REFERENCES animal(mouse_id),
  tissue TEXT NOT NULL
);
CREATE TABLE acquisition (
  sample_id TEXT PRIMARY KEY REFERENCES sample(sample_id),
  filename TEXT NOT NULL UNIQUE,
  fcs_sha256 TEXT NOT NULL UNIQUE,
  raw_events INTEGER NOT NULL CHECK(raw_events >= 0)
);
CREATE TABLE gate (
  gate_id TEXT PRIMARY KEY,
  parent_id TEXT REFERENCES gate(gate_id),
  label TEXT NOT NULL,
  definition TEXT NOT NULL,
  export_column TEXT NOT NULL UNIQUE
);
CREATE TABLE gate_count (
  run_id TEXT NOT NULL REFERENCES analysis_run(run_id),
  sample_id TEXT NOT NULL REFERENCES acquisition(sample_id),
  gate_id TEXT NOT NULL REFERENCES gate(gate_id),
  event_count INTEGER NOT NULL CHECK(typeof(event_count)='integer' AND event_count>=0),
  PRIMARY KEY(run_id,sample_id,gate_id)
);
CREATE TABLE endpoint (
  endpoint_id TEXT PRIMARY KEY,
  gate_id TEXT NOT NULL REFERENCES gate(gate_id),
  denominator_id TEXT NOT NULL REFERENCES gate(gate_id),
  label TEXT NOT NULL
);
CREATE INDEX sample_cohort ON animal(cohort_id);
CREATE INDEX count_gate ON gate_count(gate_id,run_id);
