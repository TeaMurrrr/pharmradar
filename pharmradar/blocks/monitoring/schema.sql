-- Контрольная точка относится к одному источнику и одному окну.
CREATE TABLE IF NOT EXISTS runs (
 id INTEGER PRIMARY KEY, country TEXT NOT NULL, kind TEXT NOT NULL, adapter TEXT NOT NULL,
 scope TEXT NOT NULL, started TEXT NOT NULL, finished TEXT, status TEXT NOT NULL,
 note TEXT NOT NULL DEFAULT '', cursor TEXT, last_page INTEGER NOT NULL DEFAULT 0
);
-- Манифест страницы хранит только адрес, время и отпечаток ответа.
CREATE TABLE IF NOT EXISTS pages (
 run_id INTEGER NOT NULL REFERENCES runs, seq INTEGER NOT NULL, sha TEXT NOT NULL,
 request TEXT NOT NULL, retrieved TEXT NOT NULL, http_status INTEGER, PRIMARY KEY(run_id, seq)
);
-- Версии различаются по ключу исходной записи и отпечатку её полей.
-- display_date хранит дату публикации или доступную дату события в ISO.
CREATE TABLE IF NOT EXISTS versions (
 id INTEGER PRIMARY KEY, country TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
 source_key TEXT NOT NULL, fingerprint TEXT NOT NULL, molecule TEXT NOT NULL, study_id TEXT,
 display_date TEXT, metadata TEXT NOT NULL,
 UNIQUE(country, kind, source, source_key, fingerprint)
);
CREATE INDEX IF NOT EXISTS by_study ON versions(study_id);
CREATE INDEX IF NOT EXISTS by_date ON versions(display_date DESC, id DESC);
CREATE INDEX IF NOT EXISTS by_kind ON versions(kind, country, display_date);
CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(text, tokenize='unicode61', prefix='2 3 4');
-- observations восстанавливает исторический срез; heads указывает,
-- какую версию и источник показывать в текущем каталоге.
CREATE TABLE IF NOT EXISTS observations (
 run_id INTEGER NOT NULL, seq INTEGER NOT NULL, version_id INTEGER NOT NULL REFERENCES versions,
 PRIMARY KEY(run_id, seq, version_id), FOREIGN KEY(run_id,seq) REFERENCES pages
);
CREATE INDEX IF NOT EXISTS observations_by_version
 ON observations(version_id, run_id DESC, seq DESC);
CREATE INDEX IF NOT EXISTS runs_by_scope ON runs(adapter, scope, id DESC);
CREATE TABLE IF NOT EXISTS heads (
 country TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL, source_key TEXT NOT NULL,
 version_id INTEGER NOT NULL UNIQUE REFERENCES versions, run_id INTEGER NOT NULL, seq INTEGER NOT NULL,
 PRIMARY KEY(country,kind,source,source_key), FOREIGN KEY(run_id,seq) REFERENCES pages
);

-- До завершения среза здесь остаются только поисковые поля. Контрольная
-- точка и её строки фиксируются вместе; исходный ответ живёт в памяти.
CREATE TABLE IF NOT EXISTS staged (
 run_id INTEGER NOT NULL, seq INTEGER NOT NULL, position INTEGER NOT NULL,
 metadata TEXT NOT NULL, PRIMARY KEY(run_id, seq, position),
 FOREIGN KEY(run_id, seq) REFERENCES pages
);
