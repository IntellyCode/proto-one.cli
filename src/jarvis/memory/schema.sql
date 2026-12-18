PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS conversations (
  conversation_id TEXT PRIMARY KEY, started_ts REAL NOT NULL, ended_ts REAL,
  n_turns INTEGER NOT NULL DEFAULT 0, ingested_ts REAL, captured_ts REAL,
  ingest_attempts INTEGER NOT NULL DEFAULT 0, ingest_retry_ts REAL, ingest_parked_ts REAL,
  capture_attempts INTEGER NOT NULL DEFAULT 0, capture_retry_ts REAL, capture_parked_ts REAL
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
  bridge_source TEXT CHECK (bridge_source IN ('clip_bank','none')),
  bridge_text TEXT, task_id TEXT,
  user_valence REAL, user_arousal REAL, affect_conf REAL,
  injected_ids TEXT NOT NULL DEFAULT '[]',
  created_ts REAL NOT NULL,
  utterance_id TEXT, raw_text TEXT, person_id TEXT, addressee_id TEXT,
  off_record INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT 'system1', opener_text TEXT
);
CREATE INDEX IF NOT EXISTS turns_conv_ts ON turns(conversation_id, t_start);
CREATE VIRTUAL TABLE IF NOT EXISTS turn_vec USING vec0(turn_id TEXT PRIMARY KEY, embedding float[768]);
CREATE VIRTUAL TABLE IF NOT EXISTS turn_fts USING fts5(text, content='turns', content_rowid='rowid');

CREATE TABLE IF NOT EXISTS pauses (
  pause_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, turn_id TEXT,
  started_ts REAL NOT NULL, ended_ts REAL NOT NULL,
  verdict TEXT NOT NULL CHECK (verdict IN ('commit','resume')),
  end_of_turn_mode TEXT, ticks TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('committed','user_resumed','committed_then_resumed')),
  mode TEXT NOT NULL DEFAULT 'normal', rule_version TEXT NOT NULL DEFAULT 'fusion-1',
  audio_path TEXT, censored INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS memories (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('episode','fact','preference','reflection','lesson','stance',
                                     'procedure','anticipation','sleep_log','gist','note')),
  text TEXT NOT NULL, attrs TEXT NOT NULL DEFAULT '{}',
  importance REAL NOT NULL, strength REAL NOT NULL DEFAULT 1.0,
  access_count INTEGER NOT NULL DEFAULT 0, last_accessed_ts REAL NOT NULL, created_ts REAL NOT NULL,
  valid_from REAL, valid_to REAL, supersedes_id TEXT REFERENCES memories(id),
  confidence REAL NOT NULL DEFAULT 0.7,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  source_turn_ids TEXT NOT NULL DEFAULT '[]', scope TEXT, author TEXT NOT NULL, run_id TEXT,
  speaker_id TEXT, subject_id TEXT,
  visibility TEXT NOT NULL DEFAULT 'shared' CHECK (visibility IN ('private','shared')),
  core_rank INTEGER
);
CREATE INDEX IF NOT EXISTS memories_kind_status_ts ON memories(kind, status, created_ts);
CREATE INDEX IF NOT EXISTS memories_gist_page ON memories(json_extract(attrs, '$.page')) WHERE kind = 'gist';
CREATE VIRTUAL TABLE IF NOT EXISTS memory_vec USING vec0(
  memory_id TEXT PRIMARY KEY, embedding float[768], kind TEXT, status TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(text, content='memories', content_rowid='rowid');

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
  kind TEXT NOT NULL CHECK (kind IN ('answer','research','code','write')), question TEXT NOT NULL,
  effort TEXT NOT NULL CHECK (effort IN ('low','medium','high')),
  status TEXT NOT NULL CHECK (status IN
    ('queued','running','waiting','done','failed','cancelled')),
  created_ts REAL NOT NULL, started_ts REAL, finished_ts REAL,
  speech TEXT, detail TEXT, sources TEXT NOT NULL DEFAULT '[]', cost_usd REAL, error TEXT,
  injected_ids TEXT NOT NULL DEFAULT '[]',
  gisted_ts REAL,
  started_by TEXT NOT NULL DEFAULT 'quick',
  said TEXT NOT NULL DEFAULT '', done_when TEXT NOT NULL DEFAULT '', cwd TEXT,
  writes TEXT NOT NULL DEFAULT '[]',
  deliver TEXT NOT NULL DEFAULT 'now' CHECK (deliver IN ('now','on_ask')),
  session_id TEXT, round INTEGER NOT NULL DEFAULT 1,
  evidence TEXT NOT NULL DEFAULT '[]', evidence_note TEXT,
  evidence_misses TEXT NOT NULL DEFAULT '[]', places TEXT NOT NULL DEFAULT '[]',
  held INTEGER NOT NULL DEFAULT 0, model TEXT,
  owner_started INTEGER NOT NULL DEFAULT 0,
  screen INTEGER NOT NULL DEFAULT 0,
  worker_type TEXT,
  persistent INTEGER NOT NULL DEFAULT 0,
  skills TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS task_messages (
  task_id TEXT NOT NULL, ts REAL NOT NULL, sender TEXT NOT NULL, text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS task_messages_task ON task_messages (task_id, ts);

CREATE TABLE IF NOT EXISTS places (
  path TEXT PRIMARY KEY, what TEXT NOT NULL, vector BLOB,
  last_used_ts REAL NOT NULL, uses INTEGER NOT NULL DEFAULT 0, created_ts REAL NOT NULL,
  stale_ts REAL
);

CREATE TABLE IF NOT EXISTS intentions (
  intention_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL DEFAULT 'say' CHECK (kind IN ('say','check','night','curiosity')),
  text TEXT NOT NULL,
  trigger TEXT NOT NULL CHECK (trigger IN ('clock','cue','both','night','curiosity')),
  due_ts REAL, cue TEXT,
  status TEXT NOT NULL CHECK (status IN ('open','done','dropped')),
  created_ts REAL NOT NULL, done_ts REAL, turn_id TEXT, task_id TEXT
);
CREATE INDEX IF NOT EXISTS intentions_open ON intentions(status, due_ts);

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
  ingested INTEGER NOT NULL DEFAULT 0,
  gist TEXT, gist_ingested INTEGER NOT NULL DEFAULT 0, prediction_id TEXT, appraisal_id TEXT
);

CREATE TABLE IF NOT EXISTS presence_log (
  ts REAL NOT NULL, present INTEGER NOT NULL, identity TEXT, attention TEXT, activity TEXT, conf REAL);
CREATE TABLE IF NOT EXISTS presence_rollup (
  window_start REAL PRIMARY KEY, present_fraction REAL, dominant_activity TEXT,
  mean_valence REAL, mean_arousal REAL, n_frames_with_face INTEGER);

CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_ts REAL NOT NULL);

CREATE TABLE IF NOT EXISTS persons (
  person_id TEXT PRIMARY KEY, name TEXT, guest_number INTEGER UNIQUE,
  created_ts REAL NOT NULL, last_spoken_ts REAL
);
CREATE TABLE IF NOT EXISTS person_names (
  person_id TEXT NOT NULL REFERENCES persons(person_id) ON DELETE CASCADE, name TEXT NOT NULL,
  created_ts REAL NOT NULL, PRIMARY KEY (person_id, name)
);
CREATE TABLE IF NOT EXISTS voice_profiles (
  person_id TEXT PRIMARY KEY REFERENCES persons(person_id) ON DELETE CASCADE,
  centroid TEXT NOT NULL, embeddings TEXT NOT NULL, n_updates INTEGER NOT NULL,
  updated_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS speaker_corrections (
  segment_id TEXT PRIMARY KEY, start_ts REAL NOT NULL, end_ts REAL NOT NULL,
  attributed_id TEXT REFERENCES persons(person_id) ON DELETE SET NULL,
  corrected_id TEXT NOT NULL REFERENCES persons(person_id) ON DELETE CASCADE,
  turn_id TEXT NOT NULL, ts REAL NOT NULL, score REAL, embedding TEXT NOT NULL, applied_ts REAL
);

CREATE TABLE IF NOT EXISTS lexicon_terms (
  term_id TEXT PRIMARY KEY, person_id TEXT NOT NULL DEFAULT 'owner', term TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('name','term','phrase')),
  source TEXT NOT NULL CHECK (source IN ('seed','wiki','owner_typed','correction','cited')),
  state TEXT NOT NULL CHECK (state IN ('known','active','retired')),
  hits INTEGER NOT NULL DEFAULT 0, created_ts REAL NOT NULL, last_seen_ts REAL,
  UNIQUE (person_id, term)
);
CREATE TABLE IF NOT EXISTS lexicon_aliases (
  alias_id TEXT PRIMARY KEY, term_id TEXT NOT NULL REFERENCES lexicon_terms(term_id),
  person_id TEXT NOT NULL DEFAULT 'owner', alias TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('candidate','active','blocked','retired')),
  confidence REAL NOT NULL, evidence TEXT NOT NULL DEFAULT '[]',
  n_conversations INTEGER NOT NULL DEFAULT 0, hits INTEGER NOT NULL DEFAULT 0,
  undone INTEGER NOT NULL DEFAULT 0, created_ts REAL NOT NULL, accepted_ts REAL, retired_ts REAL,
  retired_reason TEXT, UNIQUE (person_id, alias, term_id)
);
CREATE TABLE IF NOT EXISTS lexicon_events (
  event_id TEXT PRIMARY KEY, person_id TEXT NOT NULL DEFAULT 'owner', turn_id TEXT NOT NULL,
  utterance_id TEXT, raw_span TEXT NOT NULL, term_id TEXT NOT NULL, alias_id TEXT, cost REAL NOT NULL,
  method TEXT NOT NULL CHECK (method IN ('alias','fuzzy')),
  outcome TEXT NOT NULL DEFAULT 'applied' CHECK (outcome IN ('applied','undone')),
  start_ts REAL, end_ts REAL, ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS lexicon_events_turn ON lexicon_events(turn_id);
CREATE TABLE IF NOT EXISTS lexicon_revisions (
  rev_id TEXT PRIMARY KEY, person_id TEXT NOT NULL DEFAULT 'owner', target_id TEXT NOT NULL,
  op TEXT NOT NULL CHECK (op IN ('add_term','promote','propose_alias','support_alias','accept_alias',
                                 'block_alias','retire_alias','undo')),
  author TEXT NOT NULL, model TEXT, reason TEXT NOT NULL, evidence TEXT NOT NULL DEFAULT '[]',
  confidence REAL, run_id TEXT, ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS appraisals (
  appraisal_id TEXT PRIMARY KEY,
  ts REAL NOT NULL,
  source_kind TEXT NOT NULL CHECK (source_kind IN
    ('conversation','heartbeat_read','worker_result','prediction_check','taste_duel')),
  source_ref TEXT NOT NULL,
  conversation_id TEXT,
  episode TEXT NOT NULL,
  quote TEXT,
  novelty TEXT NOT NULL CHECK (novelty IN ('expected','new','surprising')),
  prediction_id TEXT,
  prediction_outcome TEXT CHECK (prediction_outcome IN ('hit','partial','miss')),
  concern_ids TEXT NOT NULL,
  conduciveness TEXT NOT NULL CHECK (conduciveness IN ('helps','hinders','mixed','neutral')),
  agency TEXT NOT NULL CHECK (agency IN ('self','denis','author','world')),
  coping TEXT NOT NULL CHECK (coping IN ('handled','within_reach','beyond_me')),
  norm_fit TEXT NOT NULL CHECK (norm_fit IN ('fits','strains')),
  norm_commit_id TEXT,
  feeling TEXT NOT NULL CHECK (feeling IN ('interest','fascination','amusement','satisfaction',
    'admiration','warmth','boredom','frustration','confusion','embarrassment','unease')),
  salience INTEGER NOT NULL CHECK (salience BETWEEN 1 AND 3),
  elegance INTEGER CHECK (elegance BETWEEN -2 AND 2),
  elegance_reason TEXT,
  bearing TEXT NOT NULL DEFAULT '[]',
  reason TEXT NOT NULL,
  signal_ids TEXT NOT NULL DEFAULT '[]',
  weight REAL NOT NULL,
  model TEXT NOT NULL, effort TEXT NOT NULL, run_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','expired','reverted'))
);
CREATE INDEX IF NOT EXISTS appraisals_ts ON appraisals(ts);

CREATE TABLE IF NOT EXISTS predictions (
  prediction_id TEXT PRIMARY KEY, ts REAL NOT NULL, topic TEXT NOT NULL, source_ref TEXT NOT NULL,
  text TEXT NOT NULL, outcome TEXT CHECK (outcome IN ('hit','partial','miss')),
  evidence_quote TEXT, graded_ts REAL, quote_verified INTEGER
);

CREATE TABLE IF NOT EXISTS turn_signals (
  turn_id TEXT NOT NULL REFERENCES turns(turn_id),
  signal TEXT NOT NULL CHECK (signal IN ('praise','frustration','challenge','repair_request',
    'engaged_followup','interruption','laughter','disengaged')),
  confidence REAL NOT NULL, detector TEXT NOT NULL, ts REAL NOT NULL,
  PRIMARY KEY (turn_id, signal, detector)
);

CREATE TABLE IF NOT EXISTS humour_attempts (
  turn_id TEXT NOT NULL REFERENCES turns(turn_id), type TEXT NOT NULL,
  outcome TEXT CHECK (outcome IN ('landed','missed','neutral')), ts REAL NOT NULL,
  PRIMARY KEY (turn_id, type)
);

CREATE TABLE IF NOT EXISTS traits (
  trait_id TEXT PRIMARY KEY,
  family TEXT NOT NULL,
  text TEXT NOT NULL,
  example TEXT,
  strength REAL NOT NULL,
  stage TEXT NOT NULL CHECK (stage IN ('seed','candidate','active','fading','retired')),
  origin TEXT NOT NULL CHECK (origin IN ('seed_core','evolved','denis_edit')),
  version INTEGER NOT NULL,
  scope_tags TEXT NOT NULL DEFAULT '[]',
  appraisal_ids TEXT NOT NULL DEFAULT '[]',
  counter_ids TEXT NOT NULL DEFAULT '[]',
  pressure REAL NOT NULL DEFAULT 0,
  n_sessions INTEGER NOT NULL DEFAULT 0, first_ts REAL NOT NULL, last_support_ts REAL,
  cooldown_until REAL,
  pinned INTEGER NOT NULL DEFAULT 0,
  lp_score REAL,
  attempts INTEGER, landed INTEGER,
  created_ts REAL NOT NULL, updated_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS trait_revisions (
  rev_id TEXT PRIMARY KEY, trait_id TEXT NOT NULL REFERENCES traits(trait_id),
  version INTEGER NOT NULL,
  op TEXT NOT NULL CHECK (op IN ('create','adopt','reword','strengthen','weaken','merge','split',
    'fade','retire','restore','revert','denis_edit','decline')),
  author TEXT NOT NULL,
  model TEXT, effort TEXT,
  reason TEXT NOT NULL,
  old_text TEXT, new_text TEXT, old_strength REAL, new_strength REAL,
  appraisal_ids TEXT NOT NULL DEFAULT '[]', parent_ids TEXT NOT NULL DEFAULT '[]',
  personality_version TEXT NOT NULL, before_hash TEXT NOT NULL,
  ts REAL NOT NULL, run_id TEXT
);

CREATE TABLE IF NOT EXISTS personality_versions (
  version_id TEXT PRIMARY KEY,
  ts REAL NOT NULL, trait_hash TEXT NOT NULL,
  block_text TEXT NOT NULL,
  rev_ids TEXT NOT NULL,
  probe_scores TEXT,
  status TEXT NOT NULL CHECK (status IN ('shadow','active','held','reverted')),
  parent_version TEXT
);

CREATE TABLE IF NOT EXISTS thoughts (
  thought_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
  level TEXT NOT NULL CHECK (level IN ('second','background')),
  text TEXT NOT NULL, grounds TEXT, as_of_turn_id TEXT NOT NULL,
  fate TEXT NOT NULL CHECK (fate IN ('queued','voiced','declined','absorbed','expired')),
  created_ts REAL NOT NULL, fate_ts REAL, voiced_turn_id TEXT,
  outcome TEXT CHECK (outcome IN ('welcomed','taken_up','waved_off','rejected','unclear')),
  target TEXT CHECK (target IN ('content','relevance','timing','wording','fidelity','unclear'))
);
CREATE INDEX IF NOT EXISTS thoughts_conv_ts ON thoughts(conversation_id, created_ts);

CREATE TABLE IF NOT EXISTS briefings (
  day TEXT PRIMARY KEY, text TEXT NOT NULL, created_ts REAL NOT NULL,
  offered_ts REAL, read_ts REAL
);

CREATE TABLE IF NOT EXISTS waiting_findings (
  finding_id TEXT PRIMARY KEY,
  source TEXT NOT NULL CHECK (source IN ('heartbeat','thought')),
  source_ref TEXT NOT NULL, text TEXT NOT NULL, vector BLOB NOT NULL,
  created_ts REAL NOT NULL, expires_ts REAL NOT NULL,
  surfaced_ts REAL, surfaced_conversation_id TEXT
);
CREATE INDEX IF NOT EXISTS waiting_findings_open ON waiting_findings(surfaced_ts, expires_ts);

CREATE TABLE IF NOT EXISTS exchange_summaries (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT NOT NULL, conversation_id TEXT, ts REAL,
  summary TEXT
);
