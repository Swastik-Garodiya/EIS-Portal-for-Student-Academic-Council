ALTER TABLE persons ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT TRUE;
CREATE TABLE IF NOT EXISTS password_reset_otps (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES persons(person_id) ON DELETE CASCADE,
 otp_hash TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS otp_user ON password_reset_otps(user_id, expires_at);
ALTER TABLE observation_visits ADD COLUMN IF NOT EXISTS answers_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE mentoring_feedback_tasks ADD COLUMN IF NOT EXISTS answers_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE mentoring_series ADD COLUMN IF NOT EXISTS chapter TEXT NOT NULL DEFAULT '';
ALTER TABLE curriculum_assignments ADD COLUMN IF NOT EXISTS concept_ids_json TEXT NOT NULL DEFAULT '[]';
CREATE TABLE IF NOT EXISTS curriculum_previews (
 token TEXT PRIMARY KEY, person_id TEXT NOT NULL REFERENCES persons(person_id), rows_json TEXT NOT NULL, created_at TEXT NOT NULL
);
UPDATE mentoring_meetings SET slot = replace(slot,'Lecture ','Period ') WHERE slot LIKE 'Lecture %';
UPDATE observation_visits SET slot = replace(slot,'Lecture ','Period ') WHERE slot LIKE 'Lecture %';
DROP TABLE IF EXISTS induction_submissions;
DROP TABLE IF EXISTS induction_drafts;
DROP TABLE IF EXISTS induction_assignments;
DROP TABLE IF EXISTS induction_cases;

CREATE TABLE IF NOT EXISTS pending_storage_deletions (
    object_ref TEXT PRIMARY KEY
);
