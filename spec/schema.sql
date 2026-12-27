-- Experience Memory, contract v0.2. One database per authorized workspace.
-- The host must bind a database to its owner before opening it.
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS space (
  singleton INTEGER PRIMARY KEY CHECK (singleton=1),
  workspace TEXT NOT NULL, epoch INTEGER NOT NULL DEFAULT 0 CHECK (epoch>=0)
) STRICT;

-- Only opaque identifiers in receipts. Input is never logged here.
CREATE TABLE IF NOT EXISTS receipt (
  request TEXT PRIMARY KEY, epoch INTEGER NOT NULL UNIQUE, processed INTEGER NOT NULL, result TEXT NOT NULL
) STRICT;

-- A normalized fragment, not a whole conversation. Fragments from one
-- underlying case share root. Event ids survive erasure as tombstones.
CREATE TABLE IF NOT EXISTS event (
  id TEXT PRIMARY KEY, root TEXT NOT NULL, actor TEXT NOT NULL
    CHECK(actor IN ('user','tool','model','material')),
  role TEXT NOT NULL CHECK(role IN ('statement','resolve','reject','pause','failure',
    'choice','check','idea','useful','unhelpful','seen','used','quote','output')),
  happened INTEGER NOT NULL, effective INTEGER NOT NULL, received INTEGER NOT NULL,
  recorded_epoch INTEGER NOT NULL, target TEXT REFERENCES event(id),
  body TEXT CHECK (body IS NULL OR json_valid(body)),
  erased INTEGER, CHECK ((erased IS NULL) = (body IS NOT NULL))
) STRICT;
CREATE INDEX IF NOT EXISTS event_root ON event(root);
CREATE INDEX IF NOT EXISTS event_target ON event(target);

-- A key represents a decision in a specific context, not a sentence.
CREATE TABLE IF NOT EXISTS slot (
  id INTEGER PRIMARY KEY, family TEXT NOT NULL CHECK (family IN ('B','C')),
  subject TEXT NOT NULL, facet TEXT NOT NULL,
  context TEXT NOT NULL CHECK(json_valid(context) AND json_type(context)='object'),
  UNIQUE(family, subject, facet, context)
) STRICT;

-- Suppression is separate from evidence. New checks can still invalidate a muted method.
CREATE TABLE IF NOT EXISTS muted (
  slot INTEGER PRIMARY KEY REFERENCES slot(id), changed INTEGER NOT NULL
) STRICT;

CREATE INDEX IF NOT EXISTS slot_lookup ON slot(family,subject,context,facet);

-- The head is always the last revision, even if blocked or erased.
CREATE TABLE IF NOT EXISTS revision (
  id INTEGER PRIMARY KEY, slot INTEGER NOT NULL REFERENCES slot(id),
  epoch INTEGER NOT NULL, since INTEGER NOT NULL, until_at INTEGER,
  state TEXT NOT NULL CHECK(state IN ('live','disputed','blocked','invalid','erased')),
  grade TEXT CHECK(grade IN ('stated','supported','hypothesis')),
  cause TEXT NOT NULL, payload TEXT CHECK(payload IS NULL OR json_valid(payload)),
  CHECK ((state='live') = (grade IS NOT NULL)),
  CHECK ((state='live') = (payload IS NOT NULL)),
  CHECK (until_at IS NULL OR until_at>since),
  UNIQUE(slot,epoch)
) STRICT;
CREATE VIEW IF NOT EXISTS head AS
  SELECT r.* FROM revision r WHERE r.epoch=(SELECT MAX(h.epoch) FROM revision h WHERE h.slot=r.slot);

-- Inference nodes are never counted as independent observations.
CREATE TABLE IF NOT EXISTS evidence (
  rev INTEGER NOT NULL REFERENCES revision(id),
  event TEXT NOT NULL REFERENCES event(id),
  stance TEXT NOT NULL CHECK(stance IN ('support','counter','control')),
  PRIMARY KEY(rev,event)
) STRICT;
CREATE INDEX IF NOT EXISTS by_source ON evidence(event,rev);
CREATE TABLE IF NOT EXISTS dependency (
  child INTEGER NOT NULL REFERENCES revision(id), parent INTEGER NOT NULL REFERENCES revision(id),
  PRIMARY KEY(child,parent), CHECK(child>parent)
) STRICT;
CREATE INDEX IF NOT EXISTS by_parent ON dependency(parent,child);
PRAGMA user_version = 2;
