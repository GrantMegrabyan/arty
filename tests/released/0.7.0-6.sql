BEGIN TRANSACTION;
CREATE TABLE agents (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
INSERT INTO "agents" VALUES(1,'builder');
CREATE TABLE comments (seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, thread_id TEXT NOT NULL REFERENCES threads (id), person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id), body TEXT NOT NULL, created_at TEXT NOT NULL, request_id TEXT NOT NULL, UNIQUE (person_id, request_id), UNIQUE (agent_id, request_id), CHECK ((person_id IS NULL) <> (agent_id IS NULL)));
INSERT INTO "comments" VALUES(1,'67f3287ab6dae290','87f7cf68b9a2b0dd',1,NULL,'Good.','2026-01-31T14:30:00Z','1');
INSERT INTO "comments" VALUES(2,'8322dccb307c3034','433903ae0d421984',1,NULL,'Why an hour?','2026-01-31T14:30:00Z','2');
INSERT INTO "comments" VALUES(3,'298e4eb995a126c5','58e29ae91c5236f8',1,NULL,'Which one?','2026-01-31T14:30:00Z','3');
INSERT INTO "comments" VALUES(4,'0e994b6f34d74c37','f95917e78f754559',1,NULL,'Thank you.','2026-01-31T14:30:00Z','4');
INSERT INTO "comments" VALUES(5,'bd2c9236c27cbed0','84a685162329314a',1,NULL,'Done.','2026-01-31T14:30:00Z','5');
INSERT INTO "comments" VALUES(6,'d9a17607d79b54fa','433903ae0d421984',NULL,1,'It is a day now.','2026-01-31T14:30:00Z','1');
CREATE TABLE docs (id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL, latest INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, search TEXT NOT NULL);
INSERT INTO "docs" VALUES('cache-design','Cache design',2,'2026-01-31T14:30:00Z','2026-01-31T14:30:00Z','cache design
# cache design

reads go through the cache.

entries expire after one day, counted from the last write.

the size is fixed.
');
CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, at TEXT NOT NULL, person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id), doc_id TEXT NOT NULL, version INTEGER, thread_id TEXT, comment_id TEXT, CHECK ((person_id IS NULL) <> (agent_id IS NULL)));
INSERT INTO "events" VALUES(1,'published','2026-01-31T14:30:00Z',NULL,1,'cache-design',1,NULL,NULL);
INSERT INTO "events" VALUES(2,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'87f7cf68b9a2b0dd','67f3287ab6dae290');
INSERT INTO "events" VALUES(3,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'433903ae0d421984','8322dccb307c3034');
INSERT INTO "events" VALUES(4,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'58e29ae91c5236f8','298e4eb995a126c5');
INSERT INTO "events" VALUES(5,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'f95917e78f754559','0e994b6f34d74c37');
INSERT INTO "events" VALUES(6,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'84a685162329314a','bd2c9236c27cbed0');
INSERT INTO "events" VALUES(7,'published','2026-01-31T14:30:00Z',NULL,1,'cache-design',2,NULL,NULL);
INSERT INTO "events" VALUES(8,'comment','2026-01-31T14:30:00Z',NULL,1,'cache-design',NULL,'433903ae0d421984','d9a17607d79b54fa');
INSERT INTO "events" VALUES(9,'resolved','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'84a685162329314a',NULL);
CREATE TABLE files (hash TEXT PRIMARY KEY NOT NULL, data BLOB NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE meta (id INTEGER PRIMARY KEY CHECK (id = 1), epoch TEXT NOT NULL);
INSERT INTO "meta" VALUES(1,'16ed4b09c0f6e219');
CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, password_hash TEXT NOT NULL);
INSERT INTO "people" VALUES(1,'Sam','none');
CREATE TABLE sessions (hash TEXT PRIMARY KEY NOT NULL, person_id INTEGER NOT NULL REFERENCES people (id), created_at TEXT NOT NULL, last_used_at TEXT NOT NULL);
CREATE TABLE threads (seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, doc_id TEXT NOT NULL REFERENCES docs (id), person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id), created_at TEXT NOT NULL, resolved_at TEXT, version INTEGER NOT NULL, line INTEGER, quote TEXT, quote_key TEXT, now_line INTEGER, now_text TEXT, now_key TEXT, now_copy INTEGER NOT NULL DEFAULT 0, FOREIGN KEY (doc_id, version) REFERENCES versions (doc_id, n), CHECK ((person_id IS NULL) <> (agent_id IS NULL)), CHECK ((line IS NULL) = (quote IS NULL) AND (line IS NULL) = (now_text IS NULL) AND (line IS NULL) = (quote_key IS NULL) AND (line IS NULL) = (now_key IS NULL) AND (now_line IS NULL OR line IS NOT NULL)));
INSERT INTO "threads" VALUES(1,'87f7cf68b9a2b0dd','cache-design',1,NULL,'2026-01-31T14:30:00Z',NULL,1,3,'Reads go through the cache.','eff5de7643b6cbe4f38a2ae2003a0c4004ce8424dad9927cd0fd645dc2f322c2',3,'Reads go through the cache.','eff5de7643b6cbe4f38a2ae2003a0c4004ce8424dad9927cd0fd645dc2f322c2',0);
INSERT INTO "threads" VALUES(2,'433903ae0d421984','cache-design',1,NULL,'2026-01-31T14:30:00Z',NULL,1,5,'Entries expire after one hour, counted from the last write.','afccea7240b00fd088792d7570688a6e83d4dd5e4ef3915faf224b0c9e147d21',5,'Entries expire after one day, counted from the last write.','5b87dc05ea1d90d6e4e0b83d99d1d9f3ff121e8ee06965feddbf4b1ad01f49df',0);
INSERT INTO "threads" VALUES(3,'58e29ae91c5236f8','cache-design',1,NULL,'2026-01-31T14:30:00Z',NULL,1,7,'We use a second cache.','64dd9fc1cb93235ebecaffafec437327c3e8f0fbbc152c157c1461c842517550',NULL,'We use a second cache.','64dd9fc1cb93235ebecaffafec437327c3e8f0fbbc152c157c1461c842517550',0);
INSERT INTO "threads" VALUES(4,'f95917e78f754559','cache-design',1,NULL,'2026-01-31T14:30:00Z',NULL,1,NULL,NULL,NULL,NULL,NULL,NULL,0);
INSERT INTO "threads" VALUES(5,'84a685162329314a','cache-design',1,NULL,'2026-01-31T14:30:00Z','2026-01-31T14:30:00Z',1,9,'The size is fixed.','f1d132497fba3947dd45a7a62e32cb2d0f473d3d24f9d7428a7be1a1bc6a6fe6',7,'The size is fixed.','f1d132497fba3947dd45a7a62e32cb2d0f473d3d24f9d7428a7be1a1bc6a6fe6',0);
CREATE TABLE tokens (id INTEGER PRIMARY KEY, agent_id INTEGER NOT NULL REFERENCES agents (id), hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT);
CREATE TABLE version_files (doc_id TEXT NOT NULL, n INTEGER NOT NULL, name TEXT NOT NULL, hash TEXT NOT NULL REFERENCES files (hash), position INTEGER NOT NULL, PRIMARY KEY (doc_id, n, name), FOREIGN KEY (doc_id, n) REFERENCES versions (doc_id, n));
CREATE TABLE versions (doc_id TEXT NOT NULL REFERENCES docs (id), n INTEGER NOT NULL, title TEXT NOT NULL, markdown TEXT NOT NULL, person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id), created_at TEXT NOT NULL, edits TEXT, kind TEXT NOT NULL DEFAULT 'markdown', PRIMARY KEY (doc_id, n), CHECK ((person_id IS NULL) <> (agent_id IS NULL)));
INSERT INTO "versions" VALUES('cache-design',1,'Cache design','# Cache design

Reads go through the cache.

Entries expire after one hour, counted from the last write.

We use a second cache.

The size is fixed.
',NULL,1,'2026-01-31T14:30:00Z','{}','markdown');
INSERT INTO "versions" VALUES('cache-design',2,'Cache design','# Cache design

Reads go through the cache.

Entries expire after one day, counted from the last write.

The size is fixed.
',NULL,1,'2026-01-31T14:30:00Z','{"5": 5}','markdown');
CREATE INDEX docs_by_update ON docs (updated_at, id);
CREATE INDEX threads_by_doc ON threads (doc_id, version);
CREATE INDEX comments_by_thread ON comments (thread_id);
CREATE INDEX version_files_by_hash ON version_files (hash);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('events',9);
COMMIT;
PRAGMA user_version=6;
