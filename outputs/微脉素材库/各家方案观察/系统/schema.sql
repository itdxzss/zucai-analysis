-- 各家方案观察 · 方案库
-- 原件：历史资料/*_往期转录.json、收单记录/*.json、赛果记录/*.json
-- Excel 由本库导出，不再是原件。

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
  id   INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS series (
  id        INTEGER PRIMARY KEY,
  source_id INTEGER NOT NULL REFERENCES sources(id),
  name      TEXT NOT NULL,
  UNIQUE(source_id, name)
);

-- 往期原图（历史资料的 sources 段）
CREATE TABLE IF NOT EXISTS image_archives (
  sale_date    TEXT NOT NULL,
  seq          TEXT NOT NULL,
  batch        TEXT,
  source_name  TEXT,
  series_name  TEXT,
  path         TEXT,
  sha256       TEXT,
  duplicate_of TEXT,
  note         TEXT,
  period_summaries TEXT,
  PRIMARY KEY (sale_date, seq)
);

-- 往期逐行转录（历史资料的 rows 段）
CREATE TABLE IF NOT EXISTS history_rows (
  id             TEXT PRIMARY KEY,
  batch          TEXT NOT NULL,
  series_id      INTEGER NOT NULL REFERENCES series(id),
  play_date      TEXT NOT NULL,
  day_index      INTEGER,
  image_row      INTEGER,
  plan           TEXT,
  method         TEXT,
  stake          REAL,
  amount         TEXT,
  score          TEXT,
  result_printed TEXT,
  kind           TEXT,
  quality        TEXT,
  note           TEXT,
  sweep_grade    TEXT,
  -- 末栏补判（维护/末栏补判.json），只在原图末栏写法不能直接判定时使用
  override_verdict TEXT,
  override_n       INTEGER,
  override_basis   TEXT
);
CREATE INDEX IF NOT EXISTS ix_history_series ON history_rows(series_id, play_date);

-- 当期赛程
CREATE TABLE IF NOT EXISTS matches (
  mid       INTEGER PRIMARY KEY,
  sale_date TEXT NOT NULL,
  number    TEXT NOT NULL,
  league    TEXT,
  home      TEXT,
  away      TEXT,
  kickoff   TEXT,
  line      REAL,
  url       TEXT,
  schedule_url TEXT
);
CREATE INDEX IF NOT EXISTS ix_matches_day ON matches(sale_date, number);

-- 收单销售日内使用的场号。跨日方案可用完整场号指向同一项官方比赛。
CREATE TABLE IF NOT EXISTS match_slots (
  sale_date TEXT NOT NULL,
  number    TEXT NOT NULL,
  mid       INTEGER NOT NULL REFERENCES matches(mid),
  PRIMARY KEY (sale_date, number)
);

-- 官方开奖回执
CREATE TABLE IF NOT EXISTS match_results (
  mid      INTEGER PRIMARY KEY REFERENCES matches(mid),
  state    TEXT,
  ft       TEXT,
  ht       TEXT,
  had      TEXT,
  hhad     TEXT,
  ttg      TEXT,
  hafu     TEXT,
  crs      TEXT,
  checked  TEXT,
  evidence TEXT
);

-- 完场比分（赛果记录/完场比分/*.json）。正式逐玩法开奖没出来之前，按常规时间比分判定
CREATE TABLE IF NOT EXISTS match_finals (
  mid       INTEGER PRIMARY KEY REFERENCES matches(mid),
  sale_date TEXT NOT NULL,
  number    TEXT NOT NULL,
  ht        TEXT NOT NULL,
  ft        TEXT NOT NULL,
  line      REAL,
  source    TEXT,
  checked   TEXT,
  evidence  TEXT
);

-- 当期收单原图
CREATE TABLE IF NOT EXISTS images (
  sale_date    TEXT NOT NULL,
  seq          TEXT NOT NULL,
  source_name  TEXT,
  series_name  TEXT,
  path         TEXT,
  received     TEXT,
  published    TEXT,
  sha256       TEXT,
  duplicate_of TEXT,
  PRIMARY KEY (sale_date, seq)
);

-- 当期方案（整单）
CREATE TABLE IF NOT EXISTS plans (
  id           TEXT PRIMARY KEY,
  sale_date    TEXT NOT NULL,
  series_id    INTEGER NOT NULL REFERENCES series(id),
  received     TEXT,
  published    TEXT,
  evidence     TEXT,
  raw          TEXT,
  shown_stake  REAL,
  shown_amount REAL,
  printed      TEXT,
  note         TEXT,
  image_ids    TEXT,
  shown_amount_text TEXT,
  shown_odds REAL,
  minimum_hits INTEGER CHECK(minimum_hits>0)
);

CREATE TABLE IF NOT EXISTS legs (
  plan_id    TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
  seq        INTEGER NOT NULL,
  match_number TEXT NOT NULL,
  selection  TEXT,
  main_json  TEXT,
  cover_json TEXT,
  cover_text TEXT,
  PRIMARY KEY (plan_id, seq)
);

-- 新图对已收旧单的回报，只供对账，不计为新的历史期或新的赛前单。
CREATE TABLE IF NOT EXISTS comparison_reports (
  id TEXT PRIMARY KEY,
  plan_id TEXT NOT NULL REFERENCES plans(id),
  report_date TEXT NOT NULL,
  image_seq TEXT NOT NULL,
  plan TEXT NOT NULL,
  stake REAL,
  amount TEXT,
  result_printed TEXT,
  sweep_grade TEXT,
  FOREIGN KEY(report_date, image_seq) REFERENCES images(sale_date, seq)
);

-- 篮球独立统计，引用同一份收到时间和原图索引。
CREATE TABLE IF NOT EXISTS basketball_records (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('历史自报','当日收单','历史原帖')),
  play_date TEXT NOT NULL,
  series TEXT NOT NULL,
  report_date TEXT NOT NULL,
  image_seq TEXT NOT NULL,
  record TEXT NOT NULL,
  FOREIGN KEY(report_date,image_seq) REFERENCES images(sale_date,seq)
);

-- 当期整单判定（由程序按官方赛果计算，可随时重算）
CREATE TABLE IF NOT EXISTS plan_results (
  plan_id     TEXT PRIMARY KEY REFERENCES plans(id) ON DELETE CASCADE,
  verdict     TEXT NOT NULL,
  leg_verdicts TEXT,
  basis       TEXT,              -- 官方开奖 / 完场比分 / 官方开奖+完场比分
  elig        TEXT,              -- 赛前 / 迟到 / 时间待证：收到时间对比各腿最早开球
  post_elig   TEXT,
  first_kickoff TEXT,
  computed_at TEXT
);
