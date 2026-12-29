CREATE TABLE IF NOT EXISTS conversations (
  conversation_id TEXT PRIMARY KEY, started_ts REAL NOT NULL, ended_ts REAL,
  off_record INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS turns (
  turn_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
  speaker TEXT NOT NULL CHECK (speaker IN ('user','assistant')),
  channel TEXT NOT NULL CHECK (channel IN ('voice','text')),
  t_start REAL NOT NULL, t_end REAL NOT NULL, text TEXT NOT NULL,
  was_interrupted INTEGER NOT NULL DEFAULT 0, interrupted_at_fraction REAL,
  latency_to_first_audio_ms REAL, stt_mean_confidence REAL,
  end_of_turn_mode TEXT CHECK (end_of_turn_mode IN
    ('confident','gaze_commit','late_commit','hold_expired','text','proactive','barge_in','repair')),
  created_ts REAL NOT NULL,
  utterance_id TEXT, raw_text TEXT,
  off_record INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT 'system1', opener_text TEXT
);
CREATE INDEX IF NOT EXISTS turns_conv_ts ON turns(conversation_id, t_start);
CREATE INDEX IF NOT EXISTS turns_speaker_ts ON turns(speaker, t_start);

CREATE TABLE IF NOT EXISTS corrections (
  turn_id TEXT NOT NULL REFERENCES turns(turn_id),
  raw_span TEXT NOT NULL, term TEXT NOT NULL,
  method TEXT NOT NULL CHECK (method IN ('alias','fuzzy')), cost REAL NOT NULL,
  start_ts REAL NOT NULL, end_ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS corrections_turn ON corrections(turn_id);

CREATE TABLE IF NOT EXISTS exchange_summaries (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT NOT NULL, conversation_id TEXT, ts REAL,
  summary TEXT
);

CREATE TABLE IF NOT EXISTS intentions (
  intention_id TEXT PRIMARY KEY, text TEXT NOT NULL, due_ts REAL,
  status TEXT NOT NULL CHECK (status IN ('open','done','dropped')),
  created_ts REAL NOT NULL, done_ts REAL
);
CREATE INDEX IF NOT EXISTS intentions_open ON intentions(status, due_ts);

CREATE TABLE IF NOT EXISTS notices (
  key TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, ts REAL NOT NULL,
  expires_ts REAL, told_ts REAL
);

CREATE TABLE IF NOT EXISTS sdk_runs (
  run_id TEXT PRIMARY KEY, role TEXT NOT NULL, model TEXT NOT NULL, effort TEXT NOT NULL,
  job_id TEXT NOT NULL, started_ts REAL NOT NULL, finished_ts REAL NOT NULL,
  num_turns INTEGER NOT NULL, cost_usd REAL, stop_reason TEXT, is_error INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sdk_runs_role_ts ON sdk_runs(role, started_ts);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_ts REAL NOT NULL);
