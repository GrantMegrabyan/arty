BEGIN TRANSACTION;
CREATE TABLE agents (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
INSERT INTO "agents" VALUES(1,'builder');
CREATE TABLE comments (seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, thread_id TEXT NOT NULL REFERENCES threads (id), person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id), body TEXT NOT NULL, created_at TEXT NOT NULL, request_id TEXT NOT NULL, UNIQUE (person_id, request_id), UNIQUE (agent_id, request_id), CHECK ((person_id IS NULL) <> (agent_id IS NULL)));
INSERT INTO "comments" VALUES(1,'65b5ac50ce0624d7','274367f79c2e4f87',1,NULL,'Good.','2026-01-31T14:30:00Z','Good.');
INSERT INTO "comments" VALUES(2,'9698a9d8c7f6815b','0039134a347f999c',1,NULL,'Why an hour?','2026-01-31T14:30:00Z','Why an hour?');
INSERT INTO "comments" VALUES(3,'436f978961430497','72832a6a2cd59318',1,NULL,'Which one?','2026-01-31T14:30:00Z','Which one?');
INSERT INTO "comments" VALUES(4,'9c529e018c9ebe8a','686486b2c88910d7',1,NULL,'Thank you.','2026-01-31T14:30:00Z','Thank you.');
INSERT INTO "comments" VALUES(5,'af2ff955357695a7','aeddd9a6ae5b851c',1,NULL,'Done.','2026-01-31T14:30:00Z','Done.');
INSERT INTO "comments" VALUES(6,'6f3a196fc0c8b598','0039134a347f999c',NULL,1,'It is a day now.','2026-01-31T14:30:00Z','answer');
INSERT INTO "comments" VALUES(7,'4bd8b63266aca205','2624ec76304f2725',1,NULL,'Larger, please.','2026-01-31T14:30:00Z','Larger, please.');
INSERT INTO "comments" VALUES(8,'10a804fb15381d46','8bbd8a8101f6a35a',1,NULL,'Too wide.','2026-01-31T14:30:00Z','Too wide.');
INSERT INTO "comments" VALUES(9,'d0e53d822766b924','b2dcbd233a26402a',1,NULL,'This edge.','2026-01-31T14:30:00Z','This edge.');
INSERT INTO "comments" VALUES(10,'c6f653c241a7bb8d','e2044b122505a396',1,NULL,'Good drawing.','2026-01-31T14:30:00Z','Good drawing.');
INSERT INTO "comments" VALUES(11,'27a3757a027fbc1c','70f92f685d9ff1e7',1,NULL,'On before sunrise.','2026-01-31T14:30:00Z','On before sunrise.');
INSERT INTO "comments" VALUES(12,'a8d9a4611b010c59','20616fefba553c28',1,NULL,'On ten minutes.','2026-01-31T14:30:00Z','On ten minutes.');
CREATE TABLE docs (id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL, latest INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, search TEXT NOT NULL, search_bytes INTEGER NOT NULL DEFAULT 0);
INSERT INTO "docs" VALUES('cache-design','Cache design',2,'2026-01-31T14:30:00Z','2026-01-31T14:30:00Z','cache design
# cache design

reads go through the cache.

entries expire after one day, counted from the last write.

the size is fixed.
',0);
INSERT INTO "docs" VALUES('settings-page','Settings page',2,'2026-01-31T14:30:00Z','2026-01-31T14:30:00Z','settings page

<!doctype html><title>settings</title><script src=js/app.js></script><h1>settings</h1><p>two',107);
INSERT INTO "docs" VALUES('before-after','Before and after',1,'2026-01-31T14:30:00Z','2026-01-31T14:30:00Z','before and after
',17);
INSERT INTO "docs" VALUES('report','Report',1,'2026-01-31T14:30:00Z','2026-01-31T14:30:00Z','report
# report

![before](before.gif)
',0);
INSERT INTO "docs" VALUES('birds','Birds',2,'2026-01-31T14:30:00Z','2026-01-31T14:30:00Z','birds
# birds

they sing often before sunrise.

listen for one hour.
',0);
CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, at TEXT NOT NULL, person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id), doc_id TEXT NOT NULL, version INTEGER, thread_id TEXT, comment_id TEXT, CHECK ((person_id IS NULL) <> (agent_id IS NULL)));
INSERT INTO "events" VALUES(1,'published','2026-01-31T14:30:00Z',NULL,1,'cache-design',1,NULL,NULL);
INSERT INTO "events" VALUES(2,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'274367f79c2e4f87','65b5ac50ce0624d7');
INSERT INTO "events" VALUES(3,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'0039134a347f999c','9698a9d8c7f6815b');
INSERT INTO "events" VALUES(4,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'72832a6a2cd59318','436f978961430497');
INSERT INTO "events" VALUES(5,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'686486b2c88910d7','9c529e018c9ebe8a');
INSERT INTO "events" VALUES(6,'comment','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'aeddd9a6ae5b851c','af2ff955357695a7');
INSERT INTO "events" VALUES(7,'published','2026-01-31T14:30:00Z',NULL,1,'cache-design',2,NULL,NULL);
INSERT INTO "events" VALUES(8,'comment','2026-01-31T14:30:00Z',NULL,1,'cache-design',NULL,'0039134a347f999c','6f3a196fc0c8b598');
INSERT INTO "events" VALUES(9,'resolved','2026-01-31T14:30:00Z',1,NULL,'cache-design',NULL,'aeddd9a6ae5b851c',NULL);
INSERT INTO "events" VALUES(10,'published','2026-01-31T14:30:00Z',NULL,1,'settings-page',1,NULL,NULL);
INSERT INTO "events" VALUES(11,'comment','2026-01-31T14:30:00Z',1,NULL,'settings-page',NULL,'2624ec76304f2725','4bd8b63266aca205');
INSERT INTO "events" VALUES(12,'comment','2026-01-31T14:30:00Z',1,NULL,'settings-page',NULL,'8bbd8a8101f6a35a','10a804fb15381d46');
INSERT INTO "events" VALUES(13,'published','2026-01-31T14:30:00Z',NULL,1,'settings-page',2,NULL,NULL);
INSERT INTO "events" VALUES(14,'published','2026-01-31T14:30:00Z',NULL,1,'before-after',1,NULL,NULL);
INSERT INTO "events" VALUES(15,'comment','2026-01-31T14:30:00Z',1,NULL,'before-after',NULL,'b2dcbd233a26402a','d0e53d822766b924');
INSERT INTO "events" VALUES(16,'comment','2026-01-31T14:30:00Z',1,NULL,'before-after',NULL,'e2044b122505a396','c6f653c241a7bb8d');
INSERT INTO "events" VALUES(17,'published','2026-01-31T14:30:00Z',NULL,1,'report',1,NULL,NULL);
INSERT INTO "events" VALUES(18,'published','2026-01-31T14:30:00Z',NULL,1,'birds',1,NULL,NULL);
INSERT INTO "events" VALUES(19,'comment','2026-01-31T14:30:00Z',1,NULL,'birds',NULL,'70f92f685d9ff1e7','27a3757a027fbc1c');
INSERT INTO "events" VALUES(20,'comment','2026-01-31T14:30:00Z',1,NULL,'birds',NULL,'20616fefba553c28','a8d9a4611b010c59');
INSERT INTO "events" VALUES(21,'published','2026-01-31T14:30:00Z',NULL,1,'birds',2,NULL,NULL);
CREATE TABLE files (hash TEXT PRIMARY KEY NOT NULL, data BLOB NOT NULL, created_at TEXT NOT NULL);
INSERT INTO "files" VALUES('ef1955ae757c8b966c83248350331bd3a30f658ced11f387f8ebf05ab3368629',X'47494638396101000100800000000000FFFFFF21F90401000000002C000000000100010000020144003B','2026-01-31T14:30:00Z');
INSERT INTO "files" VALUES('81453b74f61a604574b5f95acbd99229e795e5970f1fdf5183e365e0e65f3bb9',X'3C21646F63747970652068746D6C3E3C7469746C653E53657474696E67733C2F7469746C653E3C736372697074207372633D6A732F6170702E6A733E3C2F7363726970743E3C68313E53657474696E67733C2F68313E3C703E4F6E65','2026-01-31T14:30:00Z');
INSERT INTO "files" VALUES('6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b',X'31','2026-01-31T14:30:00Z');
INSERT INTO "files" VALUES('bbf57b9a9f0eb8c4ef2c893491c20163e9cc3daccb81def73ef121b4429e6767',X'3C21646F63747970652068746D6C3E3C7469746C653E53657474696E67733C2F7469746C653E3C736372697074207372633D6A732F6170702E6A733E3C2F7363726970743E3C68313E53657474696E67733C2F68313E3C703E54776F','2026-01-31T14:30:00Z');
INSERT INTO "files" VALUES('9d28dee08f78ce9e6b1acd09e4bec3e40b110be65cebf862e353e16f046972d9',X'3C73766720786D6C6E733D22687474703A2F2F7777772E77332E6F72672F323030302F737667222077696474683D223222206865696768743D2232222F3E','2026-01-31T14:30:00Z');
CREATE TABLE meta (id INTEGER PRIMARY KEY CHECK (id = 1), epoch TEXT NOT NULL);
INSERT INTO "meta" VALUES(1,'1e34f8f5904da22a');
CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, password_hash TEXT NOT NULL);
INSERT INTO "people" VALUES(1,'Sam','none');
CREATE TABLE selections (thread_id TEXT PRIMARY KEY NOT NULL REFERENCES threads (id), quote TEXT NOT NULL, text_before TEXT NOT NULL, text_after TEXT NOT NULL, start_line INTEGER NOT NULL, start_offset INTEGER NOT NULL, end_line INTEGER NOT NULL, end_offset INTEGER NOT NULL, now_version INTEGER NOT NULL, now_start_line INTEGER NOT NULL, now_start_offset INTEGER NOT NULL, now_end_line INTEGER NOT NULL, now_end_offset INTEGER NOT NULL);
INSERT INTO "selections" VALUES('70f92f685d9ff1e7','before sunrise','They sing ','.',1,10,1,24,2,3,16,3,30);
INSERT INTO "selections" VALUES('20616fefba553c28','ten minutes','Listen for ','.',3,11,3,22,1,3,11,3,22);
CREATE TABLE sessions (hash TEXT PRIMARY KEY NOT NULL, person_id INTEGER NOT NULL REFERENCES people (id), created_at TEXT NOT NULL, last_used_at TEXT NOT NULL);
CREATE TABLE threads (seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, doc_id TEXT NOT NULL REFERENCES docs (id), person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id), created_at TEXT NOT NULL, resolved_at TEXT, version INTEGER NOT NULL, line INTEGER, quote TEXT, quote_key TEXT, now_line INTEGER, now_text TEXT, now_key TEXT, now_copy INTEGER NOT NULL DEFAULT 0, file TEXT CHECK (file IS NULL OR line IS NULL), file_hash TEXT CHECK ((file IS NULL) = (file_hash IS NULL)), place TEXT CHECK (place IS NULL OR file IS NOT NULL), x REAL CHECK (x IS NULL OR (file IS NOT NULL AND place IS NULL AND x BETWEEN 0 AND 1)), y REAL CHECK ((x IS NULL) = (y IS NULL) AND (y IS NULL OR y BETWEEN 0 AND 1)), FOREIGN KEY (doc_id, version) REFERENCES versions (doc_id, n), CHECK ((person_id IS NULL) <> (agent_id IS NULL)), CHECK ((line IS NULL) = (quote IS NULL) AND (line IS NULL) = (now_text IS NULL) AND (line IS NULL) = (quote_key IS NULL) AND (line IS NULL) = (now_key IS NULL) AND (now_line IS NULL OR line IS NOT NULL)));
INSERT INTO "threads" VALUES(1,'274367f79c2e4f87','cache-design',1,NULL,'2026-01-31T14:30:00Z',NULL,1,3,'Reads go through the cache.','eff5de7643b6cbe4f38a2ae2003a0c4004ce8424dad9927cd0fd645dc2f322c2',3,'Reads go through the cache.','eff5de7643b6cbe4f38a2ae2003a0c4004ce8424dad9927cd0fd645dc2f322c2',0,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "threads" VALUES(2,'0039134a347f999c','cache-design',1,NULL,'2026-01-31T14:30:00Z',NULL,1,5,'Entries expire after one hour, counted from the last write.','afccea7240b00fd088792d7570688a6e83d4dd5e4ef3915faf224b0c9e147d21',5,'Entries expire after one day, counted from the last write.','5b87dc05ea1d90d6e4e0b83d99d1d9f3ff121e8ee06965feddbf4b1ad01f49df',0,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "threads" VALUES(3,'72832a6a2cd59318','cache-design',1,NULL,'2026-01-31T14:30:00Z',NULL,1,7,'We use a second cache.','64dd9fc1cb93235ebecaffafec437327c3e8f0fbbc152c157c1461c842517550',NULL,'We use a second cache.','64dd9fc1cb93235ebecaffafec437327c3e8f0fbbc152c157c1461c842517550',0,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "threads" VALUES(4,'686486b2c88910d7','cache-design',1,NULL,'2026-01-31T14:30:00Z',NULL,1,NULL,NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "threads" VALUES(5,'aeddd9a6ae5b851c','cache-design',1,NULL,'2026-01-31T14:30:00Z','2026-01-31T14:30:00Z',1,9,'The size is fixed.','f1d132497fba3947dd45a7a62e32cb2d0f473d3d24f9d7428a7be1a1bc6a6fe6',7,'The size is fixed.','f1d132497fba3947dd45a7a62e32cb2d0f473d3d24f9d7428a7be1a1bc6a6fe6',0,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "threads" VALUES(6,'2624ec76304f2725','settings-page',1,NULL,'2026-01-31T14:30:00Z',NULL,1,NULL,NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "threads" VALUES(7,'8bbd8a8101f6a35a','settings-page',1,NULL,'2026-01-31T14:30:00Z',NULL,1,NULL,NULL,NULL,NULL,NULL,NULL,0,'index.html','81453b74f61a604574b5f95acbd99229e795e5970f1fdf5183e365e0e65f3bb9','#settings',NULL,NULL);
INSERT INTO "threads" VALUES(8,'b2dcbd233a26402a','before-after',1,NULL,'2026-01-31T14:30:00Z',NULL,1,NULL,NULL,NULL,NULL,NULL,NULL,0,'before.gif','ef1955ae757c8b966c83248350331bd3a30f658ced11f387f8ebf05ab3368629',NULL,0.25,0.5);
INSERT INTO "threads" VALUES(9,'e2044b122505a396','before-after',1,NULL,'2026-01-31T14:30:00Z',NULL,1,NULL,NULL,NULL,NULL,NULL,NULL,0,'after.svg','9d28dee08f78ce9e6b1acd09e4bec3e40b110be65cebf862e353e16f046972d9',NULL,NULL,NULL);
INSERT INTO "threads" VALUES(10,'70f92f685d9ff1e7','birds',1,NULL,'2026-01-31T14:30:00Z',NULL,1,1,'They sing before sunrise.','a44ff2ebf2dcc92d0802cbb4485f065e3dee9e1a18ec2305c1425c8f6b9fd980',3,'They sing often before sunrise.','abb326524fd0ba52cba72b011921cf5b5cfcd2adf1ded7f93d6aac1586cab7fb',0,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "threads" VALUES(11,'20616fefba553c28','birds',1,NULL,'2026-01-31T14:30:00Z',NULL,1,3,'Listen for ten minutes.','7950ed694c4ad38243800d6eec27c5a9826d5f75a3d2f6095577213de772b7c8',NULL,'Listen for ten minutes.','7950ed694c4ad38243800d6eec27c5a9826d5f75a3d2f6095577213de772b7c8',0,NULL,NULL,NULL,NULL,NULL);
CREATE TABLE tokens (id INTEGER PRIMARY KEY, agent_id INTEGER NOT NULL REFERENCES agents (id), hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT);
CREATE TABLE uploads (hash TEXT NOT NULL REFERENCES files (hash), person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id), created_at TEXT NOT NULL, UNIQUE (hash, person_id), UNIQUE (hash, agent_id), CHECK ((person_id IS NULL) <> (agent_id IS NULL)));
CREATE TABLE version_files (doc_id TEXT NOT NULL, n INTEGER NOT NULL, name TEXT NOT NULL, hash TEXT NOT NULL REFERENCES files (hash), position INTEGER NOT NULL, PRIMARY KEY (doc_id, n, name), FOREIGN KEY (doc_id, n) REFERENCES versions (doc_id, n));
INSERT INTO "version_files" VALUES('settings-page',1,'index.html','81453b74f61a604574b5f95acbd99229e795e5970f1fdf5183e365e0e65f3bb9',0);
INSERT INTO "version_files" VALUES('settings-page',1,'js/app.js','6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b',1);
INSERT INTO "version_files" VALUES('settings-page',1,'dot.gif','ef1955ae757c8b966c83248350331bd3a30f658ced11f387f8ebf05ab3368629',2);
INSERT INTO "version_files" VALUES('settings-page',2,'index.html','bbf57b9a9f0eb8c4ef2c893491c20163e9cc3daccb81def73ef121b4429e6767',0);
INSERT INTO "version_files" VALUES('settings-page',2,'js/app.js','6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b',1);
INSERT INTO "version_files" VALUES('settings-page',2,'dot.gif','ef1955ae757c8b966c83248350331bd3a30f658ced11f387f8ebf05ab3368629',2);
INSERT INTO "version_files" VALUES('before-after',1,'before.gif','ef1955ae757c8b966c83248350331bd3a30f658ced11f387f8ebf05ab3368629',0);
INSERT INTO "version_files" VALUES('before-after',1,'after.svg','9d28dee08f78ce9e6b1acd09e4bec3e40b110be65cebf862e353e16f046972d9',1);
INSERT INTO "version_files" VALUES('report',1,'before.gif','ef1955ae757c8b966c83248350331bd3a30f658ced11f387f8ebf05ab3368629',0);
INSERT INTO "version_files" VALUES('report',1,'after.svg','9d28dee08f78ce9e6b1acd09e4bec3e40b110be65cebf862e353e16f046972d9',1);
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
INSERT INTO "versions" VALUES('settings-page',1,'Settings page','',NULL,1,'2026-01-31T14:30:00Z','{}','page');
INSERT INTO "versions" VALUES('settings-page',2,'Settings page','',NULL,1,'2026-01-31T14:30:00Z','{}','page');
INSERT INTO "versions" VALUES('before-after',1,'Before and after','',NULL,1,'2026-01-31T14:30:00Z','{}','pictures');
INSERT INTO "versions" VALUES('report',1,'Report','# Report

![Before](before.gif)
',NULL,1,'2026-01-31T14:30:00Z','{}','markdown');
INSERT INTO "versions" VALUES('birds',1,'Birds','They sing before sunrise.

Listen for ten minutes.
',NULL,1,'2026-01-31T14:30:00Z','{}','markdown');
INSERT INTO "versions" VALUES('birds',2,'Birds','# Birds

They sing often before sunrise.

Listen for one hour.
',NULL,1,'2026-01-31T14:30:00Z','{"1": 3}','markdown');
CREATE INDEX docs_by_update ON docs (updated_at, id);
CREATE INDEX threads_by_doc ON threads (doc_id, version);
CREATE INDEX comments_by_thread ON comments (thread_id);
CREATE INDEX version_files_by_hash ON version_files (hash);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('events',21);
COMMIT;
PRAGMA user_version=9;
