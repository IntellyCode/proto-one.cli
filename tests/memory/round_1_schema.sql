PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS conversations (
  conversation_id TEXT PRIMARY KEY, started_ts REAL NOT NULL, ended_ts REAL,
  n_turns INTEGER NOT NULL DEFAULT 0, ingested_ts REAL, captured_ts REAL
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
    ('confident','gaze_commit','late_commit','hold_expired','text','proactive','barge_in')),
  bridge_source TEXT CHECK (bridge_source IN ('haiku_speculative','clip_bank','none')),
  bridge_text TEXT, task_id TEXT,
  user_valence REAL, user_arousal REAL, affect_conf REAL,
  injected_ids TEXT NOT NULL DEFAULT '[]',
  created_ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS turns_conv_ts ON turns(conversation_id, t_start);
CREATE VIRTUAL TABLE IF NOT EXISTS turn_vec USING vec0(turn_id TEXT PRIMARY KEY, embedding float[768]);
CREATE VIRTUAL TABLE IF NOT EXISTS turn_fts USING fts5(text, content='turns', content_rowid='rowid');

CREATE TABLE IF NOT EXISTS pauses (
  pause_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, turn_id TEXT,
  started_ts REAL NOT NULL, ended_ts REAL NOT NULL,
  verdict TEXT NOT NULL CHECK (verdict IN ('commit','resume')),
  end_of_turn_mode TEXT, ticks TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('committed','user_resumed','committed_then_resumed'))
);

CREATE TABLE IF NOT EXISTS memories (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('episode','fact','preference','reflection','lesson','stance',
                                     'procedure','anticipation','sleep_log')),
  text TEXT NOT NULL, attrs TEXT NOT NULL DEFAULT '{}',
  importance REAL NOT NULL, strength REAL NOT NULL DEFAULT 1.0,
  access_count INTEGER NOT NULL DEFAULT 0, last_accessed_ts REAL NOT NULL, created_ts REAL NOT NULL,
  valid_from REAL, valid_to REAL, supersedes_id TEXT REFERENCES memories(id),
  confidence REAL NOT NULL DEFAULT 0.7,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  source_turn_ids TEXT NOT NULL DEFAULT '[]', scope TEXT, author TEXT NOT NULL, run_id TEXT
);
CREATE INDEX IF NOT EXISTS memories_kind_status_ts ON memories(kind, status, created_ts);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_vec USING vec0(
  memory_id TEXT PRIMARY KEY, embedding float[768], kind TEXT, status TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(text, content='memories', content_rowid='rowid');

CREATE TABLE IF NOT EXISTS links (
  src_id TEXT NOT NULL, dst_id TEXT NOT NULL, relation TEXT NOT NULL, weight REAL NOT NULL,
  created_ts REAL NOT NULL, PRIMARY KEY (src_id, dst_id, relation)
);

CREATE TABLE IF NOT EXISTS principle_revisions (
  rev_id TEXT PRIMARY KEY, principle_id TEXT NOT NULL REFERENCES memories(id),
  version INTEGER NOT NULL,
  op TEXT NOT NULL CHECK (op IN ('create','promote','reword','rescope','add_example','merge','split',
                                 'demote','retire','restore','revert')),
  author TEXT NOT NULL, model TEXT, effort TEXT, reason TEXT NOT NULL,
  old_text TEXT, new_text TEXT, old_attrs TEXT, new_attrs TEXT,
  parent_ids TEXT NOT NULL DEFAULT '[]', observation_ids TEXT NOT NULL DEFAULT '[]',
  ts REAL NOT NULL, run_id TEXT
);
CREATE INDEX IF NOT EXISTS principle_revisions_pid ON principle_revisions(principle_id, version);

CREATE TABLE IF NOT EXISTS worker_tasks (
  task_id TEXT PRIMARY KEY, conversation_id TEXT, origin_turn_id TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('answer','research')), question TEXT NOT NULL,
  effort TEXT NOT NULL CHECK (effort IN ('low','medium','high')),
  status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed','cancelled')),
  created_ts REAL NOT NULL, started_ts REAL, finished_ts REAL,
  speech TEXT, detail TEXT, sources TEXT NOT NULL DEFAULT '[]', cost_usd REAL, error TEXT,
  injected_ids TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS sdk_runs (
  run_id TEXT PRIMARY KEY, role TEXT NOT NULL, model TEXT NOT NULL, effort TEXT NOT NULL,
  job_id TEXT NOT NULL, started_ts REAL NOT NULL, finished_ts REAL NOT NULL,
  num_turns INTEGER NOT NULL, cost_usd REAL, stop_reason TEXT, is_error INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sdk_runs_role_ts ON sdk_runs(role, started_ts);

CREATE TABLE IF NOT EXISTS proposals (
  proposal_id TEXT PRIMARY KEY, source TEXT NOT NULL, source_ref TEXT NOT NULL,
  priority INTEGER NOT NULL, instruction TEXT, text TEXT, evidence_ids TEXT NOT NULL DEFAULT '[]',
  created_ts REAL NOT NULL, expires_ts REAL NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('accepted','deferred','refused','expired','delivered')),
  resolved_ts REAL
);
CREATE INDEX IF NOT EXISTS proposals_ref ON proposals(source_ref);

CREATE TABLE IF NOT EXISTS heartbeat_log (
  tick_id TEXT PRIMARY KEY, tick_type TEXT NOT NULL, ts REAL NOT NULL, page TEXT,
  outcome TEXT NOT NULL CHECK (outcome IN ('quiet','finding','aborted')),
  summary TEXT, question TEXT, importance INTEGER, proposal_id TEXT, cost_usd REAL,
  ingested INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS presence_log (
  ts REAL NOT NULL, present INTEGER NOT NULL, identity TEXT, attention TEXT, activity TEXT, conf REAL);
CREATE TABLE IF NOT EXISTS presence_rollup (
  window_start REAL PRIMARY KEY, present_fraction REAL, dominant_activity TEXT,
  mean_valence REAL, mean_arousal REAL, n_frames_with_face INTEGER);

CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_ts REAL NOT NULL);
