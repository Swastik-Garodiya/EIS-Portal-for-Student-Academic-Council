-- Initial-tasks-first access: members see only their initial task until an admin unlocks their full dashboard.
CREATE TABLE IF NOT EXISTS member_unlocks (
    academic_year TEXT NOT NULL,
    person_id TEXT NOT NULL REFERENCES persons(person_id),
    unlocked_by_person_id TEXT REFERENCES persons(person_id),
    unlocked_at TEXT NOT NULL,
    PRIMARY KEY (academic_year, person_id)
);

-- When the member last opened a page, for the "online now" view.
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS last_seen_at TEXT NOT NULL DEFAULT '';
